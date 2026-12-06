"""Learner personas (specs/007-evaluation FR-EVL-4, FR-EVL-19, EVL-D33, T104).

A persona is the card the learner simulator plays: who the adult learner is, how they behave, a few synthetic example lines that show
the manner (not words to copy) and, for the voice tier, the synthetic voice that speaks them: a profile of rate, accent and thinking
pauses. There is no language field: the learners are older learners in English (EVL-D13 is withdrawn). Nothing here is a real person
and no voice is a real person's: the voice profile is data for a synthesis partner (EVL-Q3, EVL-Q14).

`parse_persona` is a total decoder: it returns a `PersonaCard` or the typed errors of reading it, with paths from the schema's names
and positions, never the input's text.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .reader import Invalid, Reader, join
from .scenario import INTENTS

ID = r"[a-z][a-z0-9-]{0,40}"
ACCENTS = ("neutral", "variant-a", "variant-b")  # labels of the synthesis partner's voice sets; no real accent is assumed (EVL-Q14)
PAUSES = ("none", "short", "long")  # how long the voice hesitates between its clauses
# all below the default silence window of `006` VOX-D23 (2000 ms): one hesitating voice is one utterance
PAUSE_MS = {"none": 0, "short": 600, "long": 1600}
RATE_WPM = (90, 220)  # words per minute, the range a synthesis partner can render naturally
MAX_LINE = 160


@dataclass(frozen=True)
class PersonaLine:
    text: str
    intend: str | None  # the intention the line shows the manner of (an entry of `INTENTS`), when it shows one

    def __repr__(self) -> str:  # a persona's words stay out of logs
        return f"PersonaLine(chars={len(self.text)}, intend={self.intend})"


@dataclass(frozen=True)
class VoiceProfile:
    """The synthetic adult voice of a persona, as data (EVL-D33): the rate it speaks at, the accent label of the synthesis partner's voice
    set, and how long it hesitates between clauses (the thinking pauses of a thoughtful speaker; a `[pause Ns]` of a scenario's line is
    added to them)."""

    profile_id: str
    rate_wpm: int
    accent: str
    pauses: str

    @property
    def pause_ms(self) -> int:
        return PAUSE_MS[self.pauses]


@dataclass(frozen=True)
class PersonaCard:
    persona_id: str
    description: str
    behaviours: tuple[str, ...]
    lines: tuple[PersonaLine, ...]
    voice: VoiceProfile


def _read_line(reader: Reader, value: Any, path: str) -> PersonaLine | None:
    body = reader.obj(value, path, required=("text",), optional=("intend",))
    if body is None or "text" not in body:
        return None
    text = reader.text(body["text"], join(path, "text"), max_len=MAX_LINE)
    intend = reader.text(body["intend"], join(path, "intend"), choices=INTENTS) if "intend" in body else None
    if text is None or ("intend" in body and intend is None):
        return None
    return PersonaLine(text, intend)


def _read_voice(reader: Reader, value: Any, path: str) -> VoiceProfile | None:
    body = reader.obj(value, path, required=("profile", "rate_wpm", "accent", "pauses"))
    if body is None:
        return None
    profile_id = reader.text(body["profile"], join(path, "profile"), pattern=ID) if "profile" in body else None
    rate = (
        reader.integer(body["rate_wpm"], join(path, "rate_wpm"), minimum=RATE_WPM[0], maximum=RATE_WPM[1]) if "rate_wpm" in body else None
    )
    accent = reader.text(body["accent"], join(path, "accent"), choices=ACCENTS) if "accent" in body else None
    pauses = reader.text(body["pauses"], join(path, "pauses"), choices=PAUSES) if "pauses" in body else None
    if profile_id is None or rate is None or accent is None or pauses is None:
        return None
    return VoiceProfile(profile_id, rate, accent, pauses)


def parse_persona(data: Any) -> PersonaCard | Invalid:
    reader = Reader()
    body = reader.obj(data, "", required=("id", "description", "behaviours", "lines", "voice"))
    if body is None:
        return reader.invalid() or Invalid(())
    persona_id = reader.text(body["id"], "id", pattern=ID) if "id" in body else None
    description = reader.text(body["description"], "description", max_len=300) if "description" in body else None
    behaviours = [b for i, raw in enumerate((reader.items(body["behaviours"], "behaviours", min_items=1, max_items=8) or [])
                                            if "behaviours" in body else [])
                  if (b := reader.text(raw, join("behaviours", i), max_len=140)) is not None]
    lines = [x for i, raw in enumerate((reader.items(body["lines"], "lines", min_items=1, max_items=12) or []) if "lines" in body else [])
             if (x := _read_line(reader, raw, join("lines", i))) is not None]
    voice = _read_voice(reader, body["voice"], "voice") if "voice" in body else None
    if reader.errors or persona_id is None or description is None or voice is None:
        return reader.invalid() or Invalid(())
    return PersonaCard(persona_id, description, tuple(behaviours), tuple(lines), voice)
