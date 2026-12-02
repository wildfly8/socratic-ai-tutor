"""From a plan version to the published language (contracts/curriculum-api.md): what `001-tutoring` and the others read.

Only published (or retired) versions are mapped: every text of one is approved and carries a `Preapproved` verdict, so a
`Fallback` always has its verdict reference.
"""

from __future__ import annotations

from ..contracts import group as published_group
from ..contracts import types as published
from ..domain.content import Asset
from ..domain.content import PlanParams as DomainParams
from ..domain.group import group_view
from ..domain.item import ItemRef, ItemVersion
from ..domain.plan import PlanContent, PlanVersion, Step, concealed


def item_ref(ref: ItemRef) -> published.ItemRef:
    return published.ItemRef(ref.item_id, ref.version)


def asset(value: Asset) -> published.Asset:
    source = value.source
    return published.Asset(
        value.asset_id, value.kind.value, value.usage.value, value.language.value,
        published.Source(source.provider, source.licence, source.agreement_ref, source.external_id),
        value.content, value.content_hash, value.tags,
    )


def _text(content: PlanContent, asset_id: str) -> str:
    return content.asset(asset_id).content  # type: ignore[union-attr]


def _fallback(version: PlanVersion, asset_id: str) -> published.Fallback:
    text = version.content.asset(asset_id)
    verdicts = {preapproval.text_hash: preapproval.verdict_ref for preapproval in version.preapprovals}
    return published.Fallback(text.content, text.text_hash, verdicts[text.text_hash])  # type: ignore[union-attr,index]


def params(value: DomainParams) -> published.PlanParams:
    return published.PlanParams(value.hint_levels, value.redirects, value.frustration_threshold, value.budget_s,
                                value.wrap_up_reserve_s, value.discard_gap_s, value.l1_support)


def item(version: PlanVersion, source: ItemVersion) -> published.PublishedItem:
    content = version.lesson
    pronunciation = source.pronunciation
    return published.PublishedItem(
        item_ref(source.ref), source.leak_spec, _text(content, source.explanation),
        tuple(_text(content, a) for a in source.examples), tuple(_text(content, a) for a in source.story_seeds),
        tuple(_text(content, a) for a in source.hint_seeds),
        published.Pronunciation(pronunciation.accepted, pronunciation.korean_transfer, pronunciation.tolerance,
                                pronunciation.wide_tolerance),
        asset(content.asset(source.picture)) if source.picture else None,  # type: ignore[arg-type]
        {move: _fallback(version, asset_id) for move, asset_id in source.fallbacks},
        (source.age_band.min_age, source.age_band.max_age), source.level, source.word_set,
    )


def _step(content: PlanContent, index: int, step: Step) -> published.PublishedStep:
    lines = None
    if step.l1 is not None:
        lines = published.L1Lines(*(None if line is None else _text(content, line)
                                    for line in (step.l1.instruction, step.l1.meaning_cue, step.l1.reexplain)))
    return published.PublishedStep(
        step.kind.value, item_ref(step.item) if step.item else None, tuple(item_ref(r) for r in concealed(content, index)),
        tuple(asset(content.asset(a)) for a in step.attached), lines,  # type: ignore[arg-type]
    )


def plan(version: PlanVersion) -> published.PublishedPlan:
    content = version.lesson
    return published.PublishedPlan(
        published.PlanRef(version.plan_id, version.version, version.content_hash),
        tuple(_step(content, index, step) for index, step in enumerate(content.steps)),
        {index: {move: _fallback(version, a) for move, a in step.fallbacks} for index, step in enumerate(content.steps)},
        {move: _fallback(version, a) for move, a in content.session_fallbacks},
        params(content.params), content.level, (content.age_band.min_age, content.age_band.max_age),
    )


def group_plan(version: PlanVersion) -> published_group.PublishedGroupPlan:
    """A published (or retired) group plan version in the published language: every text with its hash and its `Preapproved` verdict, the
    draft marks, the persona's lines and the guide's reference (CUR-D20 to CUR-D25). Never called for a version that is not frozen."""
    verdicts = {preapproval.text_hash: preapproval.verdict_ref for preapproval in version.preapprovals}
    return group_view(version.group, verdicts, plan_id=version.plan_id, version=version.version)
