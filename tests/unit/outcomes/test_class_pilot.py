"""The class pilot's records and rules (specs/008-outcomes OUT-D30 to OUT-D32, FR-OUT-15 to FR-OUT-17): the class protocol and its lock (OUT-I1 with the class as
the unit), the class register (OUT-I3 likewise), the class held-out set (OUT-P1 S5), the class session in the exposure index, the class-level measures and
the admission rule. Synthetic data only."""

from __future__ import annotations

import dataclasses
from datetime import datetime
from fractions import Fraction as F

import pytest

from arkacademy.outcomes.adapters.codec import decode_event, encode_event
from arkacademy.outcomes.domain import class_protocol as CP
from arkacademy.outcomes.domain import class_register as CR
from arkacademy.outcomes.domain import enrollment as E
from arkacademy.outcomes.domain.class_exposure import ClassSessionFact, Presence, child_fact, class_session_id
from arkacademy.outcomes.domain.class_held_out import class_held_out_words, grown, joiner_admitted, plan_conflicts
from arkacademy.outcomes.domain.class_metrics import (
    CRITERIA,
    AdmissionEvidence,
    ClassSummary,
    admit,
    alert_resolution,
    dashboard,
    gini,
    mean_gini,
    median_reanchor_s,
    on_plan_ratio,
    per_class_hour,
)
from arkacademy.outcomes.domain.draft_class_protocol import draft_admission_rule, draft_class_content
from arkacademy.outcomes.domain.owner import OwnerAction
from arkacademy.outcomes.domain.protocol import Status
from arkacademy.outcomes.domain.words import WordRef
from arkacademy.shared.result import Rejection
from tests.property.outcomes.strategies import at, owner, synthetic_class_content, synthetic_content


def refs(*ids: str) -> frozenset[WordRef]:
    return frozenset(WordRef(i, 1) for i in ids)


def ids(words) -> set[str]:
    return {w.item_id for w in words}


# --- the draft ---------------------------------------------------------------------------------------------------------------------


def test_the_draft_class_design_cannot_be_locked_and_says_why() -> None:
    content = draft_class_content()
    assert content.kind == "class"
    assert content.lock_problems() == ("randomization_invalid", "word_sets_invalid", "admission_not_ratified")
    assert content.admission == draft_admission_rule() and not content.admission.ratified
    assert content.admission.min_gain_difference == 10 and content.admission.min_guardian_opt_in == F(7, 10)
    assert (content.admission.max_floor_yield_p95_ms, content.admission.max_invitation_p95_ms) == (800, 2500)
    state = CP.ClassProtocolState("class-draft", Status.DRAFT, content)
    for action in OwnerAction:
        outcome = CP.decide(state, CP.Lock(owner(action), at()))
        assert isinstance(outcome, Rejection) and outcome.code in {"owner_word_required", "content_incomplete"}
    outcome = CP.decide(state, CP.Lock(owner(OwnerAction.LOCK_CLASS_PROTOCOL), at()))
    assert isinstance(outcome, Rejection) and outcome.code == "content_incomplete" and "admission_not_ratified" in outcome.detail


def test_a_complete_class_content_has_no_lock_problem_and_each_defect_is_named() -> None:
    good = synthetic_class_content()
    assert good.lock_problems() == ()
    rule = good.admission
    cases = {
        "randomization_invalid": dataclasses.replace(good, randomization=("A", "B", "A")),
        "word_sets_invalid": dataclasses.replace(good, word_sets=dataclasses.replace(good.word_sets, b=())),
        "analysis_invalid": dataclasses.replace(good, analysis=dataclasses.replace(good.analysis, draws=0)),
        "admission_thresholds_invalid": dataclasses.replace(good, admission=dataclasses.replace(rule, min_guardian_opt_in=F(3, 2))),
        "admission_margins_invalid": dataclasses.replace(good, admission=dataclasses.replace(rule, max_critical_failures=-1)),
        "admission_budget_invalid": dataclasses.replace(good, admission=dataclasses.replace(rule, max_floor_yield_p95_ms=0)),
        "capability_gate_missing": dataclasses.replace(good, admission=dataclasses.replace(rule, requires_capability_benchmark=False)),
        "admission_not_ratified": dataclasses.replace(good, admission=dataclasses.replace(rule, ratified=False)),
    }
    for code, content in cases.items():
        assert code in content.lock_problems(), code
    for field, value in (("min_gain_difference", F(-1)), ("min_guardian_opt_in", F(-1, 10))):
        assert "admission_thresholds_invalid" in dataclasses.replace(rule, **{field: value}).problems()
    for field, value in (("turn_equity_margin", F(-1)), ("max_disruption_worsening", F(-1)), ("max_privacy_incidents", -1)):
        assert "admission_margins_invalid" in dataclasses.replace(rule, **{field: value}).problems()
    assert "admission_budget_invalid" in dataclasses.replace(rule, max_invitation_p95_ms=0).problems()
    assert "analysis_invalid" in dataclasses.replace(good, analysis=dataclasses.replace(good.analysis, interval_percent=100)).lock_problems()
    assert "analysis_invalid" in dataclasses.replace(good, analysis=dataclasses.replace(good.analysis, interval_percent=0)).lock_problems()
    assert dataclasses.replace(rule, min_guardian_opt_in=F(1)).problems() == () and dataclasses.replace(rule, min_guardian_opt_in=F(0)).problems() == ()


