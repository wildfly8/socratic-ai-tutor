"""The assembler of the published group plan of `003` into the aggregate's plan (specs/011-facilitation T048): the seed plan of `003` (drafts, synthetic words)
through `GroupPlanPort`-shaped fakes of `005`'s pre-approval and safe scripts."""

from __future__ import annotations

from dataclasses import replace

from arkacademy.curriculum.contracts import ItemRef, UnknownGroupPlan
from arkacademy.curriculum.domain.group import group_view
from arkacademy.curriculum.domain.group_seed import seed_group_plan
from arkacademy.facilitation.application.assembler import ClassAssembler
from arkacademy.facilitation.domain import MoveKind, decide, problems
from arkacademy.shared.lexicon import LeakSpec


class Plans:
    def __init__(self, plan: object) -> None:
        self.plan = plan

    def published_plan(self, plan_id: str, version: int, content_hash: str):  # type: ignore[no-untyped-def]
        if (plan_id, version) != ("g", 1):
            raise UnknownGroupPlan
        return self.plan

    def next_plan(self, course_id: str, roster_size: int):  # type: ignore[no-untyped-def]
        return self.plan


class Approver:
    def __init__(self, refuse: frozenset[str] = frozenset()) -> None:
        self.refuse = refuse
        self.asked: list[str] = []

    def preapprove(self, text: str) -> str | None:
        self.asked.append(text)
        return None if any(r in text for r in self.refuse) else f"v-{len(self.asked)}"


class Scripts:
    def __init__(self, have: frozenset[str] = frozenset({"grp.safe.room", "grp.safe.pause"})) -> None:
        self.have = have

    def line(self, script_id: str, language: str) -> tuple[str, str] | None:
        return (f"{script_id} {language}", f"vs-{script_id}-{language}") if script_id in self.have else None


class Words:
    def word(self, ref: ItemRef) -> str | None:
        return ref.item_id.removeprefix("gw-")

    def leak_spec(self, ref: ItemRef) -> LeakSpec | None:
        return LeakSpec(ref.item_id.removeprefix("gw-"))


def published():  # type: ignore[no-untyped-def]
    content = seed_group_plan()
    verdicts = {}
    from arkacademy.curriculum.domain.group import _move_text  # the texts' hashes, approved one by one

    for move in content.moves:
        for asset in (move.ko, move.en):
            t = _move_text(content, asset, {})
            verdicts[t.text_hash] = f"vd-{len(verdicts)}"
    return group_view(content, verdicts, plan_id="g", version=1)


def assembler(approver: Approver | None = None, scripts: Scripts | None = None) -> ClassAssembler:
    return ClassAssembler(Plans(published()), approver or Approver(), scripts or Scripts(), Words())


def test_the_seed_plan_is_assembled_into_a_plan_the_aggregate_accepts() -> None:
    out = assembler().assemble("g", 1, "any")
    assert out.problems == () and out.plan is not None and out.plan_ref is not None and out.left_out == ()
    assert problems(out.plan) == () and next(p.phase_id for p in out.plan.phases) == "warmup" and out.plan.ladder[-1].kind is MoveKind.HAND_BACK
    assert {m.move_id for m in out.plan.scripts} == {"grp.safe.room", "grp.safe.pause"}


def test_a_word_slot_is_expanded_into_one_pre_approved_move_per_item_and_a_refused_word_is_left_out_and_reported() -> None:
    approver = Approver()
    out = assembler(approver).assemble("g", 1, "h")
    assert out.plan is not None
    expanded = [m for ph in out.plan.phases for m in ph.moves if ":" in m.move_id]
    assert expanded and all("{word}" not in ln.text for m in expanded for ln in m.lines) and approver.asked
    refusing = assembler(Approver(refuse=frozenset({"banana"}))).from_published(published())
    assert refusing.left_out == () or all(":" in x for x in refusing.left_out)
    none = assembler(Approver(refuse=frozenset({"a", "e", "i", "o", "u"}))).from_published(published())
    assert none.plan is None and none.left_out and none.problems


