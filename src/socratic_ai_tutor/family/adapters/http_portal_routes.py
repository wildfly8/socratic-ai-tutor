"""The routes of the portal's API (specs/004-family FR-FAM-13, FAM-D19, FAM-D35, FAM-D38; specs/002-learner-progress FR-LRN-6, FR-LRN-7).

Two kinds of person use it, and each route takes the scope of the one it is for from the authenticator and passes it to the services:

- a **guardian** of minors (`/api/learners/...`): `GuardianScope`. A learner's id in a path is checked against the scope before any
  service is called (`learner_subject`) and the services check it again: a learner of another household, an unknown learner and one
  already purged are the same `404 {"error": "not_found"}`;
- a **learner** (`/api/self/...`): `LearnerScope`, the learner's own and nobody else's. An adult is their own account holder and does
  what a guardian does for a minor (the consent, the limit, the safety acknowledgement, deletion); a minor's own screen is read-only
  (their profile and progress), and every other route refuses them (`not_allowed`, `403`) before the gate refuses them as well.

The account holder's actions are written once (`account_routes`) and registered for both: the party that acts (`Subject.party`) is
the guardian's scope or the learner's own, and the gate decides whether that party may (FAM-D35). No route reads who the person is
from a body, a query or a path, and no route starts a lesson (FAM-D38): a learner starts their own from the talk screen. A guardian
stops a minor's running lesson (`GuardianStopped`, `001` FR-TUT-12).

Enrolment and sign-in are the only routes with no session. A route returns a nickname only where it returns that learner's own
profile to their account holder; no other answer and no log line holds it. Refusals are plain states
(`http_portal_services.PLAIN_STATES`), never internal codes. A refused enrolment stores nothing and logs nothing (FAM-D34).

This module has no `from __future__ import annotations`: FastAPI reads the annotations of the handlers, which refer to names that
are local to `build_api`.
"""

import base64
import hashlib
import hmac
import json
import logging
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool

from socratic_ai_tutor.family.adapters.http_portal_auth import Authenticators, SessionGrant
from socratic_ai_tutor.family.adapters.http_portal_models import (
    AcknowledgeBody,
    AdultEnrolBody,
    ConsentBody,
    DeletionConfirmBody,
    HouseholdEnrolBody,
    InvitationCodeBody,
    LimitBody,
    MinorCreateBody,
    MinorPatchBody,
    OwnPatchBody,
    SignInBody,
)
from socratic_ai_tutor.family.adapters.http_portal_security import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    PortalError,
    csrf_token_for,
)
from socratic_ai_tutor.family.adapters.http_portal_services import (
    FORBIDDEN_STATES,
    INVALID_STATES,
    NOT_FOUND_CODES,
    LearnerState,
    PortalServices,
    plain_state,
)
from socratic_ai_tutor.family.adapters.http_portal_texts import PortalTextCatalog
from socratic_ai_tutor.family.application.consent import ConsentRequest
from socratic_ai_tutor.family.application.enrolment import EnrolmentPolicy, EnrolmentService, zone_exists
from socratic_ai_tutor.family.application.purge import PURGE_WITHIN
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.household import Contact, LearnerProfile, TimeZone
from socratic_ai_tutor.family.domain.learner_gate import MIN_START_S, Party
from socratic_ai_tutor.progress.contracts import Audience
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import is_valid_id
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError

GUARDIAN_STOPPED = "GuardianStopped"  # `001`'s EndReason for a stop from the guardian's screen (FR-TUT-12)
PURGE_DAYS = PURGE_WITHIN.days
LIMIT_STEP_MINUTES = 5


def refusal_error(code: str, *, error: str = "refused") -> PortalError:
    """What a person is told when a service refused: a learner that is not theirs is not found; a request that is wrong is
    `invalid_request`; a party that may not is `403`; anything else is a state of the world (`409`). The detail is a plain state, never
    the internal code."""
    if code in NOT_FOUND_CODES:
        return PortalError(404, "not_found")
    state = plain_state(code)
    if state in INVALID_STATES:
        return PortalError(422, "invalid_request", state)
    if state in FORBIDDEN_STATES:
        return PortalError(403, error, state)
    return PortalError(409, error, state)


