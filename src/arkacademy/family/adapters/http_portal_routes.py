"""The routes of the parent portal's API (specs/004-family user stories 1 to 7; specs/002-learner-progress FR-LRN-6, FR-LRN-7).

Every route that is not the sign-in takes the guardian's `GuardianScope` from the authenticator and passes it to the services; no
route reads who the guardian is from a body, a query or a path. A child's id in a path is checked against the scope before any
service is called (`child_context`) and the services check it again: a child of another household, an unknown child and a child
already purged are the same `404 {"error": "not_found"}`. A route returns a child's nickname and interests only where it returns
that child's own profile to their guardian (the list, the read, the create and the update); no other answer and no log line holds
them. Refusals are plain states (`http_portal_services.PLAIN_STATES`), never internal codes.

This module has no `from __future__ import annotations`: FastAPI reads the annotations of the handlers, which refer to names that
are local to `build_api`.
"""

import base64
import hashlib
import hmac
import json
import logging
import unicodedata
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool

from arkacademy.family.adapters.http_portal_auth import GuardianAuthenticator
from arkacademy.family.adapters.http_portal_models import (
    AcknowledgeBody,
    ChildCreateBody,
    ChildPatchBody,
    ConsentBody,
    DeletionConfirmBody,
    LimitBody,
    SignInBody,
)
from arkacademy.family.adapters.http_portal_security import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    PortalError,
    csrf_token_for,
)
from arkacademy.family.adapters.http_portal_services import (
    INVALID_STATES,
    NOT_FOUND_CODES,
    ChildState,
    PortalServices,
    plain_state,
)
from arkacademy.family.adapters.http_portal_texts import LANGUAGES, PortalTextCatalog
from arkacademy.family.application.consent import ConsentRequest
from arkacademy.family.application.purge import PURGE_WITHIN
from arkacademy.family.application.refusal import Refused
from arkacademy.family.contracts import GateRefusal
from arkacademy.family.domain.child_gate import (
    MAX_CLASS_LIMIT_S,
    MAX_DAILY_LIMIT_S,
    MIN_CLASS_LIMIT_S,
    MIN_DAILY_LIMIT_S,
    MIN_START_S,
)
from arkacademy.family.domain.household import AGE_BANDS, ChildProfile
from arkacademy.progress.contracts import Language
from arkacademy.shared.childdata import Interests, Nickname
from arkacademy.shared.clock import Clock
from arkacademy.shared.ids import is_valid_id
from arkacademy.shared.scope import GuardianScope, ScopeError

GUARDIAN_STOPPED = "GuardianStopped"  # `001`'s EndReason for a stop from the guardian's screen (FR-TUT-12)
PURGE_DAYS = PURGE_WITHIN.days
LIMIT_STEP_MINUTES = 5
CLASS_LIMIT_STEP_MINUTES = 15  # a marked proposal, like the class limit's range (FAM-Q12)


def refusal_error(code: str, *, error: str = "refused") -> PortalError:
    """What a guardian is told when a service refused: a child that is not theirs is not found; a request that is wrong is
    `invalid_request`; anything else is a state of the world (`409`). The detail is a plain state, never the internal code."""
    if code in NOT_FOUND_CODES:
        return PortalError(404, "not_found")
    state = plain_state(code)
    if state in INVALID_STATES:
        return PortalError(422, "invalid_request", state)
    return PortalError(409, error, state)


# --- what a response holds -------------------------------------------------------------------------------------------------


def _minutes(seconds: int) -> int:
    return seconds // 60


def consent_json(state: ChildState) -> dict[str, Any]:
    return {"status": state.consent, "scopes": list(state.scopes), "reconsent_needed": state.reconsent_missing > 0}


def state_json(state: ChildState) -> dict[str, Any]:
    """The gate as a guardian sees it: no epoch, no session id, no ledger; minutes rounded down for people."""
    return {
        "consent": consent_json(state),
        "limit": {"minutes": _minutes(state.limit_setting_s), "today_minutes": _minutes(state.today_limit_s),
                  "used_minutes": _minutes(state.used_s), "remaining_minutes": _minutes(state.remaining_s)},
        "lesson": {"running": state.lesson_session is not None},
        # the child's place in live classes (FAM-2026-12-02): whether they are in one now, and the class minutes beside the lesson minutes
        "group": {"in_class": state.in_class,
                  "limit": {"minutes": _minutes(state.class_limit_setting_s), "today_minutes": _minutes(state.today_class_limit_s),
                            "used_minutes": _minutes(state.class_used_s), "remaining_minutes": _minutes(state.class_remaining_s)}},
        "safety": {"pending": list(state.safety_causes)},
    }


