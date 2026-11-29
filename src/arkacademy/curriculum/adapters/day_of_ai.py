"""Anti-corruption layer to MIT Day of AI materials (specs/003-curriculum CUR-D9, CUR-Q5): later, and only as drafts.

Day of AI's materials are CC BY-NC-SA 4.0, which forbids commercial use without permission. They enter as draft assets
whose source says so: the licence is part of each asset's hash, so the publication check (`licence_gaps`) refuses a plan that
holds one until the owner has recorded a written agreement and its reference is put on the source (`agreement_ref`).
A partnership that is only potential is not a licence.
"""

from __future__ import annotations

from .ark_import import Draft, slug
from .content_files import ContentError

LICENCE = "CC-BY-NC-SA-4.0"


def item_document(record: object, where: str = "day_of_ai", agreement_ref: str | None = None) -> Draft:
    if not isinstance(record, dict):
        raise ContentError(where, "a Day of AI record is a mapping")
    activity, title, summary = record.get("activity_id"), record.get("title"), record.get("summary")
    for key, value in (("activity_id", activity), ("title", title), ("summary", summary)):
        if not isinstance(value, str) or not value.strip():
            raise ContentError(f"{where}.{key}", "is required text")
    source: dict[str, object] = {"provider": "mit-day-of-ai", "licence": LICENCE, "external_id": activity}
    if agreement_ref is not None:
        source["agreement_ref"] = agreement_ref
    document: dict[str, object] = {
        "item": f"w-{slug(title)}",  # type: ignore[arg-type]
        "version": 1,
        "word": title.lower(),  # type: ignore[union-attr]
        "level": "ark-unplaced",
        "age_band": [5, 5],
        "source": source,
        "explanation": summary,
    }
    return Draft(document, ("variants", "transliterations", "hint_seeds", "fallbacks", "story", "ask_open", "examples"))
