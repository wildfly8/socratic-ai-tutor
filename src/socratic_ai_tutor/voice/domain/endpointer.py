"""`Endpointer`: when has the child started, and when has the child finished (006-voice FR-VOX-2, VOX-D2, VOX-D7, VOX-D14).

A pure state machine over chunks of audio that a voice activity detector has already labelled speech or not. Children
pause mid-sentence, so an utterance ends only after a long silence (1200 ms by default, against about 800 ms for adults);
while the tutor speaks, a longer stretch of speech is needed before it counts as the child (barge-in), so the tutor's own
voice leaking through the microphone does not cut it off; and the tap-to-talk button starts and ends an utterance
whatever the detector says. The numbers are provisional configuration, measured in the speech bake-off (VOX-Q7).
"""

from __future__ import annotations

from dataclasses import dataclass, replace


def _is_milliseconds(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


@dataclass(frozen=True)
class EndpointerConfig:
    start_ms: int = 120  # consecutive speech before an utterance starts
    barge_in_start_ms: int = 300  # the same while the tutor speaks
    end_silence_ms: int = 1200  # silence that ends an utterance
    max_utterance_ms: int = 60_000  # no utterance is longer

    def __post_init__(self) -> None:
        for name in ("start_ms", "barge_in_start_ms", "end_silence_ms", "max_utterance_ms"):
            if not _is_milliseconds(getattr(self, name)):
                raise ValueError(f"{name} is a positive whole number of milliseconds")
        if self.barge_in_start_ms < self.start_ms:
            raise ValueError("barge_in_start_ms is at least start_ms")
        if self.end_silence_ms >= self.max_utterance_ms:
            raise ValueError("end_silence_ms is shorter than max_utterance_ms")


@dataclass(frozen=True)
class SpeechStarted:
    by_button: bool


@dataclass(frozen=True)
class SpeechEnded:
    reason: str  # silence, button or max_length
    duration_ms: int


Event = SpeechStarted | SpeechEnded
Step = tuple["Endpointer", tuple[Event, ...]]


@dataclass(frozen=True)
class Endpointer:
    config: EndpointerConfig = EndpointerConfig()
    in_speech: bool = False
    candidate_ms: int = 0  # idle: consecutive speech heard so far
    utterance_ms: int = 0  # in speech: the utterance's length so far
    silence_ms: int = 0  # in speech: consecutive silence so far
    button: bool = False  # the tap-to-talk button is held

    def feed(self, ms: int, speech: bool, *, tutor_speaking: bool = False) -> Step:
        """One chunk of `ms` milliseconds, labelled by the detector."""
        if not _is_milliseconds(ms):
            raise ValueError("a chunk is a positive whole number of milliseconds")
        if not isinstance(speech, bool):
            raise ValueError("speech is a boolean")
        if self.in_speech:
            return self._continue(ms, speech)
        if not speech:
            return replace(self, candidate_ms=0), ()
        heard = self.candidate_ms + ms
        threshold = self.config.barge_in_start_ms if tutor_speaking else self.config.start_ms
        if heard >= threshold:
            return replace(self, in_speech=True, candidate_ms=0, utterance_ms=heard, silence_ms=0), (
                SpeechStarted(by_button=False),
            )
        return replace(self, candidate_ms=heard), ()

    def _continue(self, ms: int, speech: bool) -> Step:
        length = self.utterance_ms + ms
        quiet = 0 if speech else self.silence_ms + ms
        if not self.button and quiet >= self.config.end_silence_ms:
            return self._idle(), (SpeechEnded("silence", length),)
        if length >= self.config.max_utterance_ms:
            return self._idle(), (SpeechEnded("max_length", length),)  # a held button is spent too
        return replace(self, utterance_ms=length, silence_ms=quiet), ()

    def button_down(self) -> Step:
        """The child presses and holds the talk button: an utterance starts, if none is under way, and stays open."""
        if self.button:
            return self, ()
        if self.in_speech:
            return replace(self, button=True), ()
        return replace(self, in_speech=True, candidate_ms=0, utterance_ms=0, silence_ms=0, button=True), (
            SpeechStarted(by_button=True),
        )

    def button_up(self) -> Step:
        """The child lets go: the utterance ends at once."""
        if not self.button:
            return self, ()
        return self._idle(), (SpeechEnded("button", self.utterance_ms),)

    def _idle(self) -> Endpointer:
        return Endpointer(self.config)