# --- what a response holds -------------------------------------------------------------------------------------------------


def _minutes(seconds: int) -> int:
    return seconds // 60


def consent_json(state: LearnerState) -> dict[str, Any]:
    return {"status": state.consent, "scopes": list(state.scopes), "reconsent_needed": state.reconsent_missing > 0}


def state_json(state: LearnerState) -> dict[str, Any]:
    """The gate as its account holder sees it: no epoch, no session id, no ledger; minutes rounded down for people."""
    return {
        "consent": consent_json(state),
        "limit": {"minutes": _minutes(state.limit_setting_s), "today_minutes": _minutes(state.today_limit_s),
                  "used_minutes": _minutes(state.used_s), "remaining_minutes": _minutes(state.remaining_s)},
        "lesson": {"running": state.lesson_session is not None},
        "safety": {"pending": list(state.safety_causes)},
    }


def profile_json(profile: LearnerProfile, *, own: bool = False) -> dict[str, Any]:
    """A profile for its account holder: a nickname, the declared band and jurisdiction, the zone; an adult's own contact only to them."""
    body: dict[str, Any] = {"nickname": profile.nickname.reveal(), "band": profile.band.value,
                            "jurisdiction": profile.jurisdiction.reveal(), "time_zone": profile.time_zone.reveal()}
    if own and profile.contact is not None:
        body["contact"] = {"channel": profile.contact.channel, "address": profile.contact.address.reveal()}
    return body


def learner_json(learner_id: str, profile: LearnerProfile | None, state: LearnerState, *, own: bool = False) -> dict[str, Any]:
    """A learner's profile and state, for their account holder. A learner whose deletion was asked for shows no profile: it waits for
    the purge and there is nothing to read (FR-FAM-7)."""
    body: dict[str, Any] = {"learner_id": learner_id, "profile": None, **state_json(state)}
    if profile is not None and state.consent != "deleted":
        body["profile"] = profile_json(profile, own=own)
    return body


def _contact(channel: str, address: str) -> Contact:
    try:
        return Contact(channel, GuardianContact(address))
    except ValueError:
        raise PortalError(422, "invalid_request", "contact_invalid") from None


def _nickname(value: str) -> Nickname:
    try:
        return Nickname(value)
    except ValueError:
        raise PortalError(422, "invalid_request", "nickname_invalid") from None


def _zone(value: str) -> TimeZone:
    try:
        zone = TimeZone(value)
    except ValueError:
        raise PortalError(422, "invalid_request", "time_zone_invalid") from None
    if not zone_exists(zone.reveal()):
        raise PortalError(422, "invalid_request", "time_zone_invalid")
    return zone