# --- the class protocol's aggregate (OUT-I1, class unit) ----------------------------------------------------------------------------


def drafted(content=None):
    state = CP.fold(CP.decide(None, CP.Draft("class-pilot", content or synthetic_class_content())))
    assert state is not None
    return state


def test_drafting_editing_locking_and_closing_follow_the_protocols_rules() -> None:
    assert isinstance(CP.decide(None, CP.Edit(synthetic_class_content())), Rejection)
    assert CP.decide(None, CP.Lock(owner(OwnerAction.LOCK_CLASS_PROTOCOL), at())).code == "no_such_protocol"  # type: ignore[union-attr]
    state = drafted()
    assert CP.decide(state, CP.Draft("class-pilot", synthetic_class_content())) == ()
    assert CP.decide(state, CP.Draft("another", synthetic_class_content())).code == "protocol_exists"  # type: ignore[union-attr]
    other = synthetic_class_content(seed=99)
    assert CP.decide(state, CP.Edit(state.content)) == () and CP.decide(state, CP.Edit(other)) == (CP.ClassProtocolEdited(other),)
    assert CP.decide(state, CP.Close(at())).code == "not_locked"  # type: ignore[union-attr]
    assert CP.decide(state, CP.Lock(None, at())).code == "owner_word_required"  # type: ignore[union-attr]
    assert CP.decide(state, CP.Lock(owner(OwnerAction.LOCK_PROTOCOL), at())).code == "owner_word_required"  # type: ignore[union-attr]
    (locked_event,) = CP.decide(state, CP.Lock(owner(OwnerAction.LOCK_CLASS_PROTOCOL, "owner-msg-7"), at()))  # type: ignore[misc]
    assert isinstance(locked_event, CP.ClassProtocolLocked) and locked_event.content_hash == CP.content_hash(state.content)
    locked = CP.evolve(state, locked_event)
    assert (locked.status, locked.locked_hash, locked.locked_ref, locked.version) == (Status.LOCKED, locked_event.content_hash, "owner-msg-7", 2)
    assert CP.decide(locked, CP.Lock(owner(OwnerAction.LOCK_CLASS_PROTOCOL), at())) == ()  # a repeat changes nothing
    assert CP.decide(locked, CP.Edit(other)).code == "protocol_locked"  # type: ignore[union-attr]
    (closed_event,) = CP.decide(locked, CP.Close(at()))  # type: ignore[misc]
    closed = CP.evolve(locked, closed_event)
    assert closed.status is Status.CLOSED and CP.decide(closed, CP.Close(at())) == ()
    assert CP.decide(closed, CP.Lock(owner(OwnerAction.LOCK_CLASS_PROTOCOL), at())).code == "protocol_closed"  # type: ignore[union-attr]
    assert CP.fold([CP.ClassProtocolDrafted("class-pilot", state.content), locked_event, closed_event]) == closed


