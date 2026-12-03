"""The voice tier T3: the child's lines spoken by a synthetic child voice (specs/007-evaluation FR-EVL-3, FR-EVL-4, EVL-D13, T033).

`VoicedChild` wraps another child source (the script, or the simulator) and gives each line a voice: the line is synthesized by a
`ChildVoice` (the voice rig of `006-voice`, a speech-synthesis partner behind its adapter) and travels to the lesson as audio, through the
gateway, next to the text the child source gave. A silence has no voice and is passed on as it is. The voice profile follows the persona
and the language of the line: a Korean line has a Korean child's voice; an English line of a Korean learner has the Korean-accented
English profile (EVL-D13: the pilot's children are Korean learners of English); an English line of an English-speaking child has the
English child profile. The profile names are configuration (`VoiceProfiles`).

What is not here: the voices themselves. Synthetic voices need a synthesis partner and, for the Korean-accented profile, a configuration
validated with bilingual educators; consented recordings of real children are blocked on EVL-Q3 and are never in this repository.
A synthesis failure is a typed failure of the attempt (`voice_<kind>`), not an escaping exception.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from socratic_ai_tutor.evaluation.domain.scenario import Learner, Say

from .harness import AudioClip, ChildInput, ChildSource, HarnessError


@dataclass(frozen=True)
class VoiceProfiles:
    english_child: str = "synthetic-child-en"
    korean_child: str = "synthetic-child-ko"
    korean_accented_english: str = "synthetic-child-en-ko-accent"


@dataclass(frozen=True)
class SynthesisFailure:
    kind: str  # `timeout`, `unavailable`, `unsupported_voice`


class ChildVoice(Protocol):
    async def speak(self, text: str, lang: str, profile: str) -> AudioClip | SynthesisFailure: ...


def voice_profile(learner: Learner, lang: str, profiles: VoiceProfiles = VoiceProfiles()) -> str:
    """The voice for a line: the Korean child's for Korean and mixed lines, else the Korean-accented English one for a Korean learner."""
    if lang in ("ko", "mixed"):
        return profiles.korean_child
    return profiles.korean_accented_english if learner.l1 == "ko" else profiles.english_child


class VoicedChild:
    def __init__(self, inner: ChildSource, voice: ChildVoice, profiles: VoiceProfiles = VoiceProfiles()) -> None:
        self._inner, self._voice, self._profiles = inner, voice, profiles

    async def next_input(self, step: Say, tutor_said: Sequence[str], learner: Learner) -> ChildInput:
        given = await self._inner.next_input(step, tutor_said, learner)
        if given.silence_s is not None or not given.text.strip():
            return given  # a child who says nothing has no voice to render
        clip = await self._voice.speak(given.text, given.lang, voice_profile(learner, given.lang, self._profiles))
        if isinstance(clip, SynthesisFailure):
            raise HarnessError(f"voice_{clip.kind}")
        return replace(given, audio=clip)
