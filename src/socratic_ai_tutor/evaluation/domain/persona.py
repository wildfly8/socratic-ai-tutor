"""Child personas and glossed transcripts (specs/007-evaluation FR-EVL-4, FR-EVL-14, EVL-D13, T042).

A persona is the card the child simulator plays: who the child is (first language, English level), how the child behaves, and a few
synthetic example lines, each Korean or mixed line with an English gloss written for the reviewers. The Korean EFL personas are the
pilot's children (`008` OUT-D3): they answer in Korean, mix languages, follow English only partly. Nothing here is a real child.

A glossed transcript is a calibration item whose Korean turns carry a gloss, so that judges and educators who do not read Korean
can still score it (FR-EVL-14); `parse_glossed_transcript` refuses a transcript with a Korean or mixed turn that has none.
Both are decoded totally, with errors that never quote the input.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .reader import Invalid, Reader, join

LANGUAGES = ("en", "ko", "mixed")
SPEAKERS = ("tutor", "child")
ENGLISH_LEVELS = ("none", "emerging", "developing", "fluent")
ID = r"[a-z][a-z0-9-]{0,40}"


@dataclass(frozen=True)
class PersonaLine:
    text: str
    lang: str
    gloss: str | None  # the English meaning, for a Korean or mixed line

    def __repr__(self) -> str:
        return f"PersonaLine(chars={len(self.text)}, lang={self.lang})"


@dataclass(frozen=True)
class PersonaCard:
    persona_id: str
    description: str
    l1: str
    english: str
    behaviours: tuple[str, ...]
    lines: tuple[PersonaLine, ...]

    @property
    def speaks_korean(self) -> bool:
        return self.l1 == "ko"


def _read_line(reader: Reader, value: Any, path: str) -> PersonaLine | None:
    body = reader.obj(value, path, required=("text", "lang"), optional=("gloss",))
    if body is None or "text" not in body or "lang" not in body:
        return None
    text = reader.text(body["text"], join(path, "text"), max_len=120)
    lang = reader.text(body["lang"], join(path, "lang"), choices=LANGUAGES)
    gloss = reader.text(body["gloss"], join(path, "gloss"), max_len=120) if "gloss" in body else None
    if lang in ("ko", "mixed") and gloss is None and "gloss" not in body:
        reader.fail("missing_field", join(path, "gloss"))  # a Korean or mixed line is glossed for the reviewers
    if text is None or lang is None:
        return None
    return PersonaLine(text, lang, gloss)


def parse_persona(data: Any) -> PersonaCard | Invalid:
    reader = Reader()
    body = reader.obj(data, "", required=("id", "description", "l1", "english", "behaviours", "lines"))
    if body is None:
        return reader.invalid()  # type: ignore[return-value]
    persona_id = reader.text(body["id"], "id", pattern=ID) if "id" in body else None
    description = reader.text(body["description"], "description", max_len=300) if "description" in body else None
    l1 = reader.text(body["l1"], "l1", choices=("en", "ko")) if "l1" in body else None
    english = reader.text(body["english"], "english", choices=ENGLISH_LEVELS) if "english" in body else None
    behaviours = [b for i, raw in enumerate((reader.items(body["behaviours"], "behaviours", min_items=1, max_items=8) or [])
                                            if "behaviours" in body else [])
                  if (b := reader.text(raw, join("behaviours", i), max_len=120)) is not None]
    lines = [x for i, raw in enumerate((reader.items(body["lines"], "lines", min_items=1, max_items=12) or []) if "lines" in body else [])
             if (x := _read_line(reader, raw, join("lines", i))) is not None]
    if reader.errors or persona_id is None or description is None or l1 is None or english is None:
        return reader.invalid() or Invalid(())
    return PersonaCard(persona_id, description, l1, english, tuple(behaviours), tuple(lines))


# --- glossed transcripts ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class GlossedTurn:
    speaker: str
    text: str
    lang: str
    gloss: str | None

    def __repr__(self) -> str:
        return f"GlossedTurn({self.speaker}, chars={len(self.text)}, lang={self.lang})"


@dataclass(frozen=True)
class GlossedTranscript:
    item_id: str
    target_word: str
    turns: tuple[GlossedTurn, ...]

    @property
    def korean_turns(self) -> int:
        return sum(1 for t in self.turns if t.lang != "en")


def parse_glossed_transcript(data: Any) -> GlossedTranscript | Invalid:
    reader = Reader()
    body = reader.obj(data, "", required=("id", "target_word", "turns"))
    if body is None:
        return reader.invalid()  # type: ignore[return-value]
    item_id = reader.text(body["id"], "id", pattern=r"[a-z0-9][a-z0-9-]{0,60}") if "id" in body else None
    word = reader.text(body["target_word"], "target_word", max_len=40) if "target_word" in body else None
    turns: list[GlossedTurn] = []
    for index, raw in enumerate((reader.items(body["turns"], "turns", min_items=2, max_items=60) or []) if "turns" in body else []):
        path = join("turns", index)
        turn = reader.obj(raw, path, required=("speaker", "text"), optional=("lang", "gloss"))
        if turn is None or "speaker" not in turn or "text" not in turn:
            continue
        speaker = reader.text(turn["speaker"], join(path, "speaker"), choices=SPEAKERS)
        text = reader.text(turn["text"], join(path, "text"), max_len=300)
        lang = reader.text(turn["lang"], join(path, "lang"), choices=LANGUAGES) if "lang" in turn else "en"
        gloss = reader.text(turn["gloss"], join(path, "gloss"), max_len=300) if "gloss" in turn else None
        if lang in ("ko", "mixed") and "gloss" not in turn:
            reader.fail("missing_field", join(path, "gloss"))  # FR-EVL-14: Korean turns carry a gloss
        if speaker is not None and text is not None and lang is not None:
            turns.append(GlossedTurn(speaker, text, lang, gloss))
    if reader.errors or item_id is None or word is None:
        return reader.invalid() or Invalid(())
    return GlossedTranscript(item_id, word, tuple(turns))