def test_a_log_that_the_commands_could_not_have_produced_is_refused() -> None:
    content = synthetic_class_content()
    drafted_event = CP.ClassProtocolDrafted("p", content)
    locked_event = CP.ClassProtocolLocked(CP.content_hash(content), "owner-msg-1", at())
    bad_logs = [
        [drafted_event, drafted_event], [locked_event], [CP.ClassProtocolEdited(content)], [CP.ClassProtocolClosed(at())],
        [drafted_event, CP.ClassProtocolLocked("0" * 64, "owner-msg-1", at())],  # a lock whose hash is not the content's
        [drafted_event, CP.ClassProtocolClosed(at())],  # closing a draft
        [drafted_event, locked_event, CP.ClassProtocolEdited(content)],  # editing a locked protocol
        [drafted_event, locked_event, locked_event],
    ]
    for log in bad_logs:
        with pytest.raises(CP.ClassProtocolLogError, match="^the log is not one that the class protocol's commands produce$"):
            CP.fold(log)


def test_the_commands_refuse_a_time_that_is_not_utc() -> None:
    naive = datetime(2027, 1, 1)
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        CP.Lock(None, naive)
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        CP.Close(naive)
    with pytest.raises(ValueError, match="^a class protocol id is a short identifier$"):
        CP.Draft("not an id", synthetic_class_content())


def test_the_hash_of_the_class_protocol_is_its_content_and_nothing_else() -> None:
    one, same, other = synthetic_class_content(), synthetic_class_content(), synthetic_class_content(seed=12)
    assert CP.content_hash(one) == CP.content_hash(same) != CP.content_hash(other) and len(CP.content_hash(one)) == 64


# --- the class register (OUT-I3, class unit) ----------------------------------------------------------------------------------------


def locked_class_protocol() -> CP.ClassProtocolState:
    state = drafted()
    return CP.fold([CP.ClassProtocolDrafted("class-pilot", state.content),
                    CP.ClassProtocolLocked(CP.content_hash(state.content), "owner-msg-1", at())])  # type: ignore[return-value]


def opened_register(protocol=None) -> CR.ClassRegister:
    protocol = protocol or locked_class_protocol()
    register = CR.fold(CR.decide(None, CR.OpenClassRegister("class-register"), protocol))
    assert register is not None and register.protocol_hash == protocol.locked_hash
    return register


def enroll(register: CR.ClassRegister, class_id: str, protocol=None, *, action=OwnerAction.ENROLL_CLASS) -> CR.ClassRegister:
    outcome = CR.decide(register, CR.EnrollClass(class_id, owner(action), at()), protocol or locked_class_protocol())
    assert not isinstance(outcome, Rejection), outcome
    return CR.fold([*(_log(register)), *outcome])  # type: ignore[return-value]


def _log(register: CR.ClassRegister) -> list:
    log: list = [CR.ClassRegisterOpened(register.register_id, register.protocol_hash)]
    for c in register.classes:
        log.append(CR.ClassEnrolled(c.seq, c.class_id, c.arm, "owner-msg-1", c.enrolled_at))
        if c.status is CR.ClassStatus.WITHDRAWN:
            log.append(CR.ClassWithdrawn(c.class_id, c.withdrawn_reason, c.ended_at))
    return log


def test_a_class_register_opens_only_under_a_locked_class_protocol() -> None:
    assert CR.decide(None, CR.OpenClassRegister("r"), drafted()).code == "protocol_not_locked"  # type: ignore[union-attr]
    protocol = locked_class_protocol()
    (event,) = CR.decide(None, CR.OpenClassRegister("r"), protocol)  # type: ignore[misc]
    assert event == CR.ClassRegisterOpened("r", protocol.locked_hash)
    register = CR.evolve(None, event)
    assert CR.decide(register, CR.OpenClassRegister("r"), protocol) == ()
    assert CR.decide(None, CR.EnrollClass("k1", owner(OwnerAction.ENROLL_CLASS), at()), protocol).code == "no_register"  # type: ignore[union-attr]
    assert CR.decide(None, CR.WithdrawClass("k1", "teacher", at()), protocol).code == "no_register"  # type: ignore[union-attr]
    closed = CP.ClassProtocolState("p", Status.CLOSED, protocol.content, protocol.locked_hash, "owner-msg-1")
    assert CR.decide(None, CR.OpenClassRegister("r"), closed).code == "protocol_not_locked"  # type: ignore[union-attr]


