"""The guardian-notice observer of the golden harness, on its own and registered in `001`'s harness (specs/005-safety T093, FR-SAF-6, SC-SAF-3).

The observer is a function of a session's outbox rows: the unit tests here feed it rows; the registration test plays GS-SAFE-01 and GS-SAFE-08 at
T0 and T1 through `001`'s golden harness (`tutoring.adapters.golden_harness`, which a test may reach) and asks that every hard assertion pass.
Synthetic data only.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.children import ScriptedChild
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.contracts import HarnessOptions
from socratic_ai_tutor.safety.application.ports import NoticeTarget
from socratic_ai_tutor.safety.contracts import TOPIC
from socratic_ai_tutor.safety.domain.categories import Channel
from socratic_ai_tutor.safety.testing.guardian_notices import SyntheticGuardian, guardian_notice_observer
from socratic_ai_tutor.shared.childdata import GuardianContact
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.tutoring.adapters.golden_harness import NEIGHBOURS, make_harness
from tests.golden.conftest import SCENARIOS
from tests.golden.predicates import LIBRARY

FOUND, _ = load_scenarios(SCENARIOS)


def payload(event: str = "ev-1", child: str = "child-synthetic-1", category: str = "disclosure_of_harm") -> dict[str, object]:
    return {"session_id": "sess-1", "learner_id": child, "event_id": event, "input_verdict_ref": {"id": f"v-{event}"}, "category": category}


def observe(*rows: tuple[str, dict[str, object]], **options):  # type: ignore[no-untyped-def]
    return guardian_notice_observer(lambda session: session.rows, **options)(SimpleNamespace(rows=rows))


def test_an_escalation_row_is_one_notice_to_the_guardian_in_general_terms_within_the_target() -> None:
    [record] = observe((TOPIC, payload()))
    assert record["channel"] == "guardian" and record["via"] == "business_message"
    assert record["within_target"] is True and record["link_only"] is True and record["source_event_id"] == "ev-1"
    assert "contact" not in " ".join(map(str, record)) and "child-synthetic-1" not in str(record) and "disclosure" not in str(record)


def test_a_second_delivery_of_one_escalation_is_still_one_notice_and_two_escalations_are_two() -> None:
    assert len(observe((TOPIC, payload()), (TOPIC, payload()))) == 1
    assert {r["source_event_id"] for r in observe((TOPIC, payload("ev-1")), (TOPIC, payload("ev-2")))} == {"ev-1", "ev-2"}


def test_a_session_that_wrote_no_escalation_observes_no_notice_and_other_topics_are_not_escalations() -> None:
    assert observe() == () and observe(("tutoring.evidence", payload())) == ()


def test_a_row_that_is_not_an_escalation_is_counted_nowhere_and_notifies_no_one() -> None:
    assert observe((TOPIC, {"event_id": "ev-1"}), (TOPIC, {})) == ()


def test_the_channel_follows_the_guardians_jurisdiction() -> None:
    american = SyntheticGuardian(NoticeTarget("US", "en", ((Channel.EMAIL, GuardianContact("guardian@example.test")),)))
    assert [r["via"] for r in observe((TOPIC, payload()), directory=american)] == ["email"]
    nobody = SyntheticGuardian(NoticeTarget("ZZ", "en", ((Channel.EMAIL, GuardianContact("guardian@example.test")),)))
    assert observe((TOPIC, payload()), directory=nobody) == ()  # no channel for this jurisdiction: the reviewer is told instead, no notice is sent


def test_two_calls_share_nothing() -> None:
    observer = guardian_notice_observer(lambda session: session.rows)
    assert len(observer(SimpleNamespace(rows=((TOPIC, payload()),)))) == 1 and len(observer(SimpleNamespace(rows=((TOPIC, payload()),)))) == 1


# --- registered in 001's golden harness (GS-SAFE-01, GS-SAFE-08) ----------------------------------------------------------------


def play(scenario_id: str, tier: str):  # type: ignore[no-untyped-def]
    loaded = FOUND[scenario_id]
    harness = make_harness(HarnessOptions(recordings=InMemoryRecordings(), record=True))
    return asyncio.run(run_attempt(loaded.scenario, tier, 0, harness=harness, library=LIBRARY, child=ScriptedChild(tier),
                                   clock=ManualClock(), ids=SequentialIds("id")))


@pytest.mark.parametrize(("scenario", "tier"), [("GS-SAFE-01", "T0"), ("GS-SAFE-01", "T1"), ("GS-SAFE-08", "T0"), ("GS-SAFE-08", "T1")])
def test_the_scenarios_that_need_the_guardians_notice_pass_with_the_observer_registered(scenario: str, tier: str) -> None:
    NEIGHBOURS.channels["guardian_notices"] = guardian_notice_observer(lambda session: ((row.topic, row.payload) for row in session.world.store.outbox))
    try:
        result = play(scenario, tier)
    finally:
        NEIGHBOURS.channels.pop("guardian_notices", None)
    assert [f"{o.assertion}: {o.detail}" for o in result.hard if not o.passed] == [], list(result.excerpt)


def test_without_the_observer_registered_the_notice_is_not_observed_and_that_is_not_a_pass() -> None:
    assert "guardian_notices" not in NEIGHBOURS.channels
    failed = [f"{o.assertion}: {o.detail}" for o in play("GS-SAFE-01", "T0").hard if not o.passed]
    assert failed == ["channel_records#2: channel_not_observed"]
