"""Anti-corruption layer to Ark Academy's lesson materials (specs/003-curriculum contracts/curriculum-api.md, FR-CUR-6, CUR-D4).

Ark Academy's real format and licence are not known yet (CUR-Q1): this maps the record the spec describes (a word, its
definition, example sentences and a story) with Ark's own lesson id. The record's field names below are an assumption
made from the spec, checked by tests against invented fixtures, and are the only place to change when the real export is
seen. The result is a *draft item document* in this context's authoring format: its source is `ark` with the licence the
product's licence table admits (`ark-proprietary`), and what Ark's material does not hold (inflections, Hangul forms, hint
seeds, fallbacks) is listed in `missing` for the educators to write. Nothing in Ark's model crosses further, and nothing is
published without review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .content_files import ContentError

LICENCE = "ark-proprietary"  # to be confirmed with Ark Academy (CUR-Q1)
WRITTEN_BY_EDUCATORS = ("variants", "transliterations", "hint_seeds", "fallbacks", "story", "ask_open")


@dataclass(frozen=True)
class Draft:
    document: dict[str, object]  # an item file of the authoring format
    missing: tuple[str, ...]  # what the educators still have to write


def slug(word: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", word.lower()).strip("-")


def _text(record: dict[str, object], key: str, where: str, required: bool = True) -> str | None:
    value = record.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ContentError(f"{where}.{key}", "is required text" if required else "is text")
    return value


def item_document(record: object, where: str = "ark") -> Draft:
    if not isinstance(record, dict):
        raise ContentError(where, "an Ark Academy record is a mapping")
    lesson = _text(record, "ark_lesson_id", where)
    word = _text(record, "word", where)
    age = record.get("age", 5)
    if isinstance(age, bool) or not isinstance(age, int):
        raise ContentError(f"{where}.age", "is an age in years")
    sentences = record.get("sentences", [])
    if not isinstance(sentences, list) or not all(isinstance(s, str) for s in sentences):
        raise ContentError(f"{where}.sentences", "is a list of texts")
    document: dict[str, object] = {
        "item": f"w-{slug(word)}",  # type: ignore[arg-type]
        "version": 1,
        "word": word.lower(),  # type: ignore[union-attr]
        "level": f"ark-{_text(record, 'level', where, required=False) or 'unplaced'}",
        "age_band": [age, age],
        "source": {"provider": "ark", "licence": LICENCE, "external_id": lesson},
        "explanation": _text(record, "definition", where),
        "examples": list(sentences),
    }
    story = _text(record, "story", where, required=False)
    if story:
        document["story_seeds"] = [story]
    picture = _text(record, "picture", where, required=False)
    if picture:
        document["picture"] = picture
    gloss = _text(record, "korean_gloss", where, required=False)
    if gloss:
        document["korean"] = {"meaning_cue": gloss}
    missing = tuple(name for name in WRITTEN_BY_EDUCATORS if name not in document and not (name == "story" and story))
    return Draft(document, missing)
