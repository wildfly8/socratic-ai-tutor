"""A portal over a family world, for the tests: the real services over the in-memory (or PostgreSQL) storage, the real fake
authenticators, a scripted tutoring service that asks the real gate, and a scripted progress service that obeys the scope as the real one
does. Synthetic data only: invented guardians, nicknames and contacts.

`Browser` is one person's browser: its own cookie jar, and a client that sends what a browser sends (the `Origin` of the site and the
CSRF token that the sign-in handed over), so that a test says what it is about and not how a request is made. `Guardian` and `Learner`
are the two kinds of person that sign in.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from socratic_ai_tutor.family.adapters.http_portal import PortalConfig, create_portal_app
from socratic_ai_tutor.family.adapters.http_portal_auth import (
    Authenticators,
    FakeGuardianAuthenticator,
    FakeLearnerAuthenticator,
    FakeSelfConsentVerifier,
)
from socratic_ai_tutor.family.adapters.http_portal_security import CSRF_HEADER
from socratic_ai_tutor.family.adapters.http_portal_services import GateAccess, PortalServices
from socratic_ai_tutor.family.adapters.http_portal_texts import PortalTextCatalog
from socratic_ai_tutor.family.application.consent import ConsentPolicy, ConsentRequest, ConsentService
from socratic_ai_tutor.family.application.enrolment import Admission, EnrolmentPolicy
from socratic_ai_tutor.family.contracts import GateRefusal, GateToken
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.household import Contact, Jurisdiction, LearnerProfile, TimeZone
from socratic_ai_tutor.family.domain.learner_gate import SetSafetyBlock
from socratic_ai_tutor.progress.application.templates import render_text
from socratic_ai_tutor.progress.contracts import Audience, DatedConcept, ReportPeriodView, ReportView
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from tests.fixtures.family.world import SHOWN, World

# A mutation run (`HYPOTHESIS_PROFILE=mutants`, `tools/run_mutmut.py family`) measures the domain and the application, which have their own
# evidence; the portal's tests are adapter tests, heavier by a whole HTTP stack, and the adapters are not mutated.
SKIP_IN_MUTATION_RUNS = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                           reason="adapter tests: a mutation run measures the domain and the application")

ORIGIN = "https://portal.example.test"
OTHER_ORIGIN = "https://evil.example.test"
LABELS = {"concept-brave": "bravery", "concept-calm": "calm", "concept-dog": "dogs"}  # synthetic concept labels, by concept id
BOTH = frozenset({AgeBand.MINOR, AgeBand.ADULT})
OPEN = EnrolmentPolicy(BOTH, (Admission("US", "review-synthetic-1"), Admission("GB", "review-synthetic-2")))  # what a test deployment admits


class ScriptedTutoring:
    """`001` as far as the portal can tell: a learner's start of a lesson asks the real gate in a transaction of the learner's scope
    (`start`, which the portal never calls: FAM-D38), and the guardian's stop releases the lease through it, charging `used_s`."""

    def __init__(self, world: World, *, used_s: int = 300) -> None:
        self._world = world
        self.used_s = used_s
        self.started: list[tuple[str, str]] = []
        self.closed: list[tuple[str, str, str]] = []
        self.fail = False
        self._count = 0

    def start(self, learner_id: str, reserve_s: int = 720) -> str | GateRefusal:
        self._count += 1
        session = f"lesson-{self._count}"
        with self._world.db.begin(scope=LearnerScope(learner_id)) as tx:  # type: ignore[arg-type]
            outcome = self._world.gates.acquire_for_start(tx, learner_id, session, reserve_s)
        if isinstance(outcome, GateRefusal):
            return outcome
        assert not isinstance(outcome, GateToken)
        self.started.append((learner_id, session))
        return session

    def end_session(self, learner_id: str, session_id: str, reason: str) -> None:
        if self.fail:
            raise ConnectionError("the tutoring service is down")
        self.closed.append((learner_id, session_id, reason))
        with self._world.db.begin(scope=LearnerScope(learner_id)) as tx:  # type: ignore[arg-type]
            self._world.gates.release(tx, learner_id, session_id, self.used_s)


class ScriptedLabels:
    async def labels(self, concept_ids: Any) -> Mapping[str, str]:
        return {concept: LABELS[concept] for concept in concept_ids if concept in LABELS}