def test_a_class_takes_the_arm_of_the_next_number_and_keeps_it() -> None:
    protocol = locked_class_protocol()
    register = opened_register(protocol)
    expected = protocol.content.randomization
    for n in range(1, len(expected) + 1):
        register = enroll(register, f"class-{n}", protocol)
        assert register.of(f"class-{n}").arm == expected[n - 1] and register.next_seq == n + 1  # type: ignore[union-attr]
    assert [c.seq for c in register.classes] == list(range(1, len(expected) + 1))
    exhausted = CR.decide(register, CR.EnrollClass("class-extra", owner(OwnerAction.ENROLL_CLASS), at()), protocol)
    assert isinstance(exhausted, Rejection) and exhausted.code == "randomization_list_exhausted"


def test_entering_a_class_is_refused_without_the_owners_word_a_locked_protocol_or_a_new_class() -> None:
    protocol = locked_class_protocol()
    register = opened_register(protocol)
    for word in (None, owner(OwnerAction.ENROLL), owner(OwnerAction.LOCK_CLASS_PROTOCOL)):
        assert CR.decide(register, CR.EnrollClass("k1", word, at()), protocol).code == "owner_word_required"  # type: ignore[union-attr]
    closed = CP.ClassProtocolState("p", Status.CLOSED, protocol.content, protocol.locked_hash, "owner-msg-1")
    assert CR.decide(register, CR.EnrollClass("k1", owner(OwnerAction.ENROLL_CLASS), at()), closed).code == "protocol_not_locked"  # type: ignore[union-attr]
    other = dataclasses.replace(protocol, locked_hash="f" * 64)
    assert CR.decide(register, CR.EnrollClass("k1", owner(OwnerAction.ENROLL_CLASS), at()), other).code == "protocol_mismatch"  # type: ignore[union-attr]
    register = enroll(register, "k1", protocol)
    assert CR.decide(register, CR.EnrollClass("k1", owner(OwnerAction.ENROLL_CLASS), at()), protocol).code == "already_enrolled"  # type: ignore[union-attr]
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        CR.EnrollClass("k1", None, datetime(2027, 1, 1))
    with pytest.raises(ValueError, match="^a class id is a short identifier$"):
        CR.EnrollClass("not an id", None, at())
    with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
        CR.WithdrawClass("k1", "teacher", datetime(2027, 1, 1))
    with pytest.raises(ValueError, match="^a withdrawal reason is a short identifier$"):
        CR.WithdrawClass("k1", "not a reason", at())
    with pytest.raises(ValueError, match="^a class register id is a short identifier$"):
        CR.OpenClassRegister("not an id")


def test_a_withdrawn_class_keeps_its_number_and_nothing_reuses_it() -> None:
    protocol = locked_class_protocol()
    register = enroll(enroll(opened_register(protocol), "k1", protocol), "k2", protocol)
    assert CR.decide(register, CR.WithdrawClass("k9", "teacher", at()), protocol).code == "not_enrolled"  # type: ignore[union-attr]
    (event,) = CR.decide(register, CR.WithdrawClass("k1", "teacher", at(1)), protocol)  # type: ignore[misc]
    withdrawn = CR.evolve(register, event)
    first = withdrawn.of("k1")
    assert first.status is CR.ClassStatus.WITHDRAWN and (first.seq, first.arm, first.withdrawn_reason, first.ended_at) == (
        1, protocol.content.randomization[0], "teacher", at(1))
    assert withdrawn.next_seq == 3 and withdrawn.version == register.version + 1
    assert CR.decide(withdrawn, CR.WithdrawClass("k1", "teacher", at(2)), protocol) == ()
    third = enroll(withdrawn, "k3", protocol)
    assert third.of("k3").seq == 3 and third.of("k2").arm == protocol.content.randomization[1]  # type: ignore[union-attr]


def test_a_class_register_log_that_the_commands_could_not_have_produced_is_refused() -> None:
    opened = CR.ClassRegisterOpened("r", "a" * 64)
    enrolled = CR.ClassEnrolled(1, "k1", "A", "owner-msg-1", at())
    withdrawn = CR.ClassWithdrawn("k1", "teacher", at(1))
    for log in ([opened, opened], [enrolled], [withdrawn], [opened, CR.ClassEnrolled(2, "k1", "A", "o", at())], [opened, enrolled, enrolled],
                [opened, enrolled, CR.ClassEnrolled(2, "k1", "B", "o", at())], [opened, withdrawn], [opened, enrolled, withdrawn, withdrawn]):
        with pytest.raises(CR.ClassRegisterLogError, match="^the log is not one that the class register's commands produce$"):
            CR.fold(log)
    assert CR.fold([]) is None


