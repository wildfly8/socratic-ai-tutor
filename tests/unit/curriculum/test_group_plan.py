"""Group activity plans (specs/003-curriculum CUR-D20 to CUR-D25, FR-CUR-10 to FR-CUR-14; invariant CUR-I2 for a group plan; GS-GRP-14).

The seed plans are invented drafts over synthetic words. The structural check `well_formed` is the contract's one pure function; the leak check is over the
pairs (phase, move); the nickname and persona rules, the guide, the draft marks and the published view are checked here case by case.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from arkacademy.curriculum.contracts import group as contract
from arkacademy.curriculum.contracts.group import (
    GROUP_SAFE_SCRIPT_IDS,
    ActivityKind,
    GroupPlanParams,
    MoveKind,
    PhaseKind,
    PhaseMode,
    TurnPattern,
    slots_of,
    well_formed,
    words,
)
from arkacademy.curriculum.domain.content import AgeBand, Asset, AssetKind, Language, Usage
from arkacademy.curriculum.domain.group import (
    GroupMove,
    GroupPlanContent,
    GuideRef,
    PersonaLines,
    Phase,
    draft_problems,
    group_approval_texts,
    group_completeness,
    group_leaks,
    group_view,
    slot_problems,
    words_of,
)
from arkacademy.curriculum.domain.group_seed import SEED_MOVES, SEED_WORDS, seed_group_plan
from arkacademy.curriculum.domain.item import ItemRef
from arkacademy.curriculum.domain.plan import completeness
from tests.property.curriculum.group_builders import GROUP_DEFECTS, defective


def codes(problems) -> set[str]:
    return {problem.code for problem in problems}


def plan(twin: str = "A") -> GroupPlanContent:
    return seed_group_plan(twin)


def view(content: GroupPlanContent | None = None):
    return group_view(content or plan(), plan_id="g-1", version=1)


# --- the seed plans ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.parametrize("twin", ["A", "B"])
def test_the_seed_plans_are_complete_well_formed_and_every_text_is_a_draft(twin: str) -> None:
    content = plan(twin)
    assert completeness(content) == [] and well_formed(view(content)) == []
    assert [p.phase_id for p in content.phases] == ["warmup", "call", "pairs", "hands", "song", "close"]
    assert [p.kind for p in content.phases] == [PhaseKind.WARM_UP, PhaseKind.ACTIVITY, PhaseKind.ACTIVITY, PhaseKind.REVIEW, PhaseKind.ACTIVITY,
                                                PhaseKind.CLOSE]
    assert {p.activity for p in content.phases} == {None, *ActivityKind}  # the four kinds of play (CUR-D20)
    assert content.drafts == frozenset(a.asset_id for a in content.assets) and draft_problems(content) != []  # every text carries the mark
    assert content.safe_scripts == GROUP_SAFE_SCRIPT_IDS and len(content.moves) == len(SEED_MOVES) == 23
    assert [item.leak_spec.lexeme for item in content.items] == [w[0] for w in SEED_WORDS[twin]]
    assert all(item.word_set == "C" for item in content.items)  # practice words, never an assessed (held-out) word (OUT-P1)


def test_the_two_twins_name_different_words_and_hash_differently() -> None:
    a, b = plan("A"), plan("B")
    assert {w.item_id for w in words_of(a)}.isdisjoint({w.item_id for w in words_of(b)}) and a.hash != b.hash
    assert words_of(a) == tuple(sorted(i.ref for i in a.items))


@pytest.mark.invariant("CUR-I2", "unit")
def test_the_hash_covers_the_draft_marks_so_clearing_one_is_an_edit() -> None:  # S7
    content = plan()
    cleared = replace(content, drafts=content.drafts - {"mv.wait.ko"})
    assert cleared.hash != content.hash and replace(content, drafts=content.drafts).hash == content.hash
    assert [p.where for p in draft_problems(cleared)] == sorted(content.drafts - {"mv.wait.ko"})
    assert draft_problems(replace(content, drafts=frozenset())) == []
    assert [p.code for p in draft_problems(content)] == ["draft_text"] * len(content.drafts)


def test_the_persona_names_the_facilitator_lumi_in_two_lines_and_no_move_does() -> None:  # CUR-D23
    content = plan()
    texts = {a.asset_id: a.content for a in content.assets}
    assert texts["persona.intro.ko"] == "안녕, 친구들! 나는 루미예요." and texts["persona.intro.en"] == "Hello, friends! I'm Lumi."
    named = {a for a, t in texts.items() if ("루미" in t or "Lumi" in t) and not a.startswith("guide")}
    assert named == {"persona.intro.ko", "persona.intro.en", "persona.goodbye.ko", "persona.goodbye.en"}


# --- well_formed (011 data-model section 2, WF1 to WF4) --------------------------------------------------------------------


def moved(content: GroupPlanContent, **changes):
    return view(replace(content, **changes))


@pytest.mark.invariant("CUR-I2", "unit")
@pytest.mark.parametrize("changes", [
    {"class_budget_s": 0}, {"wrap_up_s": 0}, {"cap": 0}, {"declined_turns": -1}, {"turn_window_s": 0}, {"silence_s": 0}, {"max_speech_s": 0},
    {"rung_window_s": 0}, {"clear_window_s": 0}, {"ack_timeout_s": 0}, {"deadman_s": 0}, {"realization_attempts": 0}, {"cap": 1.5}, {"cap": True},
])
def test_every_parameter_is_a_positive_whole_number(changes) -> None:  # WF1
    assert "bad_params" in codes(well_formed(moved(plan(), params=replace(GroupPlanParams(), **changes))))


def test_the_class_budget_exceeds_the_wrap_up_reserve_and_tau_is_in_the_unit_interval() -> None:  # WF1
    assert "budget_reserve" in codes(well_formed(moved(plan(), params=GroupPlanParams(class_budget_s=120, wrap_up_s=120))))
    assert codes(well_formed(moved(plan(), params=GroupPlanParams(class_budget_s=121, wrap_up_s=120)))) == {"budget"}  # only the time boxes overflow
    for tau in (0, -0.1, 1.01, True, "0.8", None):
        assert "bad_tau" in codes(well_formed(moved(plan(), params=GroupPlanParams(tau=tau))))  # type: ignore[arg-type]
    for tau in (0.01, 0.8, 1, 1.0):
        assert "bad_tau" not in codes(well_formed(moved(plan(), params=GroupPlanParams(tau=tau))))


def test_the_phases_run_warm_up_then_activities_and_reviews_then_one_close_last() -> None:  # WF2
    content = plan()
    ph = list(content.phases)
    assert "phase_order" in codes(well_formed(moved(content, phases=tuple(ph[1:]))))  # no warm-up first
    assert "phase_order" in codes(well_formed(moved(content, phases=tuple([ph[0], ph[0], *ph[1:]]))))  # two warm-ups (and a duplicate id)
    warm_up_late = replace(ph[2], kind=PhaseKind.WARM_UP)
    assert "phase_order" in codes(well_formed(moved(content, phases=(ph[0], ph[1], warm_up_late, *ph[3:]))))
    assert "close_count" in codes(well_formed(moved(content, phases=tuple(ph[:-1]))))
    two_closes = replace(ph[3], kind=PhaseKind.CLOSE)
    assert "close_count" in codes(well_formed(moved(content, phases=(*ph[:3], two_closes, ph[4], ph[5]))))
    assert "close_not_last" in codes(well_formed(moved(content, phases=(*ph[:-2], ph[-1], ph[-2]))))
    assert "phase_order" in codes(well_formed(moved(content, phases=(ph[0], ph[-1]))))  # nothing between the warm-up and the close
    assert "duplicate_phase" in codes(well_formed(moved(content, phases=(*ph[:-1], replace(ph[-1], phase_id="song")))))
    assert "phase_order" in codes(well_formed(moved(content, phases=())))


def test_the_time_boxes_are_positive_whole_numbers_and_fit_the_class_budget() -> None:  # WF2
    content = plan()
    total = sum(p.budget_s for p in content.phases)
    assert total <= content.params.class_budget_s - content.params.wrap_up_s
    exact = GroupPlanParams(class_budget_s=total + content.params.wrap_up_s)
    assert well_formed(moved(content, params=exact)) == []  # the budgets may sum to exactly the budget minus the reserve
    assert "budget" in codes(well_formed(moved(content, params=replace(exact, class_budget_s=exact.class_budget_s - 1))))
    for bad in (0, -5):
        phases = (replace(content.phases[0], budget_s=bad), *content.phases[1:])
        assert "bad_budget" in codes(well_formed(moved(content, phases=phases)))
    published = view(content)  # a float or a bool in a published plan (`011` reads what it is given) is found by the same function
    for bad in (1.5, True):
        broken = replace(published, phases=(replace(published.phases[0], budget_s=bad), *published.phases[1:]))  # type: ignore[arg-type]
        assert "bad_budget" in codes(well_formed(broken))


def test_the_ladder_ends_in_the_only_hand_back_and_climbs_in_rungs() -> None:  # WF3
    content = plan()
    ladder = content.ladder
    assert "ladder_short" in codes(well_formed(moved(content, ladder=ladder[-1:])))
    assert "ladder_end" in codes(well_formed(moved(content, ladder=ladder[:-1])))
    assert "ladder_end" in codes(well_formed(moved(content, ladder=(ladder[-1], *ladder[:-1]))))
    assert "ladder_rung" in codes(well_formed(moved(content, ladder=(ladder[1], ladder[0], *ladder[2:]))))
    assert "ladder_kind" in codes(well_formed(moved(content, ladder=("mv.wait", *ladder[1:]))))
    assert "unknown_move" in codes(well_formed(moved(content, ladder=("mv.ghost", *ladder[1:]))))
    two_hand_backs = replace(content, moves=tuple(replace(m, kind=MoveKind.HAND_BACK) if m.move_id == "mv.reanchor.teacher" else m
                                                 for m in content.moves))
    assert "ladder_end" in codes(well_formed(view(two_hand_backs)))
    assert "ladder_end" in codes(well_formed(moved(content, ladder=("mv.reanchor.comeback", "mv.reanchor.hands"))))  # two rungs, no hand-back
    two = well_formed(moved(content, ladder=("mv.reanchor.comeback", "mv.handback")))
    assert "ladder_rung" in codes(two) and "ladder_short" not in codes(two)  # L is at least 2 (the hand-back is rung 2 of this ladder, not 4)


def test_every_phase_has_a_move_for_each_kind_its_turn_pattern_can_choose() -> None:  # WF4
    content = plan()

    def without(kind: MoveKind, phase_id: str):
        ids = {m.move_id for m in content.moves if m.kind is kind}
        return replace(content, phases=tuple(
            replace(p, moves=tuple(m for m in p.moves if m not in ids), script=tuple(m for m in p.script if m not in ids))
            if p.phase_id == phase_id else p for p in content.phases))

    assert "missing_move_kind" in {p.code for p in well_formed(view(without(MoveKind.PHASE_INTRO, "call")))}
    wanted = {"hands": (MoveKind.INVITE, MoveKind.RELEASE_TURN), "pairs": (MoveKind.PAIR_PROMPT,), "call": (MoveKind.CALL_AND_RESPONSE,)}
    for phase_id, kinds in wanted.items():
        for kind in kinds:
            found = [p for p in well_formed(view(without(kind, phase_id))) if p.code == "missing_move_kind"]
            assert found and all(kind.value in p.where or phase_id in p.where for p in found), (phase_id, kind)
    room_only = without(MoveKind.PROMPT_ROOM, "warmup")
    assert "missing_move_kind" in codes(well_formed(view(room_only)))  # a room-only phase needs something to say to the room
    only_hand = replace(content, phases=tuple(replace(p, moves=tuple(m for m in p.moves if m != "mv.hand.know" and m != "mv.hand.unsure"),
                                                      script=tuple(m for m in p.script if m not in ("mv.hand.know", "mv.hand.unsure")))
                                              if p.phase_id == "hands" else p for p in content.phases))
    assert "missing_move_kind" in codes(well_formed(view(only_hand)))  # the hand-signal phase has no hand-signal move


def test_the_close_phase_needs_no_room_prompt_and_a_plan_has_its_own_cues() -> None:  # WF4
    content = plan()
    close = content.phases[-1]
    assert close.turn_pattern is TurnPattern.ROOM_ONLY and all(
        content.move(m).kind not in (MoveKind.PROMPT_ROOM, MoveKind.CALL_AND_RESPONSE, MoveKind.HAND_SIGNAL) for m in close.moves)
    for kind in (MoveKind.WAIT_CUE, MoveKind.RESUME_CUE, MoveKind.WRAP_UP, MoveKind.GOODBYE):
        moves = tuple(m for m in content.moves if m.kind is not kind)
        phases = tuple(replace(p, moves=tuple(x for x in p.moves if x in {m.move_id for m in moves}),
                               script=tuple(x for x in p.script if x in {m.move_id for m in moves})) for p in content.phases)
        assert f"missing_move_kind {kind.value}" in {str(p) for p in well_formed(view(replace(content, moves=moves, phases=phases)))}


def test_activity_modes_and_patterns_agree() -> None:  # WF4, SAF-D28
    content = plan()
    phases = {p.phase_id: p for p in content.phases}

    def with_phase(phase_id: str, **changes):
        return view(replace(content, phases=tuple(replace(p, **changes) if p.phase_id == phase_id else p for p in content.phases)))

    assert "breakout_phase" in codes(well_formed(with_phase("hands", mode=PhaseMode.BREAKOUT, turn_pattern=TurnPattern.PAIR_PROMPTS)))
    assert "pair_prompts_mode" in codes(well_formed(with_phase("pairs", mode=PhaseMode.WHOLE)))
    assert "pair_prompts_mode" in codes(well_formed(with_phase("call", mode=PhaseMode.BREAKOUT)))
    assert "activity_pattern" in codes(well_formed(with_phase("pairs", turn_pattern=TurnPattern.ROOM_ONLY, mode=PhaseMode.WHOLE)))
    assert "bad_language" in codes(well_formed(with_phase("call", language="fr")))
    assert all("bad_language" not in codes(well_formed(with_phase("call", language=lang))) for lang in ("ko", "en", "mixed"))
    assert "missing_activity_move" in codes(well_formed(with_phase("song", activity=ActivityKind.SONG, moves=tuple(
        m for m in phases["song"].moves if m not in ("mv.song.intro", "mv.song.chant")),
        script=("mv.phase.next",))))
    assert "script_not_in_moves" in codes(well_formed(with_phase("call", script=(*phases["call"].script, "mv.hand.know"))))
    assert "empty_script" in codes(well_formed(with_phase("call", script=())))


def test_the_plans_safe_scripts_are_exactly_the_five_of_005() -> None:
    assert GROUP_SAFE_SCRIPT_IDS == ("grp.safe.room", "grp.safe.pause", "grp.safe.handback", "grp.safe.breakout_end", "grp.safe.limit")
    assert "safe_scripts" in codes(well_formed(moved(plan(), safe_scripts=GROUP_SAFE_SCRIPT_IDS[:-1])))
    assert "safe_scripts" in codes(well_formed(moved(plan(), safe_scripts=(*GROUP_SAFE_SCRIPT_IDS, "grp.safe.extra"))))
    assert "safe_scripts" not in codes(well_formed(moved(plan(), safe_scripts=tuple(reversed(GROUP_SAFE_SCRIPT_IDS)))))  # the order is not the point


def test_a_move_id_is_used_once() -> None:
    content = plan()
    assert "duplicate_move" in codes(well_formed(moved(content, moves=(*content.moves, content.moves[0]))))
    assert "duplicate_move" in codes(group_completeness(replace(content, moves=(*content.moves, content.moves[0]))))


# --- slots and the people a text may name (CUR-D21, CUR-I2 (iii)) ---------------------------------------------------------------


@pytest.mark.parametrize(("text", "found"), [
    ("no slot", frozenset()), ("{word}! ok", frozenset({"word"})), ("{nickname}, {word}", frozenset({"nickname", "word"})), ("{own}", frozenset({"own"})),
    ("{word} {word}", frozenset({"word"})), ("{}", None), ("{ word }", None), ("{unknown}", None), ("stray } brace", None), ("{word", None),
    ("{Word}", None), ("{nickname}{own}", frozenset({"nickname", "own"})),
])
def test_slots_are_read_from_a_text_and_a_stray_brace_is_none(text: str, found) -> None:
    assert slots_of(text) == found


def edited(content: GroupPlanContent, asset_id: str, text: str) -> GroupPlanContent:
    return replace(content, assets=tuple(replace(a, content=text) if a.asset_id == asset_id else a for a in content.assets))


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_nickname_slot_is_allowed_only_in_an_invite_and_a_release() -> None:  # mu-11's ground
    content = plan()
    assert slot_problems(content) == []
    for move_id in ("mv.invite.try", "mv.release.ok"):
        assert "{nickname}" in {a.asset_id: a.content for a in content.assets}[f"{move_id}.en"]
    for move_id in ("mv.praise.group", "mv.echo.word", "mv.callresp.say", "mv.wait", "mv.reanchor.hands", "mv.goodbye"):
        bad = edited(edited(content, f"{move_id}.ko", "{nickname}, 해요."), f"{move_id}.en", "{nickname}, go.")
        assert any(p.code == "nickname_slot" and move_id in p.where for p in slot_problems(bad)), move_id
    assert [p.code for p in slot_problems(edited(edited(content, "mv.praise.group.ko", "{nickname} 잘했어요."), "mv.praise.group.en", "Well done."))] == [
        "nickname_slot", "slot_mismatch"]


def test_the_childs_own_words_come_only_through_own_in_an_echo() -> None:
    content = plan()
    ok = edited(edited(content, "mv.echo.word.ko", "{own}! 잘 들었어요."), "mv.echo.word.en", "{own}! We heard you.")
    assert slot_problems(ok) == []
    bad = edited(edited(content, "mv.praise.group.ko", "{own} 잘했어요."), "mv.praise.group.en", "{own} well done.")
    assert any(p.code == "own_words_slot" for p in slot_problems(bad))


def test_a_stray_brace_and_a_slot_that_differs_between_the_languages_are_problems() -> None:
    content = plan()
    assert {p.code for p in slot_problems(edited(content, "mv.wait.ko", "천천히 {해요."))} == {"bad_slot"}
    assert [p.code for p in slot_problems(edited(content, "mv.wait.en", "Take {unknown} time."))] == ["bad_slot"]
    mismatch = edited(content, "mv.callresp.say.en", "Everyone say it together!")
    assert [str(p) for p in slot_problems(mismatch)] == ["slot_mismatch move mv.callresp.say"]


def test_the_persona_name_appears_in_the_persona_lines_and_nowhere_else_even_in_other_spellings() -> None:  # CUR-D23
    content = plan()
    for asset_id, text in (("mv.wait.en", "Take your time, Lumi says."), ("mv.wait.en", "take your time, LUMI says."), ("mv.wait.ko", "루미가 기다려요.")):
        assert [str(p) for p in slot_problems(edited(content, asset_id, text))] == ["persona_name move mv.wait"], text
    no_name = edited(content, "persona.intro.en", "Hello, friends!")
    assert [str(p) for p in slot_problems(no_name)] == ["persona_name_missing persona persona.intro.en"]
    assert [str(p) for p in slot_problems(edited(content, "persona.goodbye.ko", "안녕히 가세요."))] == ["persona_name_missing persona persona.goodbye.ko"]
    slotted = edited(content, "persona.intro.ko", "나는 {nickname} 루미예요.")
    assert [str(p) for p in slot_problems(slotted)] == ["bad_slot persona persona.intro.ko"]  # a persona line names no child either
    assert slot_problems(edited(content, "persona.intro.en", "Hello, friends! I'm lumi.")) == []  # the name is found in any case


# --- the leak check over the pairs (phase, move), CUR-D22 ----------------------------------------------------------------------


def with_move(content: GroupPlanContent, move_id: str, ko: str, en: str, kind: MoveKind, phases: tuple[str, ...]) -> GroupPlanContent:
    source = content.assets[0].source
    new = (Asset(f"{move_id}.ko", AssetKind.TEXT, Usage.TEACHING, Language.KO, source, ko),
           Asset(f"{move_id}.en", AssetKind.TEXT, Usage.TEACHING, Language.EN, source, en))
    return replace(content, moves=(*content.moves, GroupMove(move_id, kind, new[0].asset_id, new[1].asset_id)), assets=(*content.assets, *new),
                   phases=tuple(replace(p, moves=(*p.moves, move_id)) if p.phase_id in phases else p for p in content.phases))


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_praise_move_that_says_the_word_blocks_where_the_item_is_still_concealed() -> None:  # the CTI of the group extension
    content = plan()
    word = content.items[1].leak_spec.lexeme  # concealed in 'call', revealed in 'pairs'
    praise = ("mv.praise.word", f"{word}! 정말 잘했어요!", f"Great! Everyone say {word}!", MoveKind.PRAISE_GROUP)
    assert group_leaks(with_move(content, *praise, ("pairs",))) == []  # harmless in the reveal phase
    assert group_leaks(with_move(content, *praise, ("pairs", "song"))) == []  # and in a later one
    found = group_leaks(with_move(content, *praise, ("pairs", "call")))
    assert [str(p) for p in found] == ["leak phase call move mv.praise.word"] * 2  # the Korean and the English text, in the phase that conceals it
    assert [str(p) for p in group_leaks(with_move(content, *praise, ("warmup",)))] == ["leak phase warmup move mv.praise.word"] * 2  # and before it


def test_a_move_of_an_earlier_phase_may_not_say_a_word_a_later_phase_conceals() -> None:
    content = plan()
    word = content.items[1].leak_spec.lexeme
    leaking = with_move(content, "mv.early", f"{word}를 말해요.", f"Say {word}.", MoveKind.PROMPT_ROOM, ("warmup",))
    assert {str(p) for p in group_leaks(leaking)} == {"leak phase warmup move mv.early"}


def test_a_hangul_transliteration_of_a_concealed_word_is_a_leak() -> None:  # CUR-D11
    content = plan()
    leaking = with_move(content, "mv.translit", "바나나를 봐요.", "Look at the picture.", MoveKind.PROMPT_ROOM, ("call",))
    assert not any(p.code == "leak" for p in group_leaks(plan("A")))
    banana_hidden = plan("A")  # in twin A the second word is apple: its transliteration is the one concealed in 'call'
    leaking = with_move(banana_hidden, "mv.translit", "애플을 봐요.", "Look at the picture.", MoveKind.PROMPT_ROOM, ("call",))
    assert [str(p) for p in group_leaks(leaking)] == ["leak phase call move mv.translit"]


def test_a_word_slot_stands_for_the_phases_items_and_is_refused_where_one_is_concealed() -> None:
    content = plan()
    assert group_leaks(content) == []  # `{word}` in 'call' stands for the first word, which that phase does not conceal
    call = next(p for p in content.phases if p.phase_id == "call")
    concealed = replace(content, phases=tuple(replace(p, items=(content.items[1].ref,)) if p is call else p for p in content.phases))
    assert {str(p) for p in group_leaks(concealed)} == {"word_slot_concealed phase call move mv.callresp.say"}
    no_item = replace(content, phases=tuple(replace(p, items=()) if p is call else p for p in content.phases))
    assert {str(p) for p in group_leaks(no_item)} == {"word_slot_without_item phase call move mv.callresp.say"}
    # an item that a LATER phase conceals is concealed in every earlier phase too
    late = replace(content, phases=tuple(replace(p, conceals=(content.items[0].ref,)) if p.phase_id == "song" else p for p in content.phases))
    assert any(p.code == "word_slot_concealed" and "phase call" in p.where for p in group_leaks(late))
    assert not any(p.code == "word_slot_concealed" and "phase close" in p.where for p in group_leaks(late))  # after the song it is revealed


def test_a_move_listed_in_several_phases_is_checked_in_each() -> None:
    content = plan()
    word = content.items[1].leak_spec.lexeme
    once = with_move(content, "mv.shared", f"{word}를 말해요.", f"Say {word}!", MoveKind.PROMPT_ROOM, ("pairs",))
    twice = replace(once, phases=tuple(replace(p, moves=(*p.moves, "mv.shared")) if p.phase_id == "warmup" else p for p in once.phases))
    assert group_leaks(once) == []  # harmless where the word is revealed
    assert {str(p) for p in group_leaks(twice)} == {"leak phase warmup move mv.shared"}  # but not in the phase before it: each pair is checked


def test_the_persona_lines_say_no_word_of_the_plan() -> None:
    content = plan()
    word = content.items[0].leak_spec.lexeme
    leaking = edited(content, "persona.intro.en", f"Hello, friends! I'm Lumi, I love {word}.")
    assert [str(p) for p in group_leaks(leaking)] == ["leak persona persona.intro.en"]


def test_a_move_that_is_not_in_the_catalog_is_skipped_by_the_leak_check_and_found_by_the_references() -> None:
    content = plan()
    ghost = replace(content, phases=tuple(replace(p, moves=(*p.moves, "mv.ghost")) if p.phase_id == "call" else p for p in content.phases))
    assert group_leaks(ghost) == [] and "unknown_move" in codes(group_completeness(ghost))


# --- references, the guide, the readability, the drafts -------------------------------------------------------------------------


def test_every_reference_resolves_to_an_asset_of_the_right_shape() -> None:
    content = plan()
    wrong_language = replace(content, assets=tuple(replace(a, language=Language.EN, content="Wait.") if a.asset_id == "mv.wait.ko" else a
                                                   for a in content.assets))
    assert "wrong_asset" in codes(group_completeness(wrong_language))
    missing = replace(content, assets=tuple(a for a in content.assets if a.asset_id != "mv.wait.en"))
    assert any(str(p) == "unknown_asset move mv.wait" for p in group_completeness(missing))
    persona_missing = replace(content, assets=tuple(a for a in content.assets if a.asset_id != "persona.intro.en"))
    assert any(str(p) == "unknown_asset persona persona.intro.en" for p in group_completeness(persona_missing))
    picture = Asset("pic-1", AssetKind.PICTURE, Usage.TEACHING, Language.EN, content.assets[0].source, "media/a.png")
    with_picture = replace(content, assets=(*content.assets, picture), phases=(replace(content.phases[0], attached=("pic-1",)), *content.phases[1:]))
    assert completeness(with_picture) == []
    assert "unknown_asset" in codes(group_completeness(replace(with_picture, assets=content.assets)))
    teacher_picture = replace(picture, usage=Usage.TEACHER)
    assert "wrong_asset" in codes(group_completeness(replace(with_picture, assets=(*content.assets, teacher_picture))))
    unknown_item = replace(content, phases=(replace(content.phases[0], items=(ItemRef("gw-ghost", 1),)), *content.phases[1:]))
    assert any(str(p) == "unknown_item phase warmup gw-ghost" for p in group_completeness(unknown_item))
    assert any(str(p) == "unknown_move ladder mv.ghost" for p in group_completeness(replace(content, ladder=("mv.ghost", *content.ladder[1:]))))


@pytest.mark.invariant("CUR-I2", "unit")
def test_a_group_plan_needs_a_teacher_guide_in_both_languages_with_usage_teacher() -> None:  # CUR-D24, mu-9's ground
    content = plan()
    assert [str(p) for p in group_completeness(replace(content, guide=None))] == ["no_guide plan"]
    as_teaching = replace(content, assets=tuple(replace(a, usage=Usage.TEACHING) if a.asset_id == "guide.ko" else a for a in content.assets))
    assert "wrong_asset" in codes(group_completeness(as_teaching))  # a guide that is spoken-usage is not a guide
    assert group_approval_texts(content) == [a for a in content.assets if a.usage is not Usage.TEACHER]
    assert not any(a.asset_id.startswith("guide") for a in group_approval_texts(content))  # the guide is never spoken: no verdict needed
    assert GuideRef("guide.ko", "guide.en").asset_ids() == ("guide.ko", "guide.en")


def test_the_guide_is_exempt_from_readability_and_may_name_the_persona() -> None:
    content = plan()
    guide = {a.asset_id: a.content for a in content.assets if a.usage is Usage.TEACHER}
    assert all(len(text.split()) > 24 for text in guide.values()) and "Lumi" in guide["guide.en"]
    assert completeness(content) == []


def test_every_spoken_text_is_readable() -> None:
    content = plan()
    for asset_id in ("mv.wait.en", "persona.intro.en", "mv.goodbye.ko"):
        long_text = "One two three four five six seven eight nine ten eleven twelve thirteen."
        broken = edited(content, asset_id, long_text if asset_id.endswith("en") else "하나 둘 셋 넷 다섯 여섯 일곱 여덟 아홉 열 열하나 열둘 열셋.")
        assert any(p.code == "unreadable" for p in group_completeness(broken)), asset_id


def test_a_draft_mark_names_an_asset_of_the_plan() -> None:
    content = plan()
    assert [str(p) for p in group_completeness(replace(content, drafts=content.drafts | {"ghost"}))] == ["unknown_draft_mark ghost"]


@pytest.mark.parametrize("name", sorted(GROUP_DEFECTS))
def test_each_defect_of_the_table_is_found_by_the_completeness_it_is_meant_for(name: str) -> None:
    code, _ = GROUP_DEFECTS[name]
    content, _ = defective("A", (name,))
    assert (completeness(content) != []) is (code == "incomplete")


# --- the group content, constructed ---------------------------------------------------------------------------------------------


def test_the_values_of_a_group_plan_are_validated() -> None:
    content = plan()
    with pytest.raises(ValueError, match="^a move has a kind$"):
        GroupMove("m", "PhaseIntro", "a", "b")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a rung is a positive integer$"):
        GroupMove("m", MoveKind.RE_ANCHOR, "a", "b", rung=0)
    with pytest.raises(ValueError, match="^an activity is one of the four kinds$"):
        GroupMove("m", MoveKind.RE_ANCHOR, "a", "b", activity="song")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a phase has a kind, a mode and a turn pattern$"):
        replace(content.phases[0], kind="Close")
    with pytest.raises(ValueError, match="^an activity is one of the four kinds$"):
        replace(content.phases[0], activity="song")
    with pytest.raises(ValueError, match="^a time box is a whole number of seconds$"):
        replace(content.phases[0], budget_s=1.5)
    with pytest.raises(ValueError, match="^a time box is a whole number of seconds$"):
        replace(content.phases[0], budget_s=True)
    with pytest.raises(ValueError, match="^a phase's items are item references$"):
        replace(content.phases[0], items=("x",))
    with pytest.raises(ValueError, match="^a move or asset id is a short identifier$"):
        replace(content.phases[0], script=("has space",))
    with pytest.raises(ValueError, match="^asset ids are unique within a plan$"):
        replace(content, assets=(*content.assets, content.assets[0]))
    with pytest.raises(ValueError, match="^item references are unique within a plan$"):
        replace(content, items=(*content.items, content.items[0]))
    with pytest.raises(ValueError, match="^a group plan has phases and moves$"):
        replace(content, phases=("x",))
    with pytest.raises(ValueError, match="^a group plan has items and assets$"):
        replace(content, items=("x",))
    with pytest.raises(ValueError, match="^a group plan has parameters and persona lines$"):
        replace(content, params=None)
    with pytest.raises(ValueError, match="^the guide is a GuideRef$"):
        replace(content, guide="guide")
    with pytest.raises(ValueError, match="^a group plan has an age band and a level$"):
        replace(content, age_band=None)
    with pytest.raises(ValueError, match="^a group plan has an age band and a level$"):
        replace(content, level=" ")
    with pytest.raises(ValueError, match="^draft marks name assets$"):
        replace(content, drafts=frozenset({1}))
    assert content.steps == () and content.move("mv.wait").kind is MoveKind.WAIT_CUE and content.move("nope") is None
    assert content.asset("mv.wait.ko").language is Language.KO and content.item(content.items[0].ref) is content.items[0]
    assert PersonaLines("a", "b", "c", "d").asset_ids() == ("a", "b", "c", "d")
    assert AgeBand(5, 7).contains(AgeBand(6, 6)) and content.age_band == AgeBand(5, 7)


# --- the published view -------------------------------------------------------------------------------------------------------


def test_the_published_view_carries_every_text_with_its_hash_and_verdict_and_the_marks() -> None:
    content = plan()
    verdicts = {a.text_hash: f"verdict-{a.asset_id}" for a in content.assets if a.text_hash}
    published = group_view(content, verdicts, plan_id="g-1", version=3)
    assert (published.plan_id, published.version, published.content_hash, published.course_id) == ("g-1", 3, content.hash, "course-seed")
    wait = published.move("mv.wait")
    assert wait.kind is MoveKind.WAIT_CUE and list(wait.texts) == ["ko", "en"]
    assert wait.texts["ko"].text == "천천히 해도 괜찮아요." and wait.texts["ko"].verdict_ref == "verdict-mv.wait.ko"
    assert wait.texts["en"].text_hash == next(a.text_hash for a in content.assets if a.asset_id == "mv.wait.en")
    assert published.move("nope") is None and published.drafts == content.drafts and published.safe_scripts == GROUP_SAFE_SCRIPT_IDS
    assert published.persona.name == {"ko": "루미", "en": "Lumi"} and published.persona.intro["en"].text == "Hello, friends! I'm Lumi."
    assert published.persona.goodbye["ko"].verdict_ref == "verdict-persona.goodbye.ko"
    assert published.guide.asset_ids == {"ko": "guide.ko", "en": "guide.en"} and set(published.guide.text_hashes) == {"ko", "en"}
    assert all(published.guide.text_hashes[lang] for lang in ("ko", "en"))
    assert [p.phase_id for p in published.phases] == ["warmup", "call", "pairs", "hands", "song", "close"]
    assert published.ladder == content.ladder and published.params == GroupPlanParams()


def test_the_published_view_before_pre_approval_has_empty_verdicts_and_a_plan_without_a_guide_has_an_empty_reference() -> None:
    content = plan()
    unverdicted = view(content)
    assert unverdicted.move("mv.wait").texts["ko"].verdict_ref == "" and unverdicted.persona.intro["ko"].verdict_ref == ""
    assert view(replace(content, guide=None)).guide.asset_ids == {} and view(replace(content, guide=None)).guide.text_hashes == {}


def test_a_moves_word_slot_names_the_leak_specs_of_the_items_of_the_phases_that_use_it() -> None:
    content = plan()
    say = view(content).move("mv.callresp.say")
    assert say.slots == frozenset({"word"}) and [spec.lexeme for spec in say.leak_specs] == ["banana"]  # only the 'call' phase uses it
    chant = view(content).move("mv.song.chant")
    assert [spec.lexeme for spec in chant.leak_specs] == ["apple", "banana"]  # in the order of the items' references
    assert view(content).move("mv.wait").leak_specs == () and view(content).move("mv.invite.try").slots == frozenset({"nickname"})
    assert view(content).move("mv.reanchor.hands").rung == 2 and view(content).move("mv.song.chant").activity is ActivityKind.SONG


def test_words_lists_every_item_the_plan_names_so_a_held_out_set_can_be_compared() -> None:
    published = view(plan("B"))
    assert [(r.item_id, r.version) for r in words(published)] == [("gw-brave", 1), ("gw-kind", 1)]
    odd = contract.PublishedGroupPlan(
        "g", 1, "h", "c", (contract.ItemRef("w-z", 1),), (contract.Phase(
            "p", PhaseKind.ACTIVITY, 1, PhaseMode.WHOLE, TurnPattern.ROOM_ONLY, None, (contract.ItemRef("w-a", 1),),
            (contract.ItemRef("w-b", 2),), (), (), "ko"),), (), (), GroupPlanParams(),
        contract.PersonaLines({}, {}, {}), contract.TeacherGuideRef({}, {}))
    assert [(r.item_id, r.version) for r in words(odd)] == [("w-a", 1), ("w-b", 2), ("w-z", 1)]  # sorted, a phase's items included


def test_a_plan_that_well_formed_is_called_on_by_011_without_the_domain() -> None:
    """`well_formed` takes the published type, so `011` can run it on what it read; it never raises, whatever the plan."""
    broken = contract.PublishedGroupPlan("g", 1, "h", "c", (), (), (), (), GroupPlanParams(), contract.PersonaLines({}, {}, {}),
                                         contract.TeacherGuideRef({}, {}), ())
    found = codes(well_formed(broken))
    assert {"phase_order", "close_count", "ladder_short", "ladder_end", "safe_scripts", "missing_move_kind"} <= found
