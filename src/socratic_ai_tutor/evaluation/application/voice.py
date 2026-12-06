"""The voice tier T3: the learner's lines spoken by a synthetic adult voice (specs/007-evaluation FR-EVL-3, FR-EVL-19, EVL-D33, T033, T107).

`VoicedLearner` wraps another learner source (the script, or the simulator) and gives each line a voice: the line is rendered by a
`LearnerVoice` (the rig behind which `006-voice`'s gateway side plays it, a speech-synthesis partner behind its adapter) in the voice
profile of the learner's persona (rate, accent, thinking pauses: data of the persona card, EVL-D33) and travels to the lesson as audio, next
to the text the source gave. A silence has no voice and is passed on as it is.

A thinking pause is silence inside the utterance: a scripted line's `[pause Ns]` marks are kept as the rig's `segments`
(`utterance_segments`: a stretch of speech and the silence after it) while the tiers that read text read the line without them. The voice's
own hesitation (the profile's `pauses`) is added at the clause boundaries that have no pause of their own, and stays below the default
silence window of `006` VOX-D23 (2000 ms), so that a hesitating voice is one utterance and only a scripted pause can be longer than the
window.

`SyntheticVoice` is the rig this context ships: not speech but a deterministic signal with the timing of speech (a tone for each stretch of
words, silence for each pause), at the persona's rate, which a voice-activity detector and an endpointer can be tested on; the clip carries
where it speaks (`AudioClip.speech_ms`) as the ground truth of the learner's last word (`voice_frames`, `no_speech_before_window`). The
synthesis partner's voices replace it behind the same port (the partner is an open decision, EVL-Q3, EVL-Q14; a recording of a real person
is never here). A synthesis failure is a typed failure of the attempt (`voice_<kind>`), not an escaping exception.
"""

from __future__ import annotations

import math
import re
import sys
from array import array
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from socratic_ai_tutor.evaluation.domain.persona import PersonaCard, VoiceProfile
from socratic_ai_tutor.evaluation.domain.scenario import LearnerProfile, Say, utterance_segments

from .harness import AudioClip, HarnessError, LearnerInput, LearnerSource

SAMPLE_RATE = 16_000
AMPLITUDE = 9_000  # of 32767: a loud-enough tone for an energy detector, never clipping
PITCH_HZ = {"neutral": 160, "variant-a": 200, "variant-b": 120}  # the stand-in's tone for an accent label: it only tells the voices apart
CLAUSE_END = re.compile(r"[,;:.!?]$")  # a word that ends a clause: the voice hesitates after it, unless the line is over or a pause follows
Segments = Sequence[tuple[str, int]]


@dataclass(frozen=True)
class SynthesisFailure:
    kind: str  # `timeout`, `unavailable`, `unsupported_voice`


class LearnerVoice(Protocol):
    async def speak(self, segments: Segments, voice: VoiceProfile) -> AudioClip | SynthesisFailure:
        """Render a line, given as stretches of words and the whole seconds of silence after each, in the voice profile of the persona."""


def word_ms(voice: VoiceProfile) -> int:
    """How long one word takes at the profile's rate."""
    return round(60_000 / voice.rate_wpm)


def speech_spans(segments: Segments, voice: VoiceProfile) -> tuple[tuple[tuple[int, int], ...], int]:
    """Where a line is spoken (the start and end in ms of each stretch of speech) and how long the clip is: the words at the profile's rate,
    the voice's hesitation after a clause that has more words after it in its segment, and the line's own pauses after each segment."""
    spans: list[tuple[int, int]] = []
    now = 0
    for text, gap_s in segments:
        words = text.split()
        start = now
        for index, word in enumerate(words):
            now += word_ms(voice)
            if index < len(words) - 1 and voice.pause_ms and CLAUSE_END.search(word):
                spans.append((start, now))
                now += voice.pause_ms
                start = now
        spans.append((start, now))
        now += gap_s * 1000
    return tuple(spans), now


def render(segments: Segments, voice: VoiceProfile) -> AudioClip:
    """The deterministic stand-in clip of a line: a tone in each stretch of speech and silence between them, 16-bit mono at 16 kHz."""
    spans, total_ms = speech_spans(segments, voice)
    samples = array("h", bytes(2 * (total_ms * SAMPLE_RATE // 1000)))
    step = 2 * math.pi * PITCH_HZ[voice.accent] / SAMPLE_RATE
    for start_ms, end_ms in spans:
        first, last = start_ms * SAMPLE_RATE // 1000, min(end_ms * SAMPLE_RATE // 1000, len(samples))
        for n in range(first, last):
            samples[n] = round(AMPLITUDE * math.sin(step * n))
    if sys.byteorder == "big":
        samples.byteswap()
    return AudioClip(samples.tobytes(), SAMPLE_RATE, voice.profile_id, spans)


class SyntheticVoice:
    """The stand-in `LearnerVoice` of this context: no partner, no recording, the same clip for the same line and profile (EVL-P2)."""

    async def speak(self, segments: Segments, voice: VoiceProfile) -> AudioClip | SynthesisFailure:
        if not segments or any(not text.strip() for text, _ in segments):
            return SynthesisFailure("unsupported_voice")  # nothing to say is not a line
        return render(segments, voice)


class VoicedLearner:
    """A `LearnerSource` that gives the learner a voice (tier T3): the persona's synthetic adult voice, with the scripted line's thinking
    pauses."""

    def __init__(self, inner: LearnerSource, voice: LearnerVoice, personas: Mapping[str, PersonaCard]) -> None:
        self._inner, self._voice, self._personas = inner, voice, personas

    async def next_input(self, step: Say, tutor_said: Sequence[str], profile: LearnerProfile) -> LearnerInput:
        given = await self._inner.next_input(step, tutor_said, profile)
        if given.silence_s is not None or not given.text.strip():
            return given  # a learner who says nothing has no voice to render
        card = self._personas.get(profile.persona)
        if card is None:
            raise HarnessError("unknown_persona")
        # the script's own words keep their pauses; words a simulator made are one stretch
        # (the profile's hesitation is the only pause in them)
        segments = utterance_segments(step.text) if given.text == step.spoken else ((given.text, 0),)
        clip = await self._voice.speak(segments, card.voice)
        if isinstance(clip, SynthesisFailure):
            raise HarnessError(f"voice_{clip.kind}")
        return replace(given, audio=clip)