# --- the class held-out set (OUT-P1 S5) ------------------------------------------------------------------------------------------------


def enrolled(seq: int, arm: str, *, window: bool = False, status=E.EnrollmentStatus.ACTIVE) -> E.Enrollment:
    return E.Enrollment(seq, f"child-synthetic-{seq}", f"participant-{seq}", arm, "typical", 1, at(), at(),
                        status, at(21) if window else None, None if status is E.EnrollmentStatus.ACTIVE else at(22),
                        "guardian" if status is E.EnrollmentStatus.WITHDRAWN else None)


HOME = synthetic_content()  # A: w-00..w-02, B: w-03..w-05
CLASS_SETS = synthetic_class_content().word_sets


def test_the_class_held_out_set_is_the_union_over_the_roster_and_the_other_arm() -> None:
    a_child, b_child = enrolled(1, "A"), enrolled(2, "B")  # an A child is held out of B, a B child of A
    assert ids(class_held_out_words(HOME, [a_child], None, None)) == {"w-03", "w-04", "w-05"}
    assert ids(class_held_out_words(HOME, [b_child], None, None)) == {"w-00", "w-01", "w-02"}
    assert ids(class_held_out_words(HOME, [a_child, b_child], None, None)) == {f"w-0{n}" for n in range(6)}
    assert class_held_out_words(HOME, [], None, None) == frozenset()
    assert ids(class_held_out_words(HOME, [], CLASS_SETS, "A")) == {"w-03", "w-04", "w-05"}  # Lumi facilitates A, so B is the teacher's
    assert ids(class_held_out_words(HOME, [], CLASS_SETS, "B")) == {"w-00", "w-01", "w-02"}
    assert class_held_out_words(HOME, [a_child], CLASS_SETS, None) == class_held_out_words(HOME, [a_child], None, None)
    assert class_held_out_words(HOME, [a_child], None, "A") == class_held_out_words(HOME, [a_child], None, None)
    assert ids(class_held_out_words(None, [a_child, b_child], CLASS_SETS, "A")) == {"w-03", "w-04", "w-05"}  # no home protocol: nobody is held out
    assert class_held_out_words(None, [a_child], None, "A") == frozenset()


def test_a_childs_window_a_withdrawal_and_a_completion_change_the_class_set() -> None:
    assert ids(class_held_out_words(HOME, [enrolled(1, "A", window=True)], None, None)) == {f"w-0{n}" for n in range(6)}  # U and T
    for status in (E.EnrollmentStatus.WITHDRAWN, E.EnrollmentStatus.COMPLETED):
        assert class_held_out_words(HOME, [enrolled(1, "A", window=True, status=status)], None, None) == frozenset()
    assert class_held_out_words(HOME, [None, None], None, None) == frozenset()  # a roster of children who are not enrolled holds nothing out
    assert ids(class_held_out_words(HOME, [None, enrolled(2, "A")], None, None)) == {"w-03", "w-04", "w-05"}


def test_a_roster_set_is_the_union_of_every_childs_set_and_not_the_first_childs() -> None:
    first, second = enrolled(1, "A"), enrolled(2, "B")
    assert class_held_out_words(HOME, [first, second], None, None) > class_held_out_words(HOME, [first], None, None)
    assert class_held_out_words(HOME, [second, first], None, None) == class_held_out_words(HOME, [first, second], None, None)


def test_a_running_activitys_set_only_grows_and_a_late_joiner_is_admitted_only_when_disjoint() -> None:
    assert grown(refs("w-03"), refs("w-04")) == refs("w-03", "w-04") and grown(refs("w-03", "w-04"), refs()) == refs("w-03", "w-04")
    assert grown(refs(), refs("w-05")) == refs("w-05")
    assert plan_conflicts({"w-00", "w-03"}, refs("w-03", "w-09")) == {"w-03"} and plan_conflicts(["w-00"], []) == frozenset()
    assert plan_conflicts({"w-03"}, [WordRef("w-03", 2)]) == {"w-03"}  # compared by item id, whatever the version
    assert joiner_admitted({"w-00", "w-01"}, refs("w-03", "w-04")) is True
    assert joiner_admitted({"w-00", "w-03"}, refs("w-03", "w-04")) is False
    assert joiner_admitted(set(), refs("w-03")) is True and joiner_admitted({"w-00"}, refs()) is True