def test_a_script_with_no_approved_line_is_absent_and_the_plan_is_still_valid_fail_closed() -> None:
    out = assembler(scripts=Scripts(frozenset())).from_published(published())
    assert out.plan is not None and out.plan.scripts == ()


def test_a_plan_that_is_not_well_formed_by_003s_own_check_is_refused_with_fixed_codes() -> None:
    bad = replace(published(), ladder=published().ladder[:-1])
    out = assembler().from_published(bad)
    assert out.plan is None and out.problems and all(":" in p for p in out.problems)


def test_the_opened_class_takes_the_assembled_plan() -> None:
    from arkacademy.facilitation.domain import OpenClass
    from tests.property.facilitation.factories import CLASS, TEACHER, at

    out = assembler().assemble("g", 1, "h")
    assert out.plan is not None and out.plan_ref is not None
    result = decide(None, OpenClass("open", 1, at(0), CLASS, out.plan_ref, out.plan, (TEACHER,)))
    assert not hasattr(result, "code"), result


class HeldOutFake:
    """`008`'s HeldOutPort for a roster: the words held out for a class, and the joiner check against the running activity."""

    def __init__(self, held: frozenset[ItemRef], joiner_held: frozenset[str] = frozenset()) -> None:
        self.held, self.joiner_held, self.rosters = held, joiner_held, []

    def held_out_for_class(self, roster, arm=None, tx=None):  # type: ignore[no-untyped-def]
        self.rosters.append((tuple(roster), arm))
        return self.held

    def joiner_admitted(self, activity_words, learner_id):  # type: ignore[no-untyped-def]
        return not (set(activity_words) & self.joiner_held)


def test_a_held_out_word_is_in_no_phase_and_is_frozen_into_the_opened_class_and_its_event_round_trips() -> None:
    from arkacademy.facilitation.contracts import decode_event, encode_event
    from arkacademy.facilitation.domain import OpenClass
    from tests.property.facilitation.factories import CLASS, TEACHER, at

    base = assembler().assemble("g", 1, "h")
    assert base.plan is not None
    word = next(i for ph in base.plan.phases for i in ph.items)
    ref = next(ref for ph in published().phases for ref in ph.items if ref.item_id == word)
    port = HeldOutFake(frozenset({ref}))
    out = ClassAssembler(Plans(published()), Approver(), Scripts(), Words(), port).assemble("g", 1, "h", ("c1", "c2"), "arm-a")
    assert out.plan is not None and port.rosters == [(("c1", "c2"), "arm-a")]
    assert all(word not in ph.items for ph in out.plan.phases) and out.held_out == (f"{ref.item_id}@{ref.version}",)
    assert out.plan_ref is not None
    opened = decide(None, OpenClass("open", 1, at(0), CLASS, out.plan_ref, out.plan, (TEACHER,), out.held_out))
    event = opened[0]  # type: ignore[index]
    assert event.held_out == out.held_out
    row = encode_event(event)
    assert decode_event(row.type_ref, row.cmd_id, row.at, row.payload).held_out == out.held_out  # type: ignore[union-attr]
    old = {k: v for k, v in row.payload.items() if k != "held_out"}  # a stored row from before the field existed
    assert decode_event(row.type_ref, row.cmd_id, row.at, old).held_out == ()  # type: ignore[union-attr]


def test_a_late_joiner_is_admitted_to_the_running_activity_only_if_none_of_their_held_out_words_is_in_it() -> None:
    from tests.integration.facilitation.app_harness import World

    state = World().s
    words = state.phase.items
    assert not ClassAssembler(Plans(published()), Approver(), Scripts(), Words()).late_joiner_admitted(state, "c9")  # no port: fail closed
    held = ClassAssembler(Plans(published()), Approver(), Scripts(), Words(), HeldOutFake(frozenset(), frozenset(words or {"x"})))
    free = ClassAssembler(Plans(published()), Approver(), Scripts(), Words(), HeldOutFake(frozenset(), frozenset({"zzz"})))
    assert free.late_joiner_admitted(state, "c9") and (not words or not held.late_joiner_admitted(state, "c9"))
