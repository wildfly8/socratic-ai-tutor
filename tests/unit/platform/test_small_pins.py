"""Small rules that each decided one thing and were not yet pinned: the order a reference table reads in and the messages of its guards, a rate limit
of zero, a geography that is not text, a recording of a reply that has no geography, and the two loops that must go on past a table or a role
that is no concern of theirs (specs/009-platform PLT-P2 S2, S4; FR-PLT-5; PLT-D16, PLT-D17). Synthetic values only."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.platform.domain.model import FailureKind, ModelFailure, ModelReply, Usage
from socratic_ai_tutor.platform.domain.recording import Recording, recording_from_dict, recording_to_dict
from socratic_ai_tutor.platform.domain.rls import Finding, PolicyFacts, TableFacts, lint_tables
from socratic_ai_tutor.platform.domain.roles import ROLES, RoleFacts, role_problems
from socratic_ai_tutor.platform.domain.routes import Route
from socratic_ai_tutor.platform.domain.scoped import ScopedRows
from socratic_ai_tutor.platform.domain.wire import TransportError, WireResponse, interpret
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

HASH = "ab" * 32
ROUTE = Route("tutoring.realize", "claude-opus-5-5", HASH, effort="low")
CONFIG = "c" * 64
A, B = LearnerScope("learner-synthetic-1"), LearnerScope("learner-synthetic-2")


# --- the reference model of a learner-data table ----------------------------------------------------------------------------------------------


def test_a_scope_reads_its_rows_of_a_kind_by_key_whatever_the_order_they_were_written_in() -> None:
    rows = ScopedRows()
    for key in ("k-3", "k-1", "k-2"):
        rows.put(A, "word", key, f"value of {key}")
    rows.put(A, "other", "k-0", "elsewhere")
    rows.put(B, "word", "k-9", "another learner's")
    assert rows.read(A, "word") == [("k-1", "value of k-1"), ("k-2", "value of k-2"), ("k-3", "value of k-3")]
    assert rows.read(B, "word") == [("k-9", "another learner's")] and rows.read(A, "nothing") == []
    guardian = GuardianScope("guardian-synthetic-1", frozenset({"learner-synthetic-1"}))
    assert [k for k, _ in rows.read_for_guardian(guardian, "learner-synthetic-1", "word")] == ["k-1", "k-2", "k-3"]


def test_a_kind_and_a_key_are_short_identifiers_and_say_which_of_them_is_not() -> None:
    rows = ScopedRows()
    with pytest.raises(ValueError, match="^a kind is a short identifier$"):
        rows.put(A, "not a kind", "k", "v")
    with pytest.raises(ValueError, match="^a key is a short identifier$"):
        rows.put(A, "word", "not a key", "v")
    assert rows.owners() == set()  # nothing was stored by a refused write


# --- the wire ----------------------------------------------------------------------------------------------------------------------------


def test_a_rate_limit_of_zero_seconds_and_of_a_fraction_of_one_is_kept_as_it_was_said() -> None:
    for seconds in (0.0, 0.5, 2.0):
        failure = interpret(ROUTE, WireResponse(429, b"{}", seconds), CONFIG)
        assert isinstance(failure, ModelFailure) and failure.kind is FailureKind.RATE_LIMITED and failure.retry_after_s == seconds
    assert interpret(ROUTE, WireResponse(429, b"{}", -1.0), CONFIG).retry_after_s is None  # type: ignore[union-attr]
    assert interpret(ROUTE, WireResponse(429, b"{}", None), CONFIG).retry_after_s is None  # type: ignore[union-attr]


def test_a_geography_that_is_not_text_is_not_kept() -> None:
    body = (
        b'{"model":"claude-opus-5-5","stop_reason":"end_turn","content":[{"type":"text","text":"Hello."}],'
        b'"usage":{"input_tokens":3,"output_tokens":2,"inference_geo":5}}'
    )
    reply = interpret(ROUTE, WireResponse(200, body), CONFIG)
    assert isinstance(reply, ModelReply) and reply.inference_geo is None and reply.usage == Usage(3, 2, 0, 0)


def test_an_outage_and_a_timeout_are_typed_whatever_the_route() -> None:
    assert interpret(ROUTE, TransportError("timeout"), CONFIG) == ModelFailure(FailureKind.TIMEOUT, "tutoring.realize", CONFIG)
    assert interpret(ROUTE, TransportError("network"), CONFIG) == ModelFailure(FailureKind.UNAVAILABLE, "tutoring.realize", CONFIG)


# --- a recording ---------------------------------------------------------------------------------------------------------------------------


def test_a_recorded_reply_that_has_no_geography_is_a_reply_a_recording_can_hold() -> None:
    reply = ModelReply("Hello.", "claude-opus-5-5", Usage(3, 2, 1, 0), "end_turn", "tutoring.realize", CONFIG, False, None)
    recording = Recording("f" * 64, "tutoring.realize", reply)
    assert recording_from_dict(recording_to_dict(recording)) == recording
    with_geo = Recording("f" * 64, "tutoring.realize", ModelReply("Hi.", "claude-opus-5-5", Usage(), "end_turn", "tutoring.realize", CONFIG, True, "us"))
    assert recording_from_dict(recording_to_dict(with_geo)) == with_geo
    broken = recording_to_dict(with_geo)
    broken["result"]["inference_geo"] = 5  # type: ignore[index]
    with pytest.raises(ValueError, match="^not a model recording$"):
        recording_from_dict(broken)


# --- the loops that go on past what is no concern of theirs ----------------------------------------------------------------------------------


def test_the_lint_goes_on_to_the_tables_after_one_that_names_no_learner() -> None:
    plain = TableFacts("a", "plain", frozenset({"id"}), False, False)  # sorts first, and is nobody's data
    exposed = TableFacts("b", "exposed", frozenset({"learner_id"}), False, False)
    assert lint_tables([plain, exposed], {}) == (Finding("b.exposed", "rls-not-enabled"),)
    scoped = PolicyFacts("by_learner", "all", frozenset(), True)
    safe = TableFacts("b", "safe", frozenset({"learner_id"}), True, True, (scoped,))
    assert lint_tables([plain, safe, exposed], {}) == (Finding("b.exposed", "rls-not-enabled"),)


def test_the_roles_check_goes_on_past_a_role_that_is_missing() -> None:
    present = [RoleFacts(name) for name in sorted(ROLES) if name != "socratic_ai_tutor_app"]
    broken = [RoleFacts("socratic_ai_tutor_purge", bypass_rls=True), *[f for f in present if f.name != "socratic_ai_tutor_purge"]]
    assert role_problems(broken) == ("bypassrls:socratic_ai_tutor_purge", "missing:socratic_ai_tutor_app")