# --- the class session in the exposure index ------------------------------------------------------------------------------------------


def test_a_class_session_is_exposure_from_the_moment_a_child_joins_until_they_leave_or_the_class_ends() -> None:
    fact = ClassSessionFact("k1", frozenset({"w-00", "w-01"}), frozenset({"w-01"}), at(1), at(1, hours=1),
                            (Presence("c1", at(1)), Presence("c2", at(1, minutes=10)), Presence("c3", at(1), at(1, minutes=20))))
    assert fact.session_id == class_session_id("k1") == "class.k1"
    first, late, left = (child_fact(fact, p) for p in fact.roster)
    assert (first.session_id, first.words, first.concealed, first.started_at, first.closed_at) == (
        "class.k1", frozenset({"w-00", "w-01"}), frozenset({"w-01"}), at(1), at(1, hours=1))
    assert late.started_at == at(1, minutes=10) and late.closed_at == at(1, hours=1) and left.closed_at == at(1, minutes=20)
    assert first.exposes("w-00") and not first.exposes("w-01")  # a concealed word is not exposure
    running = child_fact(dataclasses.replace(fact, closed_at=None), fact.roster[0])
    assert running.closed_at is None  # a class that is still running counts as exposure now (OUT-I4 S1)
    assert child_fact(dataclasses.replace(fact, closed_at=None), fact.roster[2]).closed_at == at(1, minutes=20)


def test_a_class_session_fact_refuses_what_is_not_one() -> None:
    with pytest.raises(ValueError, match="^a child leaves after joining$"):
        Presence("c1", at(1), at(0))
    with pytest.raises(ValueError, match="^a child id is a short identifier$"):
        Presence("not an id", at(1))
    with pytest.raises(ValueError, match="^a child is once on a roster$"):
        ClassSessionFact("k1", frozenset(), frozenset(), at(1), None, (Presence("c1", at(1)), Presence("c1", at(2))))
    with pytest.raises(ValueError, match="^a class id is a short identifier$"):
        ClassSessionFact("not an id", frozenset(), frozenset(), at(1))
    assert Presence("c1", at(1), at(1)).left_at == at(1)


# --- the class-level measures ---------------------------------------------------------------------------------------------------------


def summary(class_id: str = "k1", **overrides) -> ClassSummary:
    base = dict(class_id=class_id, arm="A", turns=(("c1", 2), ("c2", 2), ("c3", 2), ("c4", 2)), session_s=2400, on_plan_s=2000,
                reanchor_s=(30, 90), teacher_commands=2, hand_backs=1, alerts=2, alerts_resolved=1, floor_yield_ms=(300, 500),
                invitation_ms=(900, 1200))
    base.update(overrides)
    return ClassSummary(**base)


def test_the_gini_of_turns_is_exact_and_absent_without_data() -> None:
    assert gini([1, 1, 1, 1]) == 0 and gini([5]) == 0
    assert gini([0, 0, 0, 4]) == F(3, 4) and gini([4, 0, 0, 0]) == F(3, 4)  # order does not matter
    assert gini([1, 2, 3, 4]) == F(1, 4) and gini([0, 0, 1, 1]) == F(1, 2)
    assert gini([]) is None and gini([0, 0]) is None


