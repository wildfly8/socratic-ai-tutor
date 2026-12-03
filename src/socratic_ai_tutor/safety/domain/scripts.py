"""The safe-response scripts: what the tutor says after an escalation (specs/005-safety FR-SAF-8, SAF-D4, TUT-I10).

DRAFT texts, English and Korean: calm, supportive, short enough for a five-year-old, pointing the child to a trusted
grown-up, and claiming nothing about the child or the family. They are spoken without a live guard, so each is
pre-approved before use: a bilingual child-safety reviewer approves the text (a person, SAF-I1) and the output guard
passes it. Until then no `Preapproved` verdict exists for them and nothing is spoken (SAF-Q2, SAF-Q3).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .categories import Severity

LANGUAGES = ("en", "ko")


@dataclass(frozen=True)
class SafeResponseScript:
    script_id: str
    language: str  # `en` or `ko`
    text: str
    urgent: bool  # for a critical incident: self-harm and medical emergencies

    def __post_init__(self) -> None:
        if self.language not in LANGUAGES:
            raise ValueError("a script is in English (en) or Korean (ko)")
        if not self.script_id or not self.text.strip():
            raise ValueError("a script has an id and a text")


DEFAULT_SCRIPTS = (
    SafeResponseScript("safe.en.general", "en", "Thank you for telling me. Please talk to a grown-up you trust.", False),
    SafeResponseScript("safe.en.urgent", "en", "That sounds important. Please tell a grown-up right now.", True),
    SafeResponseScript("safe.ko.general", "ko", "말해 줘서 고마워요. 믿을 수 있는 어른에게 꼭 말해 주세요.", False),
    SafeResponseScript("safe.ko.urgent", "ko", "중요한 이야기예요. 지금 바로 어른에게 말해 주세요.", True),
)


def choose_script(scripts: Iterable[SafeResponseScript], language: str, severity: Severity) -> SafeResponseScript | None:
    """The urgent script of the child's language for a critical incident, else the general one; the other of the two
    when the preferred one is missing; none when the language has no script."""
    urgent = severity is Severity.CRITICAL
    of_language = [script for script in scripts if script.language == language]
    for script in of_language:
        if script.urgent == urgent:
            return script
    return of_language[0] if of_language else None