class ScriptedProgress:
    """`002`'s `LearnerReports`: a report per learner that the test sets, served only to the learner themself or to a guardian whose scope
    holds the learner (`ScopeError` otherwise, as the real service raises), with the real English templates."""

    def __init__(self) -> None:
        self.views: dict[str, ReportView] = {}
        self.calls = 0

    def set(self, learner_id: str, **fields: Any) -> ReportView:
        view = replace(ReportView(learner_id, 1, None, (), (), (), 0, 0), **fields)
        self.views[learner_id] = view
        return view

    async def view(self, scope: LearnerScope | GuardianScope, learner_id: str, period: ReportPeriodView | None = None) -> ReportView:
        self.calls += 1
        if isinstance(scope, GuardianScope):
            scope.learner(learner_id)
        elif scope.learner_id != learner_id:
            raise ScopeError("the learner is not in this scope")
        return self.views.get(learner_id) or ReportView(learner_id, 0, None, (), (), (), 0, 0)

    async def text(self, scope: LearnerScope | GuardianScope, learner_id: str, audience: Audience,
                   period: ReportPeriodView | None = None, name: Nickname | None = None) -> str:
        return render_text(await self.view(scope, learner_id, period), audience, LABELS, name)


def week_of_progress() -> dict[str, Any]:
    """Fields for `ScriptedProgress.set`: two concepts met, one put into the learner's own words and understood, two sessions, 21 minutes."""
    return {
        "met": (DatedConcept("concept-brave", date(2027, 1, 18)), DatedConcept("concept-calm", date(2027, 1, 19))),
        "articulated": (DatedConcept("concept-brave", date(2027, 1, 18)),),
        "understood": ("concept-brave",),
        "sessions_completed": 2,
        "active_minutes": 21,
    }