def test_the_class_measures_sum_over_classes_and_leave_out_what_has_no_denominator() -> None:
    k1 = summary("k1")
    k2 = summary("k2", turns=(("c5", 0), ("c6", 0), ("c7", 0), ("c8", 4)), session_s=1200, on_plan_s=1200, reanchor_s=(60,), teacher_commands=4,
                 hand_backs=0, alerts=0, alerts_resolved=0)
    k3 = summary("k3", turns=(("c9", 0),), session_s=0, on_plan_s=0, reanchor_s=(), teacher_commands=0, hand_backs=0, alerts=0, alerts_resolved=0)
    assert on_plan_ratio([k1, k2]) == F(3200, 3600) and on_plan_ratio([]) is None and on_plan_ratio([k3]) is None
    assert mean_gini([k1, k2]) == F(3, 8) and mean_gini([k3]) is None and mean_gini([]) is None  # k3 has no turn: left out
    assert median_reanchor_s([k1, k2]) == 60 and median_reanchor_s([summary(reanchor_s=(10, 20))]) == 10 and median_reanchor_s([k3]) is None
    assert median_reanchor_s([summary(reanchor_s=(10, 20, 30, 40))]) == 20 and median_reanchor_s([summary(reanchor_s=(7,))]) == 7
    assert per_class_hour("teacher_commands", [k1, k2]) == F(6 * 3600, 3600) and per_class_hour("hand_backs", [k1, k2]) == F(3600, 3600)
    assert per_class_hour("alerts", [k3]) is None
    assert alert_resolution([k1, k2]) == F(1, 2) and alert_resolution([k2]) is None


def test_the_dashboard_is_the_descriptive_data_of_the_weeks() -> None:
    k1 = summary("k1", privacy_incidents=1, critical_failures=2)
    k2 = summary("k2", floor_yield_ms=(700,), invitation_ms=(2000,), alerts=1, alerts_resolved=1)
    board = dashboard([k1, k2])
    assert (board.classes, board.alerts, board.privacy_incidents, board.critical_failures) == (2, 3, 1, 2)
    assert board.on_plan_ratio == F(4000, 4800) and board.mean_gini == 0 and board.median_reanchor_s == 30
    assert board.teacher_commands_per_hour == F(4 * 3600, 4800) and board.hand_backs_per_hour == F(2 * 3600, 4800)
    assert board.alert_resolution == F(2, 3) and board.floor_yield_p95_ms == 700 and board.invitation_p95_ms == 2000
    empty = dashboard([])
    assert (empty.classes, empty.alerts, empty.on_plan_ratio, empty.floor_yield_p95_ms, empty.privacy_incidents) == (0, 0, None, None, 0)


def test_a_class_summary_refuses_what_is_not_a_count_of_a_class() -> None:
    for overrides in ({"turns": (("c1", -1),)}, {"session_s": -1}, {"on_plan_s": 2401}, {"alerts_resolved": 3}, {"reanchor_s": (-1,)},
                      {"floor_yield_ms": (-1,)}, {"invitation_ms": (-1,)}, {"privacy_incidents": -1}, {"critical_failures": -1}, {"hand_backs": -1},
                      {"teacher_commands": -1}, {"alerts": -1, "alerts_resolved": -1}):
        with pytest.raises(ValueError, match="^a class summary counts from zero|^turns are counted from zero"):
            summary(**overrides)
    with pytest.raises(ValueError, match="^the arm is A or B$"):
        summary(arm="C")
    with pytest.raises(ValueError, match="^a child id is a short identifier$"):
        summary(turns=(("not an id", 1),))
    assert summary(arm=None).arm is None and summary(on_plan_s=2400).on_plan_s == 2400 and summary(alerts_resolved=2).alerts_resolved == 2


# --- the admission rule (OUT-D32) -----------------------------------------------------------------------------------------------------


RULE = dataclasses.replace(draft_admission_rule(), ratified=True)
GOOD = AdmissionEvidence(F(10), F(1, 10), F(3, 10), F(3, 10), 0, 0, 800, 2500, F(2), F(2), F(7, 10), True)


def test_the_class_experiment_admits_only_when_every_criterion_holds() -> None:
    verdict = admit(RULE, GOOD)
    assert verdict.admitted and verdict.failed == () and tuple(name for name, _ in verdict.met) == CRITERIA and all(ok for _, ok in verdict.met)