# --- the deletion's confirmation ---------------------------------------------------------------------------------------------


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def deletion_challenge(key: bytes, actor_id: str, learner_id: str, expires_at: int) -> str:
    """The step between asking for a deletion and confirming it: a token that names the person who asked and the learner and ends."""
    body = _b64(json.dumps({"a": actor_id, "c": learner_id, "e": expires_at}, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_b64(hmac.new(key, b'deletion|' + body.encode('ascii'), hashlib.sha256).digest())}"


def challenge_valid(key: bytes, token: str, actor_id: str, learner_id: str, now: int) -> bool:
    if token.count(".") != 1:
        return False
    body, signature = token.split(".")
    try:
        expected = _b64(hmac.new(key, b"deletion|" + body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(signature.encode("ascii"), expected.encode("ascii")):
            return False
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, UnicodeError):
        return False
    return (isinstance(payload, dict) and payload.get("a") == actor_id and payload.get("c") == learner_id
            and isinstance(payload.get("e"), int) and payload["e"] > now)


def typed_matches(typed: str, nickname: str) -> bool:
    """The typed confirmation names the learner: the nickname, whatever the form the keyboard produced (NFC), the case and the margins."""
    def fold(text: str) -> str:
        return unicodedata.normalize("NFC", text).strip().casefold()
    return fold(typed) != "" and fold(typed) == fold(nickname)


# --- the router --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Subject:
    """Who acts and on whom: the party (a guardian that covers the learner, or the learner themself) and the learner. What every
    account holder's route works with."""

    party: Party
    learner_id: str

    @property
    def actor_id(self) -> str:
        return self.party.guardian_id if isinstance(self.party, GuardianScope) else self.party.learner_id

    @property
    def audience(self) -> Audience:
        return "guardian" if isinstance(self.party, GuardianScope) else "learner"


LearnerContext = Subject  # the name of the earlier design, which only a guardian had


def build_api(*, services: PortalServices, authenticators: Authenticators, enrolment: EnrolmentService, texts: PortalTextCatalog,
              clock: Clock, csrf_key: bytes, offered_scopes: frozenset[str], deletion_ttl_s: int, logger: logging.Logger) -> APIRouter:
    router = APIRouter(prefix="/api")
    household, consent, gates, limits = services.household, services.consent, services.gates, services.limits
    policy: EnrolmentPolicy = enrolment.policy

    def token_of(request: Request) -> str | None:
        return request.cookies.get(SESSION_COOKIE)

    def guardian_scope(request: Request) -> GuardianScope:
        scope = authenticators.guardians.verify(token_of(request))
        if scope is None:
            raise PortalError(401, "unauthenticated")
        return scope

    def learner_scope(request: Request) -> LearnerScope:
        scope = authenticators.learners.verify(token_of(request))
        if scope is None:
            raise PortalError(401, "unauthenticated")
        return scope

    Guardian = Annotated[GuardianScope, Depends(guardian_scope)]
    Learner = Annotated[LearnerScope, Depends(learner_scope)]

    def own_profile(scope: LearnerScope) -> LearnerProfile:
        profile = household.own_profile(scope)
        if isinstance(profile, Refused):
            raise refusal_error(profile.code)
        return profile

    def learner_subject(learner_id: str, scope: Guardian) -> Subject:
        if not is_valid_id(learner_id) or not scope.covers(learner_id):
            raise PortalError(404, "not_found")  # another household's learner and an unknown one are the same answer
        return Subject(scope, learner_id)

    def adult_subject(scope: Learner) -> Subject:
        if own_profile(scope).band is not AgeBand.ADULT:
            raise PortalError(403, "refused", "not_allowed")  # a minor's own screen is read-only: the gate would refuse as well
        return Subject(scope, scope.learner_id)

    def own_subject(scope: Learner) -> Subject:
        return Subject(scope, scope.learner_id)

    LearnerSubject = Annotated[Subject, Depends(learner_subject)]

    def state_of(subject: Subject) -> LearnerState:
        state = gates.state_of(subject.party, subject.learner_id)
        if isinstance(state, Refused):
            raise refusal_error(state.code)
        return state

    def profile_of(subject: Subject) -> LearnerProfile:
        found = household.learner(subject.party, subject.learner_id) if isinstance(subject.party, GuardianScope) \
            else household.own_profile(subject.party)
        if isinstance(found, Refused):
            raise refusal_error(found.code)
        return found

    def begin(response: Response, grant: SessionGrant | None, *, error: str = "sign_in_failed") -> str:
        if grant is None:
            raise PortalError(401, error)
        csrf = csrf_token_for(csrf_key, grant.token)
        _session_cookie(response, SESSION_COOKIE, grant.token, grant.max_age_s)
        _session_cookie(response, CSRF_COOKIE, csrf, None)
        return csrf

    def options(band: AgeBand | None) -> dict[str, Any]:
        found: dict[str, Any] = {"scopes": sorted(offered_scopes), "min_start_minutes": _minutes(MIN_START_S), "purge_days": PURGE_DAYS,
                                 "ai_notice_version": texts.current_version()}
        if band is not None:
            bounds = limits.bounds(band)
            found["limit_minutes"] = {"min": _minutes(bounds.minimum_s), "max": _minutes(bounds.maximum_s),
                                      "default": _minutes(bounds.default_s), "step": LIMIT_STEP_MINUTES}
        return found

    # --- sessions and enrolment: the only routes with no session ---------------------------------------------------------------

    @router.get("/session/options")
    def sign_in_options() -> dict[str, Any]:
        guardians, learners = authenticators.guardians.options(), authenticators.learners.options()
        return {
            "guardian": {"kind": guardians.kind, "choices": list(guardians.choices)},
            "learner": {"kind": learners.kind, "choices": list(learners.choices)},
            "enrolment": {"open": not policy.is_closed, "bands": sorted(band.value for band in policy.bands),
                          "jurisdictions": sorted(admission.jurisdiction for admission in policy.admissions)},
        }

    @router.post("/session")
    def sign_in(body: SignInBody, response: Response) -> dict[str, Any]:
        return {"csrf_token": begin(response, authenticators.guardians.sign_in(body.proof))}

    @router.post("/self/session")
    def learner_sign_in(body: SignInBody, response: Response) -> dict[str, Any]:
        return {"csrf_token": begin(response, authenticators.learners.sign_in(body.proof))}

    @router.post("/self/session/invitation")
    def redeem_invitation(body: InvitationCodeBody, response: Response) -> dict[str, Any]:
        return {"csrf_token": begin(response, authenticators.learners.redeem(body.code))}

    @router.delete("/session")
    def sign_out(request: Request, response: Response) -> dict[str, Any]:
        token = token_of(request)
        authenticators.guardians.sign_out(token)
        authenticators.learners.sign_out(token)  # each ignores a cookie that is not its own
        for name in (SESSION_COOKIE, CSRF_COOKIE):
            response.delete_cookie(name, path="/", secure=True, httponly=True, samesite="strict")
        return {"signed_out": True}

    @router.get("/me")
    def me(request: Request, response: Response) -> dict[str, Any]:
        token = token_of(request)
        csrf = csrf_token_for(csrf_key, token or "")
        guardian = authenticators.guardians.verify(token)
        if guardian is not None:
            _session_cookie(response, CSRF_COOKIE, csrf, None)  # the same token again: a reload finds its way back
            return {"role": "guardian", "learner_ids": sorted(guardian.learner_ids), "csrf_token": csrf, "options": options(AgeBand.MINOR)}
        learner = authenticators.learners.verify(token)
        if learner is None:
            raise PortalError(401, "unauthenticated")
        band = own_profile(learner).band
        _session_cookie(response, CSRF_COOKIE, csrf, None)
        return {"role": band.value, "learner_id": learner.learner_id, "csrf_token": csrf,
                "options": options(band if band is AgeBand.ADULT else None)}

    @router.get("/texts")
    def legal_texts() -> dict[str, object]:
        return texts.as_json()  # drafts, marked as such; the declarations and the refusals are read before there is a session

    @router.post("/enrol/adult", status_code=201)
    def enrol_adult(body: AdultEnrolBody, response: Response) -> dict[str, Any]:
        contact = _contact(body.channel, body.contact)
        profile = enrolment.enrol_adult(body.age_band, body.jurisdiction, body.time_zone, _nickname(body.nickname), contact)
        if isinstance(profile, Refused):
            raise refusal_error(profile.code)
        csrf = begin(response, authenticators.learners.enrol(profile.learner_id), error="sign_in_unavailable")
        subject = Subject(household.learner_scope(profile.learner_id), profile.learner_id)
        return {"csrf_token": csrf, "role": "adult", "learner": learner_json(profile.learner_id, profile, state_of(subject), own=True)}

    @router.post("/enrol/household", status_code=201)
    def enrol_household(body: HouseholdEnrolBody, response: Response) -> dict[str, Any]:
        try:
            guardian_contact = GuardianContact(body.guardian_contact)
        except ValueError:
            raise PortalError(422, "invalid_request", "contact_invalid") from None
        made = enrolment.enrol_household(guardian_contact, body.channel, body.age_band, body.jurisdiction, body.time_zone,
                                         _nickname(body.nickname))
        if isinstance(made, Refused):
            raise refusal_error(made.code)
        created, profile = made
        csrf = begin(response, authenticators.guardians.enrol(created.guardians[0].guardian_id), error="sign_in_unavailable")
        return {"csrf_token": csrf, "role": "guardian", "learner_ids": [profile.learner_id]}

    # --- a guardian's learners ------------------------------------------------------------------------------------------------

    @router.get("/learners")
    def list_learners(scope: Guardian) -> dict[str, Any]:
        found = []
        for learner_id in sorted(scope.learner_ids):
            profile = household.learner(scope, learner_id)
            state = gates.state_of(scope, learner_id)
            if isinstance(profile, Refused) or isinstance(state, Refused):
                continue  # purged, or not yet complete: not listed
            found.append(learner_json(learner_id, profile, state))
        return {"learners": found}

    @router.post("/learners", status_code=201)
    def add_minor(body: MinorCreateBody, scope: Guardian) -> dict[str, Any]:
        created = enrolment.enrol_minor(scope, body.age_band, body.jurisdiction, body.time_zone, _nickname(body.nickname))
        if isinstance(created, Refused):
            raise refusal_error(created.code)
        try:
            fresh = household.guardian_scope(scope.guardian_id)  # the scope that the request came with does not hold the new learner
        except ScopeError:
            raise PortalError(404, "not_found") from None
        return learner_json(created.learner_id, created, state_of(Subject(fresh, created.learner_id)))

    @router.get("/learners/{learner_id}")
    def read_minor(subject: LearnerSubject) -> dict[str, Any]:
        return learner_json(subject.learner_id, profile_of(subject), state_of(subject))

    @router.patch("/learners/{learner_id}")
    def update_minor(body: MinorPatchBody, subject: LearnerSubject) -> dict[str, Any]:
        if body.changes_nothing:
            raise PortalError(422, "invalid_request", "nothing_to_change")
        current = profile_of(subject)
        changes: dict[str, Any] = {}
        if body.nickname is not None:
            changes["nickname"] = _nickname(body.nickname)
        if body.time_zone is not None:
            changes["time_zone"] = _zone(body.time_zone)
        assert isinstance(subject.party, GuardianScope)
        updated = household.update_learner(subject.party, replace(current, **changes))
        if isinstance(updated, Refused):
            raise refusal_error(updated.code)
        return learner_json(subject.learner_id, updated, state_of(subject))

    @router.post("/learners/{learner_id}/invitation")
    def invite(subject: LearnerSubject) -> dict[str, Any]:
        assert isinstance(subject.party, GuardianScope)
        invitation = authenticators.learners.invite(subject.party, subject.learner_id)
        if invitation is None:
            raise PortalError(404, "not_found")
        return {"invitation": {"code": invitation.code, "expires_in_s": invitation.expires_in_s}}

    @router.delete("/learners/{learner_id}/lesson")
    def stop_lesson(subject: LearnerSubject) -> dict[str, Any]:
        session = state_of(subject).lesson_session
        if session is None:
            raise PortalError(409, "refused", "no_lesson_running")
        try:
            services.closer.end_session(subject.learner_id, session, GUARDIAN_STOPPED)
        except Exception as error:  # noqa: BLE001  (the tutoring service is outside this process: its failure is a 503, never an escape)
            logger.warning("portal.lessons_unavailable type=%s", type(error).__name__)
            raise PortalError(503, "lessons_unavailable") from None
        return {"lesson": {"running": False}}

    # --- a learner's own screen ---------------------------------------------------------------------------------------------

    @router.get("/self")
    def read_self(subject: Annotated[Subject, Depends(own_subject)]) -> dict[str, Any]:
        profile = profile_of(subject)
        if profile.band is AgeBand.MINOR:  # a minor's own screen: their nickname and band, and nothing that is the guardian's
            return {"learner_id": subject.learner_id, "role": "minor", "profile": {"nickname": profile.nickname.reveal(), "band": "minor"}}
        return {"role": "adult", **learner_json(subject.learner_id, profile, state_of(subject), own=True)}

    @router.patch("/self")
    def update_self(body: OwnPatchBody, subject: Annotated[Subject, Depends(adult_subject)]) -> dict[str, Any]:
        if body.changes_nothing:
            raise PortalError(422, "invalid_request", "nothing_to_change")
        if not body.contact_is_whole:
            raise PortalError(422, "invalid_request", "contact_invalid")
        current = profile_of(subject)
        changes: dict[str, Any] = {}
        if body.nickname is not None:
            changes["nickname"] = _nickname(body.nickname)
        if body.time_zone is not None:
            changes["time_zone"] = _zone(body.time_zone)
        if body.channel is not None and body.contact is not None:
            changes["contact"] = _contact(body.channel, body.contact)
        assert isinstance(subject.party, LearnerScope)
        updated = household.update_own_profile(subject.party, replace(current, **changes))
        if isinstance(updated, Refused):
            raise refusal_error(updated.code)
        return {"role": "adult", **learner_json(subject.learner_id, updated, state_of(subject), own=True)}

    # --- what the account holder does: the same for a guardian of a minor and for an adult ---------------------------------------

    def consent_request(body: ConsentBody, subject: Subject, request: Request) -> ConsentRequest:
        evidence = body.evidence_ref
        if isinstance(subject.party, LearnerScope):  # an adult's evidence is their authenticated session: never what the client says
            evidence = authenticators.learners.session_ref(token_of(request)) or ""
        return ConsentRequest(frozenset(body.scopes), frozenset(body.accepted_disclosure), body.ai_notice_version, evidence,
                              body.research_assent)

    def account_routes(prefix: str, subject_of: Callable[..., Subject]) -> None:
        Holder = Annotated[Subject, Depends(subject_of)]

        @router.get(prefix + "/consent")
        def consent_view(subject: Holder) -> dict[str, Any]:
            state = state_of(subject)
            offer = consent.offer(offered_scopes)
            return {
                "consent": consent_json(state),
                "offer": {
                    "ai_notice_version": offer.ai_notice_version,
                    "scopes": sorted(offered_scopes),
                    "processors": [
                        {"entry_hash": item.entry_hash, "processor": item.processor, "legal_entity": item.legal_entity,
                         "region": item.region, "purpose": item.purpose, "data_categories": list(item.data_categories),
                         "retention": item.retention, "scopes": sorted(item.scopes)}
                        for item in offer.items
                    ],
                },
            }

        @router.post(prefix + "/consent", status_code=201)
        def grant_consent(body: ConsentBody, subject: Holder, request: Request) -> dict[str, Any]:
            done = consent.grant(subject.party, subject.learner_id, consent_request(body, subject, request))
            if isinstance(done, Refused):
                raise refusal_error(done.code)
            return {"consent": consent_json(state_of(subject))}

        @router.put(prefix + "/consent")
        def update_consent(body: ConsentBody, subject: Holder, request: Request) -> dict[str, Any]:
            done = consent.update(subject.party, subject.learner_id, consent_request(body, subject, request))
            if isinstance(done, Refused):
                raise refusal_error(done.code)
            return {"consent": consent_json(state_of(subject))}

        @router.delete(prefix + "/consent")
        def revoke_consent(subject: Holder) -> dict[str, Any]:
            done = consent.revoke(subject.party, subject.learner_id)
            if isinstance(done, Refused):
                raise refusal_error(done.code)
            return {"consent": consent_json(state_of(subject))}

        @router.put(prefix + "/limit")
        def set_limit(body: LimitBody, subject: Holder) -> dict[str, Any]:
            done = limits.set_daily_limit(subject.party, subject.learner_id, body.minutes * 60)
            if isinstance(done, Refused):
                raise refusal_error(done.code)
            return {"limit": {"minutes": _minutes(done.setting_s), "applies_from": done.applies_from.isoformat()}}

        @router.post(prefix + "/safety/acknowledgement")
        def acknowledge(body: AcknowledgeBody, subject: Holder) -> dict[str, Any]:
            if not is_valid_id(body.cause):
                raise PortalError(422, "invalid_request", "invalid_request")
            done = services.safety_ack.acknowledge(subject.party, subject.learner_id, body.cause)
            if isinstance(done, Refused):
                raise refusal_error(done.code)
            return {"safety": {"pending_count": done.blocks_left}}

        @router.post(prefix + "/deletion")
        def request_deletion(subject: Holder) -> dict[str, Any]:
            if state_of(subject).consent == "deleted":
                raise PortalError(409, "refused", "consent_deleted")
            expires = int(clock.now().timestamp()) + deletion_ttl_s
            challenge = deletion_challenge(csrf_key, subject.actor_id, subject.learner_id, expires)
            return {"deletion": {"challenge": challenge, "expires_in_s": deletion_ttl_s, "purge_within_days": PURGE_DAYS}}

        @router.post(prefix + "/deletion/confirm")
        def confirm_deletion(body: DeletionConfirmBody, subject: Holder) -> dict[str, Any]:
            if not challenge_valid(csrf_key, body.challenge, subject.actor_id, subject.learner_id, int(clock.now().timestamp())):
                raise PortalError(409, "refused", "confirmation_expired")
            if not typed_matches(body.typed, profile_of(subject).nickname.reveal()):
                raise PortalError(409, "refused", "confirmation_mismatch")
            done = consent.delete(subject.party, subject.learner_id)
            if isinstance(done, Refused):
                raise refusal_error(done.code)
            return {"deletion": {"state": "requested", "purge_within_days": PURGE_DAYS}}

    account_routes("/learners/{learner_id}", learner_subject)
    account_routes("/self", adult_subject)

    # --- progress: a guardian's report of a minor, a learner's own ------------------------------------------------------------

    def progress_routes(prefix: str, subject_of: Callable[..., Subject]) -> None:
        Reader = Annotated[Subject, Depends(subject_of)]

        @router.get(prefix + "/progress")
        async def progress(subject: Reader) -> dict[str, Any]:
            state = await run_in_threadpool(state_of, subject)
            if state.consent == "deleted":
                raise PortalError(409, "refused", "consent_deleted")
            try:
                view = await services.reports.view(subject.party, subject.learner_id)
            except ScopeError:
                raise PortalError(404, "not_found") from None
            concepts = sorted({d.concept_id for d in view.met} | {d.concept_id for d in view.articulated} | set(view.understood))
            labels = await services.labels.labels(concepts)
            try:
                name = await run_in_threadpool(lambda: profile_of(subject).nickname) if subject.audience == "guardian" else None
                text: str | None = await services.reports.text(subject.party, subject.learner_id, subject.audience, name=name)
            except ScopeError:
                raise PortalError(404, "not_found") from None
            except ValueError:  # a concept without a label: no text is made rather than an opaque id shown (LRN-D6)
                text = None

            def dated(items: Any) -> list[dict[str, str]]:
                return [{"concept": labels[d.concept_id], "day": d.day.isoformat()} for d in items if d.concept_id in labels]

            return {
                "cut_off": view.cut_off,
                "met": dated(view.met),
                "articulated": dated(view.articulated),
                "understood": [labels[item] for item in view.understood if item in labels],
                "sessions_completed": view.sessions_completed,
                "active_minutes": view.active_minutes,
                "complete": all(concept in labels for concept in concepts),
                "text": text,
            }

    progress_routes("/learners/{learner_id}", learner_subject)
    progress_routes("/self", own_subject)

    return router


def _session_cookie(response: Response, name: str, value: str, max_age_s: int | None) -> None:
    response.set_cookie(name, value, max_age=max_age_s, path="/", secure=True, httponly=True, samesite="strict")


__all__ = ["LearnerContext", "Subject", "build_api", "challenge_valid", "deletion_challenge", "refusal_error", "typed_matches"]