class Browser:
    """One person's browser: a cookie jar, the origin of the portal and the CSRF token that the sign-in handed over."""

    def __init__(self, app: Any, *, raise_server_exceptions: bool = True) -> None:
        self.client = TestClient(app, base_url=ORIGIN, raise_server_exceptions=raise_server_exceptions)
        self.csrf = ""

    def start(self, path: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """Begins a session by a route that needs none (a sign-in, an invitation, an enrolment): the cookies are kept with the jar, the CSRF
        token is kept here, and the answer is returned."""
        response = self.client.post(path, json=dict(body), headers={"Origin": ORIGIN})
        assert response.status_code in (200, 201), response.text
        found: dict[str, Any] = response.json()
        self.csrf = found["csrf_token"]
        return found

    def headers(self, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        return {"Origin": ORIGIN, CSRF_HEADER: self.csrf, **(extra or {})}

    def get(self, path: str, **kwargs: Any):
        return self.client.get(path, **kwargs)

    def post(self, path: str, json: Any = None, **kwargs: Any):
        return self.client.post(path, json=json, headers=self.headers(kwargs.pop("headers", None)), **kwargs)

    def put(self, path: str, json: Any = None, **kwargs: Any):
        return self.client.put(path, json=json, headers=self.headers(kwargs.pop("headers", None)), **kwargs)

    def patch(self, path: str, json: Any = None, **kwargs: Any):
        return self.client.patch(path, json=json, headers=self.headers(kwargs.pop("headers", None)), **kwargs)

    def delete(self, path: str, **kwargs: Any):
        return self.client.delete(path, headers=self.headers(kwargs.pop("headers", None)), **kwargs)


class Guardian(Browser):
    """A browser of one guardian."""

    def __init__(self, app: Any, persona: str, scope: GuardianScope, *, raise_server_exceptions: bool = True) -> None:
        super().__init__(app, raise_server_exceptions=raise_server_exceptions)
        self.persona = persona
        self.scope = scope

    @property
    def learner_ids(self) -> list[str]:
        return sorted(self.scope.learner_ids)

    def sign_in(self) -> Guardian:
        self.start("/api/session", {"proof": self.persona})
        return self

    def refresh_scope(self, world: World) -> Guardian:
        self.scope = world.household.guardian_scope(self.scope.guardian_id)
        return self


class Learner(Browser):
    """A browser of one learner, an adult or a minor."""

    def __init__(self, app: Any, persona: str, scope: LearnerScope, *, raise_server_exceptions: bool = True) -> None:
        super().__init__(app, raise_server_exceptions=raise_server_exceptions)
        self.persona = persona
        self.scope = scope

    @property
    def learner_id(self) -> str:
        return str(self.scope.learner_id)

    def sign_in(self) -> Learner:
        self.start("/api/self/session", {"proof": self.persona})
        return self

    def redeem(self, code: str) -> Learner:
        self.start("/api/self/session/invitation", {"code": code})
        return self


@dataclass
class PortalRig:
    world: World
    app: Any
    guardian_auth: FakeGuardianAuthenticator
    learner_auth: FakeLearnerAuthenticator
    authenticators: Authenticators
    tutoring: ScriptedTutoring
    progress: ScriptedProgress
    texts: PortalTextCatalog
    config: PortalConfig
    consent: ConsentService
    records: list[logging.LogRecord] = field(default_factory=list)

    def guardian(self, persona: str = "alpha", *, learners: int = 1, sign_in: bool = True,
                 raise_server_exceptions: bool = True) -> Guardian:
        """A guardian with a household of `learners` minors (through the services), registered as a development persona."""
        scope, _ = self.world.family(learners=learners)
        self.guardian_auth.register(persona, scope.guardian_id)
        guardian = Guardian(self.app, persona, scope, raise_server_exceptions=raise_server_exceptions)
        return guardian.sign_in() if sign_in else guardian

    def adult(self, persona: str = "ada", *, sign_in: bool = True, raise_server_exceptions: bool = True) -> Learner:
        """An adult's account (through the services), registered as a development persona."""
        scope = self.world.adult()
        self.learner_auth.register(persona, scope.learner_id)
        learner = Learner(self.app, persona, scope, raise_server_exceptions=raise_server_exceptions)
        return learner.sign_in() if sign_in else learner

    def minor(self, guardian: Guardian, learner_id: str | None = None, *, raise_server_exceptions: bool = True) -> Learner:
        """A minor of the guardian, signed in with the invitation that the guardian made on the portal."""
        target = learner_id or guardian.learner_ids[0]
        invitation = guardian.post(f"/api/learners/{target}/invitation")
        assert invitation.status_code == 200, invitation.text
        learner = Learner(self.app, "", LearnerScope(target), raise_server_exceptions=raise_server_exceptions)  # type: ignore[arg-type]
        return learner.redeem(invitation.json()["invitation"]["code"])

    def request(self, scopes: frozenset[str] = frozenset({"core"}), **more: Any) -> ConsentRequest:
        """What the consent screen sends for a guardian: the scopes, the disclosure it showed, the current notice and a known form."""
        return ConsentRequest(scopes, SHOWN, self.texts.current_version(), "form-synthetic-1",
                              research_assent="research" in scopes, **more)

    def granted(self, guardian: Guardian, learner_id: str, scopes: frozenset[str] = frozenset({"core"})) -> None:
        """A guardian's consent granted through the real consent service (the flow the API wraps), for a test about something after it."""
        outcome = self.consent.grant(guardian.scope, learner_id, self.request(scopes))
        assert not hasattr(outcome, "code"), outcome

    def granted_by(self, learner: Learner, scopes: frozenset[str] = frozenset({"core"})) -> None:
        """An adult's own consent granted through the real consent flow, on a live session of theirs."""
        session = self.learner_auth.enrol(learner.learner_id)
        assert session is not None
        ref = self.learner_auth.session_ref(session.token)
        assert ref is not None
        outcome = self.consent.grant(learner.scope, learner.learner_id, replace(self.request(scopes), evidence_ref=ref))
        assert not hasattr(outcome, "code"), outcome

    def profile(self, learner_id: str) -> LearnerProfile:
        with self.world.db.begin(scope=LearnerScope(learner_id)) as tx:  # type: ignore[arg-type]
            found = self.world.households.profile_of(tx, learner_id)
        assert found is not None
        return found


class _Collect(logging.Handler):
    def __init__(self, sink: list[logging.LogRecord]) -> None:
        super().__init__(logging.DEBUG)
        self._sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        self._sink.append(record)


def make_rig(world: World | None = None, *, profile: str = "test", texts: PortalTextCatalog | None = None,
             config: PortalConfig | None = None, static_dir: Path | None = None,
             wrap: Callable[[PortalServices], PortalServices] | None = None, tutoring_used_s: int = 300,
             auth_classes: tuple[type[FakeGuardianAuthenticator], type[FakeLearnerAuthenticator]] = (FakeGuardianAuthenticator,
                                                                                                  FakeLearnerAuthenticator),
             logger: logging.Logger | None = None) -> PortalRig:
    world = world or World()
    texts = texts or PortalTextCatalog()
    guardian_auth = auth_classes[0](world.household, world.clock)
    learner_auth = auth_classes[1](world.household, world.clock)
    consent = ConsentService(world.db, world.gates, world.consents, world.reconsent_rows, world.verifier, world.registry, texts,
                             world.clock, ConsentPolicy(), self_verifier=FakeSelfConsentVerifier(learner_auth))
    tutoring = ScriptedTutoring(world, used_s=tutoring_used_s)
    progress = ScriptedProgress()
    gates = GateAccess(world.db, world.gate_rows, world.gates, world.registry, world.clock)
    services = PortalServices(world.household, consent, world.safety_ack, gates, gates, tutoring, progress, ScriptedLabels())
    config = config or PortalConfig(profile=profile, allowed_origins=frozenset({ORIGIN}), enrolment=OPEN)
    records: list[logging.LogRecord] = []
    if logger is None:  # the rig's own logger, which keeps what the portal logged; a caller may give the portal's real one
        logger = logging.getLogger(f"socratic_ai_tutor.family.portal.test.{id(world)}")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        logger.addHandler(_Collect(records))
    authenticators = Authenticators(guardian_auth, learner_auth)
    app = create_portal_app(wrap(services) if wrap else services, authenticators, texts, config, clock=world.clock, static_dir=static_dir,
                            logger=logger)
    return PortalRig(world, app, guardian_auth, learner_auth, authenticators, tutoring, progress, texts, config, consent, records)


def synthetic_contact() -> GuardianContact:
    return GuardianContact("guardian@synthetic.example")


def consent_body(who: Browser, prefix: str, scopes: tuple[str, ...] = ("core",), *, evidence: str = "form-synthetic-1",
                 **override: Any) -> dict[str, Any]:
    """What the consent screen sends: it reads the offer, shows the processors that the chosen scopes need and sends back the hashes of
    what it showed, with the version of the notice it displayed. `prefix` is `/api/learners/<id>` or `/api/self`."""
    offer = who.get(f"{prefix}/consent").json()["offer"]
    shown = [p["entry_hash"] for p in offer["processors"] if set(p["scopes"]) & set(scopes)]
    body: dict[str, Any] = {"scopes": list(scopes), "accepted_disclosure": shown, "ai_notice_version": offer["ai_notice_version"],
                            "evidence_ref": evidence, "research_assent": "research" in scopes}
    body.update(override)
    return body


# --- two households and two adults, for the tests of isolation -------------------------------------------------------------------


@dataclass
class Population:
    """Guardian A and guardian B, each with two minors (siblings) whose nicknames are canaries (`Qx...`), so that a leak is found by
    looking for the word, and two adults, C and D, with canary nicknames and contacts too. B's minors have everything their guardian
    could act on: consent, a lesson that runs, a safety notice, a deletion challenge and a report; A's have only what a new household has.
    D has consented."""

    rig: PortalRig
    a: Guardian
    b: Guardian
    c: Learner
    d: Learner
    b_challenge: str

    @property
    def a_learners(self) -> list[str]:
        return sorted(self.a.scope.learner_ids)

    @property
    def b_learners(self) -> list[str]:
        return sorted(self.b.scope.learner_ids)


A_NICKNAMES = ("Qxa-one", "Qxa-two")
B_NICKNAMES = ("Qxb-one", "Qxb-two")
C_NICKNAME, D_NICKNAME = "Qxc-adult", "Qxd-adult"
CONTACT_DOMAIN = "@synthetic.example"


def population(rig: PortalRig | None = None) -> Population:
    rig = rig or make_rig()
    world = rig.world

    def household(persona: str, nicknames: tuple[str, ...]) -> Guardian:
        created = world.household.create_household(GuardianContact(f"{persona}{CONTACT_DOMAIN}"), "sms")
        guardian_id = created.guardians[0].guardian_id
        for nickname in nicknames:
            added = world.household.add_learner(world.household.guardian_scope(guardian_id), Nickname(nickname), Jurisdiction("US"),
                                              TimeZone("UTC"))
            assert not hasattr(added, "code"), added
        rig.guardian_auth.register(persona, guardian_id)
        return Guardian(rig.app, persona, world.household.guardian_scope(guardian_id)).sign_in()

    def adult(persona: str, nickname: str) -> Learner:
        opened = world.household.open_adult_account(Nickname(nickname), Jurisdiction("US"), TimeZone("UTC"),
                                                    Contact("email", GuardianContact(f"{persona}{CONTACT_DOMAIN}")))
        assert not hasattr(opened, "code"), opened
        scope = world.household.learner_scope(opened.learner_id)
        rig.learner_auth.register(persona, scope.learner_id)
        return Learner(rig.app, persona, scope).sign_in()

    a = household("alpha", A_NICKNAMES)
    b = household("beta", B_NICKNAMES)
    c = adult("gamma", C_NICKNAME)
    d = adult("delta", D_NICKNAME)
    first, second = b.learner_ids
    rig.granted(b, first)
    rig.granted_by(d)
    rig.progress.set(first, **week_of_progress())
    rig.progress.set(d.learner_id, **week_of_progress())
    assert isinstance(rig.tutoring.start(first), str)  # B's first minor has a lesson running (the learner started it, not the portal)
    world.command(second, SetSafetyBlock("event-b"))  # a notice waits for B
    challenge = b.post(f"/api/learners/{first}/deletion").json()["deletion"]["challenge"]
    return Population(rig, a, b, c, d, challenge)
