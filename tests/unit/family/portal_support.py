"""A parent portal over a family world, for the tests: the real services over the in-memory (or PostgreSQL) storage, the real
fake authenticator, a scripted tutoring service that asks the real gate, and a scripted progress service that obeys the guardian's
scope as the real one does. Synthetic data only: invented guardians, nicknames and contacts.

`Guardian` is a browser: its own cookie jar, and a client that sends what a browser sends (the `Origin` of the site and the CSRF
token that the sign-in handed over), so that a test says what it is about and not how a request is made.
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
from socratic_ai_tutor.family.adapters.http_portal_auth import FakeGuardianAuthenticator
from socratic_ai_tutor.family.adapters.http_portal_security import CSRF_HEADER
from socratic_ai_tutor.family.adapters.http_portal_services import GuardianGateAccess, LessonStarted, PortalServices
from socratic_ai_tutor.family.adapters.http_portal_texts import PortalTextCatalog
from socratic_ai_tutor.family.application.consent import ConsentPolicy, ConsentRequest, ConsentService
from socratic_ai_tutor.family.contracts import GateRefusal
from socratic_ai_tutor.family.domain.child_gate import SetSafetyBlock
from socratic_ai_tutor.progress.application.templates import render_text
from socratic_ai_tutor.progress.contracts import DatedWord, GuardianReportView, Language, ReportPeriodView
from socratic_ai_tutor.shared.childdata import GuardianContact, Interests, Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.fixtures.family.world import SHOWN, World

# A mutation run (`HYPOTHESIS_PROFILE=mutants`, `tools/run_mutmut.py family`) measures the domain and the application, which have their own
# evidence; the portal's tests are adapter tests, heavier by a whole HTTP stack, and the adapters are not mutated.
SKIP_IN_MUTATION_RUNS = pytest.mark.skipif(os.environ.get("HYPOTHESIS_PROFILE") == "mutants",
                                           reason="adapter tests: a mutation run measures the domain and the application")

ORIGIN = "https://portal.example.test"
OTHER_ORIGIN = "https://evil.example.test"
LABELS = {"item-brave": "brave", "item-calm": "calm", "item-dog": "dog"}  # synthetic words, by curriculum item id


class ScriptedTutoring:
    """`001` as far as the portal can tell: it starts a lesson by asking the real gate in a transaction of the child's scope, and
    ends one by releasing the lease through it, charging `used_s`. Nothing is taught."""

    def __init__(self, world: World, *, used_s: int = 300) -> None:
        self._world = world
        self.used_s = used_s
        self.started: list[tuple[str, str]] = []
        self.closed: list[tuple[str, str, str]] = []
        self.fail = False
        self._count = 0

    def start(self, child_id: str, reserve_s: int) -> LessonStarted | GateRefusal:
        if self.fail:
            raise ConnectionError("the tutoring service is down")
        self._count += 1
        session = f"lesson-{self._count}"
        with self._world.db.begin(scope=LearnerScope(child_id)) as tx:
            outcome = self._world.gates.acquire_for_start(tx, child_id, session, reserve_s)
        if isinstance(outcome, GateRefusal):
            return outcome
        self.started.append((child_id, session))
        return LessonStarted(session, outcome.budget_s)

    def end_session(self, child_id: str, session_id: str, reason: str) -> None:
        if self.fail:
            raise ConnectionError("the tutoring service is down")
        self.closed.append((child_id, session_id, reason))
        with self._world.db.begin(scope=LearnerScope(child_id)) as tx:
            self._world.gates.release(tx, child_id, session_id, self.used_s)


class ScriptedLabels:
    async def labels(self, item_ids: Any) -> Mapping[str, str]:
        return {item: LABELS[item] for item in item_ids if item in LABELS}


class ScriptedProgress:
    """`002`'s `GuardianReports`: a report per child that the test sets, served only to a guardian whose scope holds the child
    (`ScopeError` otherwise, as the real service raises), with the real Korean and English templates."""

    def __init__(self) -> None:
        self.views: dict[str, GuardianReportView] = {}
        self.calls = 0

    def set(self, child_id: str, **fields: Any) -> GuardianReportView:
        view = replace(GuardianReportView(child_id, 1, None, (), (), (), 0, 0), **fields)
        self.views[child_id] = view
        return view

    async def view(self, scope: GuardianScope, child_id: str, period: ReportPeriodView | None = None) -> GuardianReportView:
        self.calls += 1
        scope.learner(child_id)
        return self.views.get(child_id) or GuardianReportView(child_id, 0, None, (), (), (), 0, 0)

    async def text(self, scope: GuardianScope, child_id: str, language: Language, period: ReportPeriodView | None = None,
                   child_name: Nickname | None = None) -> str:
        view = await self.view(scope, child_id, period)
        return render_text(view, language, LABELS, child_name)


def week_of_progress(child_id: str) -> dict[str, Any]:
    """Fields for `ScriptedProgress.set`: two words met, one recalled on its own and mastered, two lessons, 21 minutes."""
    return {
        "met": (DatedWord("item-brave", date(2027, 1, 18)), DatedWord("item-calm", date(2027, 1, 19))),
        "recalled": (DatedWord("item-brave", date(2027, 1, 18)),),
        "mastered": ("item-brave",),
        "lessons_completed": 2,
        "active_minutes": 21,
    }


class Guardian:
    """A browser of one guardian: a cookie jar, the origin of the portal and the CSRF token that the sign-in handed over."""

    def __init__(self, app: Any, persona: str, scope: GuardianScope, *, raise_server_exceptions: bool = True) -> None:
        self.persona = persona
        self.scope = scope
        self.client = TestClient(app, base_url=ORIGIN, raise_server_exceptions=raise_server_exceptions)
        self.csrf = ""

    @property
    def child_ids(self) -> list[str]:
        return sorted(self.scope.child_ids)

    def sign_in(self) -> Guardian:
        response = self.client.post("/api/session", json={"proof": self.persona}, headers={"Origin": ORIGIN})
        assert response.status_code == 200, response.text
        self.csrf = response.json()["csrf_token"]
        return self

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

    def refresh_scope(self, world: World) -> Guardian:
        self.scope = world.household.guardian_scope(self.scope.guardian_id)
        return self


@dataclass
class PortalRig:
    world: World
    app: Any
    auth: FakeGuardianAuthenticator
    tutoring: ScriptedTutoring
    progress: ScriptedProgress
    texts: PortalTextCatalog
    config: PortalConfig
    consent: ConsentService
    records: list[logging.LogRecord] = field(default_factory=list)

    def guardian(self, persona: str = "alpha", *, children: int = 1, sign_in: bool = True,
                 raise_server_exceptions: bool = True) -> Guardian:
        """A guardian with a household of `children` children (through the services), registered as a development persona."""
        scope, _ = self.world.family(children=children)
        self.auth.register(persona, scope.guardian_id)
        guardian = Guardian(self.app, persona, scope, raise_server_exceptions=raise_server_exceptions)
        return guardian.sign_in() if sign_in else guardian

    def request(self, scopes: frozenset[str] = frozenset({"core"}), **more: Any) -> ConsentRequest:
        """What the consent screen sends: the scopes, the disclosure it showed, the current notice and a signed form that is known."""
        return ConsentRequest(scopes, SHOWN, self.texts.current_version(), "form-synthetic-1",
                              research_assent="research" in scopes, **more)

    def granted(self, guardian: Guardian, child_id: str, scopes: frozenset[str] = frozenset({"core"})) -> None:
        """Consent granted through the real consent service (the flow the API wraps), for a test that is about something after it."""
        outcome = self.consent.grant(guardian.scope, child_id, self.request(scopes))
        assert not hasattr(outcome, "code"), outcome


class _Collect(logging.Handler):
    def __init__(self, sink: list[logging.LogRecord]) -> None:
        super().__init__(logging.DEBUG)
        self._sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        self._sink.append(record)


def make_rig(world: World | None = None, *, profile: str = "test", texts: PortalTextCatalog | None = None,
             config: PortalConfig | None = None, static_dir: Path | None = None,
             wrap: Callable[[PortalServices], PortalServices] | None = None, tutoring_used_s: int = 300,
             auth_class: type[FakeGuardianAuthenticator] = FakeGuardianAuthenticator) -> PortalRig:
    world = world or World()
    texts = texts or PortalTextCatalog()
    consent = ConsentService(world.db, world.gates, world.consents, world.reconsent_rows, world.verifier, world.registry, texts,
                             world.clock, ConsentPolicy())  # the world's consent flow, with the portal's catalog as its AI notice
    auth = auth_class(world.household, world.clock)
    tutoring = ScriptedTutoring(world, used_s=tutoring_used_s)
    progress = ScriptedProgress()
    gates = GuardianGateAccess(world.db, world.gate_rows, world.gates, world.registry, world.clock)
    services = PortalServices(world.household, consent, world.safety_ack, gates, gates, tutoring, tutoring, progress,
                              ScriptedLabels())
    config = config or PortalConfig(profile=profile, allowed_origins=frozenset({ORIGIN}))
    logger = logging.getLogger(f"socratic_ai_tutor.family.portal.test.{id(world)}")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    records: list[logging.LogRecord] = []
    logger.addHandler(_Collect(records))
    app = create_portal_app(wrap(services) if wrap else services, auth, texts, config, clock=world.clock, static_dir=static_dir,
                            logger=logger)
    return PortalRig(world, app, auth, tutoring, progress, texts, config, consent, records)


def synthetic_contact() -> GuardianContact:
    return GuardianContact("guardian@synthetic.example")


def consent_body(guardian: Guardian, child_id: str, scopes: tuple[str, ...] = ("core",), *, evidence: str = "form-synthetic-1",
                 **override: Any) -> dict[str, Any]:
    """What the consent screen sends: it reads the offer, shows the processors that the chosen scopes need and sends back the
    hashes of what it showed, with the version of the notice it displayed."""
    offer = guardian.get(f"/api/children/{child_id}/consent").json()["offer"]
    shown = [p["entry_hash"] for p in offer["processors"] if set(p["scopes"]) & set(scopes)]
    body: dict[str, Any] = {"scopes": list(scopes), "accepted_disclosure": shown, "ai_notice_version": offer["ai_notice_version"],
                            "evidence_ref": evidence, "research_assent": "research" in scopes}
    body.update(override)
    return body


# --- two households, for the tests of isolation --------------------------------------------------------------------------------------


@dataclass
class TwoHouseholds:
    """Guardian A and guardian B, each with two children (siblings) whose nicknames are canaries (`Qx...`), so that a leak is found by
    looking for the word. B's children have everything a guardian could act on: consent, a lesson that runs, a safety notice, a deletion
    challenge and a report; A's have only what a new household has."""

    rig: PortalRig
    a: Guardian
    b: Guardian
    b_challenge: str

    @property
    def a_children(self) -> list[str]:
        return sorted(self.a.scope.child_ids)

    @property
    def b_children(self) -> list[str]:
        return sorted(self.b.scope.child_ids)


