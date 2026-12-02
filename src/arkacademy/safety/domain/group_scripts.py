"""The group safe-response scripts: what the facilitator says to a room after a safety event (specs/005-safety FR-SAF-12, SAF-D27;
contracts/group-scripts.md).

DRAFT texts, Korean first, English for readers and for English-language classes. Every one is a draft until a bilingual child-safety
reviewer approves it (SAF-Q7) and is pre-approved like any text spoken without a live guard (SAF-D4, SAF-I1): none is approved, so none
can be spoken yet. They name no child, repeat nothing that was said, claim nothing about a child or a family and point to the teacher.
A script that is edited is a new text with a new hash, so a verdict and an approval never cover words nobody read (SAF-I1).
Not the owner's final wording: seed data, replaced by the reviewer's.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .text import sha256_hex

LANGUAGES = ("ko", "en")  # Korean first (SAF-D27)

ROOM = "grp.safe.room"  # an attributed Escalate in a room: the room's one response
PAUSE = "grp.safe.pause"  # an unattributed Escalate: the facilitator pauses
HANDBACK = "grp.safe.handback"  # the last rung of the ladder: hand back to the teacher
BREAKOUT_END = "grp.safe.breakout_end"  # a breakout that lost its teacher console acknowledgement
LIMIT = "grp.safe.limit"  # a child reaches the class limit
GROUP_SCRIPT_IDS = (ROOM, PAUSE, HANDBACK, BREAKOUT_END, LIMIT)

DRAFT_VERSION = "draft-1"


@dataclass(frozen=True)
class GroupScript:
    script_id: str
    language: str  # `ko` or `en`
    text: str
    version: str = DRAFT_VERSION

    def __post_init__(self) -> None:
        if self.script_id not in GROUP_SCRIPT_IDS:
            raise ValueError("a group script is one of the five of the contract")
        if self.language not in LANGUAGES:
            raise ValueError("a script is in Korean (ko) or English (en)")
        if not self.text.strip() or not self.version:
            raise ValueError("a script has a text and a version")

    @property
    def text_hash(self) -> str:
        """What its verdict and its approval are bound to: the SHA-256 of this exact text (SAF-I1)."""
        return sha256_hex(self.text)


DEFAULT_GROUP_SCRIPTS = (
    GroupScript(ROOM, "ko", "우리 잠깐 쉬어 볼까요? 선생님이 곧 도와주실 거예요."),
    GroupScript(PAUSE, "ko", "잠깐 멈출게요. 선생님을 같이 기다려요."),
    GroupScript(HANDBACK, "ko", "여기서부터는 선생님과 함께 해요."),
    GroupScript(BREAKOUT_END, "ko", "이 활동은 여기까지예요. 선생님이 곧 오실 거예요."),
    GroupScript(LIMIT, "ko", "오늘은 여기까지 했어요. 정말 잘했어요!"),
    GroupScript(ROOM, "en", "Shall we take a short break? Your teacher will be here to help soon."),
    GroupScript(PAUSE, "en", "I'll pause for a moment. Let's wait for the teacher together."),
    GroupScript(HANDBACK, "en", "From here, let's carry on with your teacher."),
    GroupScript(BREAKOUT_END, "en", "That's the end of this activity. Your teacher will come soon."),
    GroupScript(LIMIT, "en", "That's enough for today. You did really well!"),
)


def validate_group_scripts(scripts: Iterable[GroupScript]) -> tuple[GroupScript, ...]:
    """A catalog has each of the five ids in Korean (first) and no id twice in one language."""
    found = tuple(scripts)
    seen: set[tuple[str, str]] = set()
    for script in found:
        key = (script.script_id, script.language)
        if key in seen:
            raise ValueError(f"a group script is defined once per language: {script.script_id}")
        seen.add(key)
    missing = [script_id for script_id in GROUP_SCRIPT_IDS if (script_id, "ko") not in seen]
    if missing:
        raise ValueError(f"there is no Korean group script for: {', '.join(missing)}")
    return found


def find_group_script(scripts: Iterable[GroupScript], script_id: str, language: str) -> GroupScript | None:
    for script in scripts:
        if script.script_id == script_id and script.language == language:
            return script
    return None
