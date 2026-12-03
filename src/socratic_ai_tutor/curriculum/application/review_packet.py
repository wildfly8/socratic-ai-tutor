"""The review packet: every text of a plan version with its hash, for the educator who approves it (CUR-D7, FR-CUR-3).

The educator reads and approves each text by the hash printed beside it (`socratic_ai_tutor curriculum approve --asset <id> --hash
<sha256> --educator <id>`), so an approval can only ever be for the words that were read (invariants.md S1).
"""

from __future__ import annotations

from ..domain.content import AssetKind, Language
from ..domain.plan import PlanVersion


def review_packet(version: PlanVersion) -> str:
    content = version.content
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