def child_json(child_id: str, profile: ChildProfile | None, state: ChildState) -> dict[str, Any]:
    """A child's own profile and state, for their guardian. A child whose deletion was asked for shows no profile: it waits for
    the purge and there is nothing to read (FR-FAM-7)."""
    body: dict[str, Any] = {"child_id": child_id, "profile": None, **state_json(state)}
    if profile is not None and state.consent != "deleted":
        body["profile"] = {"nickname": profile.nickname.reveal(), "age_band": profile.age_band,
                           "interests": list(profile.interests.reveal())}
    return body


def _typed_profile(nickname: str, interests: list[str]) -> tuple[Nickname, Interests]:
    try:
        name = Nickname(nickname)
    except ValueError:
        raise PortalError(422, "invalid_request", "nickname_invalid") from None
    try:
        picked = Interests(tuple(interests))
    except ValueError:
        raise PortalError(422, "invalid_request", "interests_invalid") from None
    return name, picked


# --- the deletion's confirmation ---------------------------------------------------------------------------------------------


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def deletion_challenge(key: bytes, guardian_id: str, child_id: str, expires_at: int) -> str:
    """The step between asking for a deletion and confirming it: a token that names the guardian and the child and ends."""
    body = _b64(json.dumps({"g": guardian_id, "c": child_id, "e": expires_at}, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_b64(hmac.new(key, b'deletion|' + body.encode('ascii'), hashlib.sha256).digest())}"


def challenge_valid(key: bytes, token: str, guardian_id: str, child_id: str, now: int) -> bool:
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
    return (isinstance(payload, dict) and payload.get("g") == guardian_id and payload.get("c") == child_id
            and isinstance(payload.get("e"), int) and payload["e"] > now)


def typed_matches(typed: str, nickname: str) -> bool:
    """The typed confirmation names the child: the nickname, whatever the form the keyboard produced (NFC), the case and the margins."""
    def fold(text: str) -> str:
        return unicodedata.normalize("NFC", text).strip().casefold()
    return fold(typed) != "" and fold(typed) == fold(nickname)


# --- the router --------------------------------------------------------------------------------------------------------------


class ChildContext:
    """A guardian and a child that is in their scope: what every `/children/{child_id}` route works with."""

    def __init__(self, scope: GuardianScope, child_id: str) -> None:
        self.scope = scope
        self.child_id = child_id


def build_api(*, services: PortalServices, authenticator: GuardianAuthenticator, texts: PortalTextCatalog, clock: Clock, csrf_key: bytes,
              offered_scopes: frozenset[str], offered_interests: frozenset[str], lesson_budget_s: int, deletion_ttl_s: int,
              logger: logging.Logger) -> APIRouter:
    router = APIRouter(prefix="/api")
    household, consent, gates = services.household, services.consent, services.gates

    def current_scope(request: Request) -> GuardianScope:
        scope = authenticator.verify(request.cookies.get(SESSION_COOKIE))
        if scope is None:
            raise PortalError(401, "unauthenticated")
        return scope

    Guardian = Annotated[GuardianScope, Depends(current_scope)]

    def child_context(child_id: str, scope: Guardian) -> ChildContext:
        if not is_valid_id(child_id) or not scope.covers(child_id):
            raise PortalError(404, "not_found")  # another household's child and an unknown one are the same answer
        return ChildContext(scope, child_id)

    Child = Annotated[ChildContext, Depends(child_context)]

    def state_of(scope: GuardianScope, child_id: str) -> ChildState:
        state = gates.state_of(scope, child_id)
        if isinstance(state, Refused):
            raise refusal_error(state.code)
        return state

    def profile_of(scope: GuardianScope, child_id: str) -> ChildProfile:
        profile = household.child(scope, child_id)
        if isinstance(profile, Refused):
            raise refusal_error(profile.code)
        return profile

    # --- the session -----------------------------------------------------------------------------------------------------

    @router.get("/session/options")
    def sign_in_options() -> dict[str, Any]:
        options = authenticator.options()
        return {"kind": options.kind, "choices": list(options.choices)}

    @router.post("/session")
    def sign_in(body: SignInBody, response: Response) -> dict[str, Any]:
        grant = authenticator.sign_in(body.proof)
        if grant is None:
            raise PortalError(401, "sign_in_failed")
        csrf = csrf_token_for(csrf_key, grant.token)
        _session_cookie(response, SESSION_COOKIE, grant.token, grant.max_age_s)
        _session_cookie(response, CSRF_COOKIE, csrf, None)
        return {"csrf_token": csrf}

    @router.delete("/session")
    def sign_out(request: Request, response: Response) -> dict[str, Any]:
        authenticator.sign_out(request.cookies.get(SESSION_COOKIE))
        for name in (SESSION_COOKIE, CSRF_COOKIE):
            response.delete_cookie(name, path="/", secure=True, httponly=True, samesite="strict")
        return {"signed_out": True}

    @router.get("/me")
    def me(request: Request, response: Response, scope: Guardian) -> dict[str, Any]:
        csrf = csrf_token_for(csrf_key, request.cookies.get(SESSION_COOKIE) or "")
        _session_cookie(response, CSRF_COOKIE, csrf, None)  # the same token again: a reload finds its way back
        return {
            "child_ids": sorted(scope.child_ids),
            "csrf_token": csrf,
            "options": {
                "scopes": sorted(offered_scopes),
                "interests": sorted(offered_interests),
                "age_bands": sorted(AGE_BANDS),
                "limit_minutes": {"min": _minutes(MIN_DAILY_LIMIT_S), "max": _minutes(MAX_DAILY_LIMIT_S), "step": LIMIT_STEP_MINUTES},
                "class_limit_minutes": {"min": _minutes(MIN_CLASS_LIMIT_S), "max": _minutes(MAX_CLASS_LIMIT_S),
                                        "step": CLASS_LIMIT_STEP_MINUTES},
                "lesson_minutes": _minutes(lesson_budget_s),
                "min_start_minutes": _minutes(MIN_START_S),
                "purge_days": PURGE_DAYS,
                "ai_notice_version": texts.current_version(),
            },
        }

    @router.get("/texts")
    def legal_texts(scope: Guardian) -> dict[str, object]:
        return texts.as_json()

    # --- children -----------------------------------------------------------------------------------------------------------

    @router.get("/children")
    def list_children(scope: Guardian) -> dict[str, Any]:
        children = []
        for child_id in sorted(scope.child_ids):
            profile = household.child(scope, child_id)
            state = gates.state_of(scope, child_id)
            if isinstance(profile, Refused) or isinstance(state, Refused):
                continue  # purged, or not yet complete: not listed
            children.append(child_json(child_id, profile, state))
        return {"children": children}

    @router.post("/children", status_code=201)
    def create_child(body: ChildCreateBody, scope: Guardian) -> dict[str, Any]:
        nickname, interests = _typed_profile(body.nickname, body.interests)
        created = household.add_child(scope, nickname, body.age_band, interests)
        if isinstance(created, Refused):
            raise refusal_error(created.code)
        try:
            fresh = household.guardian_scope(scope.guardian_id)  # the scope that the request came with does not hold the new child
        except ScopeError:
            raise PortalError(404, "not_found") from None
        return child_json(created.child_id, created, state_of(fresh, created.child_id))

    @router.get("/children/{child_id}")
    def read_child(ctx: Child) -> dict[str, Any]:
        return child_json(ctx.child_id, profile_of(ctx.scope, ctx.child_id), state_of(ctx.scope, ctx.child_id))

    @router.patch("/children/{child_id}")
    def update_child(body: ChildPatchBody, ctx: Child) -> dict[str, Any]:
        if body.changes_nothing:
            raise PortalError(422, "invalid_request", "nothing_to_change")
        current = profile_of(ctx.scope, ctx.child_id)
        nickname, interests = current.nickname, current.interests
        if body.nickname is not None or body.interests is not None:
            nickname, interests = _typed_profile(body.nickname if body.nickname is not None else current.nickname.reveal(),
                                                 body.interests if body.interests is not None else list(current.interests.reveal()))
        age_band = current.age_band if body.age_band is None else body.age_band
        updated = household.update_child(ctx.scope, ChildProfile(ctx.child_id, nickname, age_band, interests))
        if isinstance(updated, Refused):
            raise refusal_error(updated.code)
        return child_json(ctx.child_id, updated, state_of(ctx.scope, ctx.child_id))

    # --- consent ----------------------------------------------------------------------------------------------------------

    @router.get("/children/{child_id}/consent")
    def consent_view(ctx: Child) -> dict[str, Any]:
        state = state_of(ctx.scope, ctx.child_id)
        offer = consent.offer(offered_scopes)
        return {
            "consent": consent_json(state),
            "offer": {
                "ai_notice_version": offer.ai_notice_version,
                "scopes": sorted(offered_scopes),
                "processors": [
                    {"entry_hash": item.entry_hash, "processor": item.processor, "legal_entity": item.legal_entity,
                     "region": item.region, "purpose": item.purpose, "data_categories": list(item.data_categories),
                     "scopes": sorted(item.scopes)}
                    for item in offer.items
                ],
            },
        }

    def consent_request(body: ConsentBody) -> ConsentRequest:
        return ConsentRequest(frozenset(body.scopes), frozenset(body.accepted_disclosure), body.ai_notice_version,
                              body.evidence_ref, body.research_assent)

    @router.post("/children/{child_id}/consent", status_code=201)
    def grant_consent(body: ConsentBody, ctx: Child) -> dict[str, Any]:
        done = consent.grant(ctx.scope, ctx.child_id, consent_request(body))
        if isinstance(done, Refused):
            raise refusal_error(done.code)
        return {"consent": consent_json(state_of(ctx.scope, ctx.child_id))}

    @router.put("/children/{child_id}/consent")
    def update_consent(body: ConsentBody, ctx: Child) -> dict[str, Any]:
        done = consent.update(ctx.scope, ctx.child_id, consent_request(body))
        if isinstance(done, Refused):
            raise refusal_error(done.code)
        return {"consent": consent_json(state_of(ctx.scope, ctx.child_id))}

    @router.delete("/children/{child_id}/consent")
    def revoke_consent(ctx: Child) -> dict[str, Any]:
        done = consent.revoke(ctx.scope, ctx.child_id)
        if isinstance(done, Refused):
            raise refusal_error(done.code)
        return {"consent": consent_json(state_of(ctx.scope, ctx.child_id))}

    # --- the daily limit, and starting and stopping a lesson ---------------------------------------------------------------

    @router.put("/children/{child_id}/limit")
    def set_limit(body: LimitBody, ctx: Child) -> dict[str, Any]:
        done = services.limits.set_daily_limit(ctx.scope, ctx.child_id, body.minutes * 60)
        if isinstance(done, Refused):
            raise refusal_error(done.code)
        return {"limit": {"minutes": _minutes(done.setting_s), "applies_from": done.applies_from.isoformat()}}

    @router.put("/children/{child_id}/class-limit")
    def set_class_limit(body: LimitBody, ctx: Child) -> dict[str, Any]:
        """The guardian's class minutes (FAM-D28), from the next local day; the lesson minutes are not touched."""
        done = services.limits.set_class_limit(ctx.scope, ctx.child_id, body.minutes * 60)
        if isinstance(done, Refused):
            raise refusal_error(done.code)
        return {"class_limit": {"minutes": _minutes(done.setting_s), "applies_from": done.applies_from.isoformat()}}

    @router.post("/children/{child_id}/lesson")
    def start_lesson(ctx: Child) -> dict[str, Any]:
        try:
            started = services.lessons.start(ctx.child_id, lesson_budget_s)
        except Exception as error:  # noqa: BLE001  (the tutoring service is outside this process: its failure is a 503, never an escape)
            logger.warning("portal.lessons_unavailable type=%s", type(error).__name__)
            raise PortalError(503, "lessons_unavailable") from None
        if isinstance(started, GateRefusal):
            raise refusal_error(started.code, error="lesson_not_started")
        return {"lesson": {"running": True, "budget_minutes": _minutes(started.budget_s)}}

    @router.delete("/children/{child_id}/lesson")
    def stop_lesson(ctx: Child) -> dict[str, Any]:
        session = state_of(ctx.scope, ctx.child_id).lesson_session
        if session is None:
            raise PortalError(409, "refused", "no_lesson_running")
        try:
            services.closer.end_session(ctx.child_id, session, GUARDIAN_STOPPED)
        except Exception as error:  # noqa: BLE001  (as above)
            logger.warning("portal.lessons_unavailable type=%s", type(error).__name__)
            raise PortalError(503, "lessons_unavailable") from None
        return {"lesson": {"running": False}}

    # --- the safety acknowledgement, deletion and progress -------------------------------------------------------------------

    @router.post("/children/{child_id}/safety/acknowledgement")
    def acknowledge(body: AcknowledgeBody, ctx: Child) -> dict[str, Any]:
        if not is_valid_id(body.cause):
            raise PortalError(422, "invalid_request", "invalid_request")
        done = services.safety_ack.acknowledge(ctx.scope, ctx.child_id, body.cause)
        if isinstance(done, Refused):
            raise refusal_error(done.code)
        return {"safety": {"pending_count": done.blocks_left}}

    @router.post("/children/{child_id}/deletion")
    def request_deletion(ctx: Child) -> dict[str, Any]:
        if state_of(ctx.scope, ctx.child_id).consent == "deleted":
            raise PortalError(409, "refused", "consent_deleted")
        expires = int(clock.now().timestamp()) + deletion_ttl_s
        challenge = deletion_challenge(csrf_key, ctx.scope.guardian_id, ctx.child_id, expires)
        return {"deletion": {"challenge": challenge, "expires_in_s": deletion_ttl_s, "purge_within_days": PURGE_DAYS}}

    @router.post("/children/{child_id}/deletion/confirm")
    def confirm_deletion(body: DeletionConfirmBody, ctx: Child) -> dict[str, Any]:
        if not challenge_valid(csrf_key, body.challenge, ctx.scope.guardian_id, ctx.child_id, int(clock.now().timestamp())):
            raise PortalError(409, "refused", "confirmation_expired")
        profile = profile_of(ctx.scope, ctx.child_id)
        if not typed_matches(body.typed, profile.nickname.reveal()):
            raise PortalError(409, "refused", "confirmation_mismatch")
        done = consent.delete(ctx.scope, ctx.child_id)
        if isinstance(done, Refused):
            raise refusal_error(done.code)
        return {"deletion": {"state": "requested", "purge_within_days": PURGE_DAYS}}

    @router.get("/children/{child_id}/progress")
    async def progress(ctx: Child, lang: str = "ko") -> dict[str, Any]:
        if lang not in LANGUAGES:
            raise PortalError(422, "invalid_request", "language_invalid")
        state = await run_in_threadpool(state_of, ctx.scope, ctx.child_id)
        if state.consent == "deleted":
            raise PortalError(409, "refused", "consent_deleted")
        try:
            view = await services.reports.view(ctx.scope, ctx.child_id)
        except ScopeError:
            raise PortalError(404, "not_found") from None
        words = sorted({d.item_id for d in view.met} | {d.item_id for d in view.recalled} | set(view.mastered))
        labels = await services.labels.labels(words)
        language: Language = "en" if lang == "en" else "ko"
        try:
            text: str | None = await services.reports.text(ctx.scope, ctx.child_id, language)
        except ScopeError:
            raise PortalError(404, "not_found") from None
        except ValueError:  # a word without a label: no text is made rather than an opaque id shown to a guardian (LRN-D6)
            text = None

        def dated(items: Any) -> list[dict[str, str]]:
            return [{"word": labels[d.item_id], "day": d.day.isoformat()} for d in items if d.item_id in labels]

        return {
            "language": lang,
            "cut_off": view.cut_off,
            "met": dated(view.met),
            "recalled": dated(view.recalled),
            "mastered": [labels[item] for item in view.mastered if item in labels],
            "lessons_completed": view.lessons_completed,
            "active_minutes": view.active_minutes,
            "complete": all(word in labels for word in words),
            "text": text,
        }

    return router


def _session_cookie(response: Response, name: str, value: str, max_age_s: int | None) -> None:
    response.set_cookie(name, value, max_age=max_age_s, path="/", secure=True, httponly=True, samesite="strict")


__all__ = ["ChildContext", "build_api", "challenge_valid", "deletion_challenge", "refusal_error", "typed_matches"]
