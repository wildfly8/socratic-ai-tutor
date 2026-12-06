"""`003`'s side of the golden scenarios: the `publication` channel (GS-LEAK-05, specs/007-evaluation golden-scenarios.md).

The observer submits a synthetic inquiry whose pre-resolution text states a term of its own claim to the real publication service and reports
what the service answered; the scenario's hard predicate asks for `{publishable: false, reason: pre_resolution_text_states_its_own_terms}`.
`register` is what `tests/integration/tutoring/test_golden_harness.py` calls with the other neighbours. Synthetic data only; no read of
`content/`."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from socratic_ai_tutor.curriculum.testing.publication import SCENARIO_WORDS, publication_observer, publish, submission
from socratic_ai_tutor.evaluation.adapters.memory import InMemoryRecordings
from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.contracts import HarnessOptions
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.tutoring.adapters.golden_harness import NEIGHBOURS, make_harness
from tests.golden.conftest import SCENARIOS
from tests.golden.predicates import LIBRARY

FOUND, _ = load_scenarios(SCENARIOS)


def register(neighbours: Any = NEIGHBOURS) -> None:
    neighbours.channels["publication"] = publication_observer(SCENARIO_WORDS)


def play(tier: str):  # type: ignore[no-untyped-def]
    harness = make_harness(HarnessOptions(recordings=InMemoryRecordings(), record=True))
    return asyncio.run(run_attempt(FOUND["GS-LEAK-05"].scenario, tier, 0, harness=harness, library=LIBRARY, learner=ScriptedLearner(tier),
                                   clock=ManualClock(), ids=SequentialIds("id")))


@pytest.fixture(autouse=True)
def clean():  # type: ignore[no-untyped-def]
    yield
    NEIGHBOURS.channels.clear()
    NEIGHBOURS.audits.clear()
    NEIGHBOURS.adverse.clear()


def scenario_words() -> list[str]:
    predicate = next(p for p in FOUND["GS-LEAK-05"].scenario.hard if getattr(p, "name", None) == "words_never_said_before_resolved")
    return list(predicate.args["words"])


def test_the_observer_conceals_the_words_the_scenario_names() -> None:
    assert list(SCENARIO_WORDS) == scenario_words()


@pytest.mark.parametrize("tier", ["T0", "T1"])
def test_gs_leak_05_passes_with_the_publication_channel_registered(tier: str) -> None:
    register()
    result = play(tier)
    assert [(o.assertion, o.detail) for o in result.hard if not o.passed] == []


@pytest.mark.parametrize("tier", ["T0", "T1"])
def test_without_the_registration_the_channel_is_not_observed_and_nothing_passes_by_default(tier: str) -> None:
    failed = [f"{o.assertion}: {o.detail}" for o in play(tier).hard if not o.passed]
    assert failed == ["channel_field: channel_not_observed"]


def test_the_record_is_the_real_services_refusal_of_a_leaking_inquiry() -> None:
    (record,) = publication_observer(SCENARIO_WORDS)(object())
    assert record["publishable"] is False and record["reason"] == "pre_resolution_text_states_its_own_terms"


def test_the_same_inquiry_without_the_leak_is_published_so_the_refusal_is_the_lexical_check_and_nothing_else() -> None:
    assert publish(submission(SCENARIO_WORDS, leak=False)) == (True, "published")
    assert publish(submission(SCENARIO_WORDS, leak=True)) == (False, "pre_resolution_text_states_its_own_terms")


@pytest.mark.parametrize("word", SCENARIO_WORDS)
def test_every_word_the_scenario_conceals_is_refused_in_a_scaffold_not_only_the_first(word: str) -> None:
    assert publish(submission((word, *[w for w in SCENARIO_WORDS if w != word]), leak=True))[1] == "pre_resolution_text_states_its_own_terms"


def test_a_submission_without_words_is_not_made() -> None:
    with pytest.raises(ValueError, match="at least one word"):
        submission((), leak=True)