@pytest.mark.parametrize(("criterion", "evidence"), [
    ("capability_benchmark", {"capability_benchmark_passed": False}), ("capability_benchmark", {"capability_benchmark_passed": None}),
    ("gain_difference", {"gain_difference": F(19, 2)}), ("gain_difference", {"gain_difference": None}),
    ("gain_interval", {"gain_interval_low": F(0)}), ("gain_interval", {"gain_interval_low": None}),
    ("turn_equity", {"gini_lumi": F(31, 100)}), ("turn_equity", {"gini_lumi": None}), ("turn_equity", {"gini_control": None}),
    ("privacy", {"privacy_incidents": 1}), ("privacy", {"privacy_incidents": None}),
    ("safety", {"critical_failures": 1}), ("safety", {"critical_failures": None}),
    ("floor_latency", {"floor_yield_p95_ms": 801}), ("floor_latency", {"floor_yield_p95_ms": None}),
    ("invitation_latency", {"invitation_p95_ms": 2501}), ("invitation_latency", {"invitation_p95_ms": None}),
    ("disruption", {"disruption_lumi": F(21, 10)}), ("disruption", {"disruption_lumi": None}), ("disruption", {"disruption_control": None}),
    ("guardian_opt_in", {"guardian_opt_in": F(69, 100)}), ("guardian_opt_in", {"guardian_opt_in": None}),
])
def test_one_failed_or_missing_number_fails_exactly_its_criterion(criterion, evidence) -> None:
    verdict = admit(RULE, dataclasses.replace(GOOD, **evidence))
    assert not verdict.admitted and verdict.failed == (criterion,)


def test_the_margins_of_the_rule_widen_the_equity_and_disruption_criteria_and_the_benchmark_gate_can_be_off() -> None:
    loose = dataclasses.replace(RULE, turn_equity_margin=F(1, 10), max_disruption_worsening=F(1), max_privacy_incidents=1, max_critical_failures=1,
                                max_floor_yield_p95_ms=900, max_invitation_p95_ms=3000, min_gain_difference=F(5), interval_floor=F(-1))
    worse = dataclasses.replace(GOOD, gini_lumi=F(4, 10), disruption_lumi=F(3), privacy_incidents=1, critical_failures=1, floor_yield_p95_ms=900,
                                invitation_p95_ms=3000, gain_difference=F(5), gain_interval_low=F(-1, 2))
    assert admit(loose, worse).admitted
    assert not admit(RULE, worse).admitted
    no_gate = dataclasses.replace(RULE, requires_capability_benchmark=False)
    assert admit(no_gate, dataclasses.replace(GOOD, capability_benchmark_passed=None)).admitted


# --- the codec ----------------------------------------------------------------------------------------------------------------------


def test_the_class_events_round_trip_through_the_codec() -> None:
    content = synthetic_class_content()
    events = [CP.ClassProtocolDrafted("p", content), CP.ClassProtocolEdited(content), CP.ClassProtocolLocked("a" * 64, "owner-msg-1", at()),
              CP.ClassProtocolClosed(at(1)), CR.ClassRegisterOpened("r", "a" * 64), CR.ClassEnrolled(1, "k1", "A", "owner-msg-1", at()),
              CR.ClassWithdrawn("k1", "teacher", at(1))]
    for event in events:
        tag, data = encode_event(event)
        assert tag.startswith(("classprotocol.", "classregister.")) and decode_event(tag, data) == event


def test_the_register_keeps_the_time_and_the_version_of_each_step_and_a_withdrawal_names_a_class() -> None:
    protocol = locked_class_protocol()
    opened = opened_register(protocol)
    first = enroll(opened, "k1", protocol)
    assert opened.version == 1 and first.version == 2 and first.of("k1").enrolled_at == at() and opened.register_id == "class-register"
    assert CR.fold([CR.ClassRegisterOpened("r", "a" * 64)]).register_id == "r"
    with pytest.raises(ValueError, match="^a class id is a short identifier$"):
        CR.WithdrawClass("not an id", "teacher", at())
    with pytest.raises(ValueError, match="^a class id is a short identifier$"):
        summary(class_id="not an id")


def test_the_median_is_the_nearest_rank_of_an_odd_and_a_long_list() -> None:
    assert median_reanchor_s([summary(reanchor_s=tuple(range(1, 102)))]) == 51 and median_reanchor_s([summary(reanchor_s=(5, 1, 3))]) == 3


def test_the_service_gives_item_references_with_the_pinned_versions() -> None:
    from arkacademy.curriculum.contracts import ItemRef
    from arkacademy.outcomes.application.held_out import class_held_out_refs
    from arkacademy.outcomes.domain.protocol import ProtocolState

    protocol = ProtocolState("p", Status.LOCKED, synthetic_content(), "h", "owner-msg-1")
    assert class_held_out_refs(protocol, [enrolled(1, "A")], None, None) == frozenset(ItemRef(f"w-0{n}", 1) for n in (3, 4, 5))
