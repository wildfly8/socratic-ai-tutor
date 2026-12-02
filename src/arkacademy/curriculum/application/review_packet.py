"""The review packet: every text of a plan version with its hash, for the educator who approves it (CUR-D7, FR-CUR-3).

The educator reads and approves each text by the hash printed beside it (`arkacademy curriculum approve --asset <id> --hash
<sha256> --educator <id>`), so an approval can only ever be for the words that were read (invariants.md S1).
"""

from __future__ import annotations

from ..domain.content import AssetKind, Language
from ..domain.group import GroupPlanContent
from ..domain.plan import PlanVersion


def group_review_packet(version: PlanVersion) -> str:
    """The review packet of a group plan (CUR-D7, CUR-D21, CUR-D23, CUR-D24): its structure, every spoken text with its hash and its draft
    mark, the persona's lines and the teacher guide. A bilingual educator approves the Korean; the owner approves every draft (CUR-D25)."""
    content = version.content
    assert isinstance(content, GroupPlanContent)
    lines = [
        f"Review packet: group plan {version.plan_id} version {version.version} ({version.status.value})",
        f"Content hash: {content.hash}",
        f"Course {content.course_id}, ages {content.age_band.min_age} to {content.age_band.max_age}, level {content.level}; "
        f"every text marked draft below needs the owner's approval before a real class (CUR-D25)",
        "",
        "Phases (time box, mode, turn pattern, activity, moves)",
    ]
    for phase in content.phases:
        lines.append(f"- {phase.phase_id} {phase.kind.value} {phase.budget_s}s {phase.mode.value} {phase.turn_pattern.value} "
                     f"{phase.activity.value if phase.activity else '-'}; conceals: "
                     f"{', '.join(r.item_id for r in phase.conceals) or '-'}; script: {', '.join(phase.script)}")
    lines += ["", "Words (leak specs and pronunciations; a bilingual educator approves these)"]
    for item in content.items:
        spec = item.leak_spec
        forms = ", ".join(spec.transliterations) or "-"
        lines.append(f"- {item.lexical_id} {item.lexical_hash} word: {spec.lexeme}; Hangul forms: {forms}")
    lines += ["", "Texts (id, hash, language, usage, draft mark; the guide is never spoken)"]
    for asset in content.assets:
        needs = " [bilingual educator]" if asset.language is Language.KO else ""
        mark = " DRAFT" if asset.asset_id in content.drafts else ""
        lines.append(f"- {asset.asset_id} {asset.content_hash} {asset.language.value} {asset.usage.value}{mark}{needs}")
        lines.append(f"  {asset.content}" if asset.kind is AssetKind.TEXT else f"  (picture) {asset.content}")
    return "\n".join(lines) + "\n"


def review_packet(version: PlanVersion) -> str:
    if isinstance(version.content, GroupPlanContent):
        return group_review_packet(version)
    content = version.lesson
    lines = [
        f"Review packet: plan {version.plan_id} version {version.version} ({version.status.value})",
        f"Content hash: {content.hash}",
        f"Level {content.level}, ages {content.age_band.min_age} to {content.age_band.max_age}, "
        f"first-language support: {content.params.l1_support}",
        "",
        "Words (leak specs and pronunciations; a bilingual educator approves these)",
    ]
    for item in content.items:
        spec = item.leak_spec
        lines += [
            f"- {item.lexical_id} {item.lexical_hash}",
            f"  word: {spec.lexeme}; variants: {', '.join(spec.variants) or '-'}; "
            f"allowed phrases: {', '.join(spec.allow_patterns) or '-'}",
            f"  Hangul forms that count as saying it: {', '.join(spec.transliterations) or '-'}; "
            f"accepted pronunciations: {', '.join(item.pronunciation.accepted + item.pronunciation.korean_transfer) or '-'}",
        ]
    lines += ["", "Texts and pictures (id, hash, language, source and licence)"]
    for asset in content.assets:
        needs = " [bilingual educator]" if asset.language is Language.KO else ""
        lines.append(f"- {asset.asset_id} {asset.content_hash} {asset.language.value} {asset.usage.value} "
                     f"{asset.source.provider}/{asset.source.licence}{needs}")
        lines.append(f"  {asset.content}" if asset.kind is AssetKind.TEXT else f"  (picture) {asset.content}")
    return "\n".join(lines) + "\n"
