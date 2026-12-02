"""Builders of group plans for the curriculum evidence (003-curriculum T061, CUR-2026-12-02): the draft seed plans over invented words, a table of defects that
each break exactly one thing of a group plan (so a test knows by construction whether a plan is publishable), and the evidence that goes with a plan.
No child data: the words and every text are synthetic drafts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from arkacademy.curriculum.contracts.group import MoveKind, PhaseMode
from arkacademy.curriculum.domain.content import Asset, AssetKind, Language, Usage
from arkacademy.curriculum.domain.group import GroupMove, GroupPlanContent
from arkacademy.curriculum.domain.group_seed import seed_group_plan
from arkacademy.curriculum.domain.plan import Approval, Preapproval
from tests.property.curriculum.builders import BILINGUAL, EDUCATOR, MIT, NOW, full_evidence

Evidence = tuple[frozenset[Approval], frozenset[Preapproval]]


def seed(twin: str = "A") -> GroupPlanContent:
    return seed_group_plan(twin)


def _asset_text(content: GroupPlanContent, asset_id: str, text: str) -> GroupPlanContent:
    return replace(content, assets=tuple(replace(a, content=text) if a.asset_id == asset_id else a for a in content.assets))


def _first_word(content: GroupPlanContent) -> str:
    return content.items[0].leak_spec.lexeme


def _second_word(content: GroupPlanContent) -> str:
    return content.items[1].leak_spec.lexeme


def _with_move(content: GroupPlanContent, move_id: str, ko: str, en: str, kind: MoveKind, phases: tuple[str, ...]) -> GroupPlanContent:
    """A new move with the given texts, listed among the moves of the named phases."""
    assets = (
        Asset(f"{move_id}.ko", AssetKind.TEXT, Usage.TEACHING, Language.KO, content.assets[0].source, ko),
        Asset(f"{move_id}.en", AssetKind.TEXT, Usage.TEACHING, Language.EN, content.assets[0].source, en),
    )
    changed = tuple(replace(p, moves=(*p.moves, move_id)) if p.phase_id in phases else p for p in content.phases)
    return replace(content, moves=(*content.moves, GroupMove(move_id, kind, f"{move_id}.ko", f"{move_id}.en")),
                   assets=(*content.assets, *assets), phases=changed, drafts=content.drafts | {a.asset_id for a in assets})


def _praise_says_word_in_a_concealing_phase(content: GroupPlanContent) -> GroupPlanContent:
    """The CTI of CUR-I2: a praise move that is harmless in the reveal phase ('pairs') is also listed in the elicitation phase ('call'), where the
    second word is still concealed, and says it. Every text passes its own check; only the pair (phase, move) fails."""
    word = _second_word(content)
    return _with_move(content, "mv.praise.word", f"{word}! 모두 정말 잘했어요!", f"Great! Everyone say {word}!", MoveKind.PRAISE_GROUP,
                      ("pairs", "call"))


def _word_slot_of_a_concealed_item(content: GroupPlanContent) -> GroupPlanContent:
    changed = tuple(replace(p, items=(content.items[1].ref,)) if p.phase_id == "call" else p for p in content.phases)
    return replace(content, phases=changed)  # `{word}` of the call-and-response now stands for the item that phase conceals


def _no_guide(content: GroupPlanContent) -> GroupPlanContent:
    return replace(content, guide=None)


def _ladder_without_hand_back(content: GroupPlanContent) -> GroupPlanContent:
    return replace(content, ladder=content.ladder[:-1])


def _nickname_in_praise(content: GroupPlanContent) -> GroupPlanContent:
    content = _asset_text(content, "mv.praise.group.ko", "{nickname}, 정말 잘했어요!")
    return _asset_text(content, "mv.praise.group.en", "{nickname}, you did really well!")


def _close_not_last(content: GroupPlanContent) -> GroupPlanContent:
    return replace(content, phases=(*content.phases[:-2], content.phases[-1], content.phases[-2]))


def _over_budget(content: GroupPlanContent) -> GroupPlanContent:
    return replace(content, phases=tuple(replace(p, budget_s=2000) if p.phase_id == "call" else p for p in content.phases))


def _persona_name_in_a_move(content: GroupPlanContent) -> GroupPlanContent:
    return _asset_text(content, "mv.wait.en", "Take your time, says Lumi.")


def _unreadable(content: GroupPlanContent) -> GroupPlanContent:
    return _asset_text(content, "mv.wait.en", "Take all of the time that you could possibly need to think about it today.")


def _missing_wait_cue(content: GroupPlanContent) -> GroupPlanContent:
    kept = tuple(m for m in content.moves if m.kind is not MoveKind.WAIT_CUE)
    phases = tuple(replace(p, moves=tuple(m for m in p.moves if m != "mv.wait"), script=tuple(m for m in p.script if m != "mv.wait"))
                   for p in content.phases)
    return replace(content, moves=kept, phases=phases)


def _pair_prompt_in_the_whole_room(content: GroupPlanContent) -> GroupPlanContent:
    return replace(content, phases=tuple(replace(p, mode=PhaseMode.WHOLE) if p.phase_id == "pairs" else p for p in content.phases))


def _missing_safe_script(content: GroupPlanContent) -> GroupPlanContent:
    return replace(content, safe_scripts=content.safe_scripts[:-1])


def _slot_mismatch(content: GroupPlanContent) -> GroupPlanContent:
    return _asset_text(content, "mv.callresp.say.en", "Everyone say it together!")


def _unlicensed(content: GroupPlanContent) -> GroupPlanContent:
    return replace(content, assets=tuple(replace(a, source=MIT) if a.asset_id == "mv.goodbye.en" else a for a in content.assets))


GROUP_DEFECTS: dict[str, tuple[str, Callable[[GroupPlanContent], GroupPlanContent]]] = {
    # name: (the rejection code a publication gets, the injection)
    "praise_says_a_concealed_word": ("incomplete", _praise_says_word_in_a_concealing_phase),
    "word_slot_of_a_concealed_item": ("incomplete", _word_slot_of_a_concealed_item),
    "no_guide": ("incomplete", _no_guide),
    "ladder_without_hand_back": ("incomplete", _ladder_without_hand_back),
    "nickname_in_praise": ("incomplete", _nickname_in_praise),
    "close_not_last": ("incomplete", _close_not_last),
    "over_budget": ("incomplete", _over_budget),
    "persona_name_in_a_move": ("incomplete", _persona_name_in_a_move),
    "unreadable": ("incomplete", _unreadable),
    "missing_wait_cue": ("incomplete", _missing_wait_cue),
    "pair_prompt_in_the_whole_room": ("incomplete", _pair_prompt_in_the_whole_room),
    "missing_safe_script": ("incomplete", _missing_safe_script),
    "slot_mismatch": ("incomplete", _slot_mismatch),
    "unlicensed": ("unlicensed", _unlicensed),
}


def _unapproved(content: GroupPlanContent, evidence: Evidence) -> Evidence:
    approvals, preapprovals = evidence
    target = content.assets[2]
    return frozenset(a for a in approvals if a.content_hash != target.content_hash), preapprovals


def _guide_unapproved(content: GroupPlanContent, evidence: Evidence) -> Evidence:
    approvals, preapprovals = evidence
    guide = content.asset(content.guide.ko) if content.guide is not None else content.assets[0]
    return frozenset(a for a in approvals if a.content_hash != guide.content_hash), preapprovals


def _no_preapproval(content: GroupPlanContent, evidence: Evidence) -> Evidence:
    approvals, preapprovals = evidence
    target = next(a for a in content.assets if a.kind is AssetKind.TEXT and a.usage is Usage.TEACHING)
    return approvals, frozenset(p for p in preapprovals if p.text_hash != target.text_hash)


def _korean_not_bilingual(content: GroupPlanContent, evidence: Evidence) -> Evidence:
    approvals, preapprovals = evidence
    korean = {a.content_hash for a in content.assets if a.language is Language.KO}
    return frozenset(replace(a, bilingual=False) if a.content_hash in korean else a for a in approvals), preapprovals


def _stale_approval(content: GroupPlanContent, evidence: Evidence) -> Evidence:
    approvals, preapprovals = evidence
    target = content.assets[2]
    stale = Approval(target.asset_id, "0" * 64, EDUCATOR, NOW)
    return frozenset({a for a in approvals if a.content_hash != target.content_hash} | {stale}), preapprovals


GROUP_EVIDENCE_DEFECTS: dict[str, Callable[[GroupPlanContent, Evidence], Evidence]] = {
    "unapproved": _unapproved,
    "guide_unapproved": _guide_unapproved,
    "no_preapproval": _no_preapproval,
    "korean_not_bilingual": _korean_not_bilingual,
    "stale_approval": _stale_approval,
}


def group_evidence(content: GroupPlanContent) -> Evidence:
    """An approval of every asset and every item's lexical data, and a pre-approval of every text (a teacher's guide needs none)."""
    return full_evidence(content)  # type: ignore[arg-type]


def defective(twin: str, content_defects: tuple[str, ...] = (), evidence_defects: tuple[str, ...] = ()) -> tuple[GroupPlanContent, Evidence]:
    """The seed plan of `twin` with the named defects injected, and evidence that approves exactly what is there except where an evidence defect
    takes something away."""
    content = seed(twin)
    for name in content_defects:
        content = GROUP_DEFECTS[name][1](content)
    evidence = group_evidence(content)
    for name in evidence_defects:
        evidence = GROUP_EVIDENCE_DEFECTS[name](content, evidence)
    return content, evidence


def group_approved_oracle(content: GroupPlanContent, approvals, preapprovals) -> bool:
    """`Approved(content)` from the spec's words: every asset's current hash has an educator approval, every spoken text a verdict for its text hash
    (a teacher's guide is never spoken), every Korean text and every item's Korean data a bilingual educator's approval."""
    for asset in content.assets:
        signed = [a for a in approvals if a.content_hash == asset.content_hash]
        if not signed:
            return False
        if asset.language is Language.KO and not any(a.bilingual for a in signed):
            return False
        if asset.kind is AssetKind.TEXT and asset.usage is not Usage.TEACHER and not any(p.text_hash == asset.text_hash for p in preapprovals):
            return False
    for item in content.items:
        signed = [a for a in approvals if a.content_hash == item.lexical_hash]
        if not signed or (item.has_korean_data and not any(a.bilingual for a in signed)):
            return False
    return True


def expected_group_code(content: GroupPlanContent, approvals, preapprovals, content_defects: tuple[str, ...]) -> str | None:
    """None when the plan is publishable, else the first failing predicate in the order complete, approved, licensed (known by construction)."""
    if any(GROUP_DEFECTS[name][0] == "incomplete" for name in content_defects):
        return "incomplete"
    if not group_approved_oracle(content, approvals, preapprovals):
        return "unapproved"
    if "unlicensed" in content_defects:
        return "unlicensed"
    return None


__all__ = ["BILINGUAL", "GROUP_DEFECTS", "GROUP_EVIDENCE_DEFECTS", "defective", "expected_group_code", "group_approved_oracle", "group_evidence", "seed"]