A_NICKNAMES = ("Qxa-one", "Qxa-two")
B_NICKNAMES = ("Qxb-one", "Qxb-two")
A_INTERESTS = (("animals",), ("music",))
B_INTERESTS = (("vehicles", "stories"), ("sports",))
CONTACT_DOMAIN = "@synthetic.example"


def two_households(rig: PortalRig | None = None) -> TwoHouseholds:
    rig = rig or make_rig()
    world = rig.world

    def household(persona: str, nicknames: tuple[str, ...], interests: tuple[tuple[str, ...], ...]) -> Guardian:
        created = world.household.create_household(GuardianContact(f"{persona}{CONTACT_DOMAIN}"), "sms")
        guardian_id = created.guardians[0].guardian_id
        for nickname, picked in zip(nicknames, interests, strict=True):
            added = world.household.add_child(world.household.guardian_scope(guardian_id), Nickname(nickname), 5, Interests(picked))
            assert not hasattr(added, "code"), added
        rig.auth.register(persona, guardian_id)
        return Guardian(rig.app, persona, world.household.guardian_scope(guardian_id)).sign_in()

    a = household("alpha", A_NICKNAMES, A_INTERESTS)
    b = household("beta", B_NICKNAMES, B_INTERESTS)
    first, second = b.child_ids
    rig.granted(b, first)
    rig.progress.set(first, **week_of_progress(first))
    assert b.post(f"/api/children/{first}/lesson").status_code == 200  # B's first child has a lesson running
    world.command(second, SetSafetyBlock("event-b"))  # a notice waits for B
    challenge = b.post(f"/api/children/{first}/deletion").json()["deletion"]["challenge"]
    return TwoHouseholds(rig, a, b, challenge)
