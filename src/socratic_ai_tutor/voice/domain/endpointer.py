"""`Endpointer`: when has the learner started, and when has the learner finished (006-voice FR-VOX-2, VOX-D2, VOX-D7, VOX-D14, VOX-D23).

A pure state machine over chunks of audio that a voice activity detector has already labelled speech or not. It decides on silence
alone and never on the words. A Socratic tutor asks open questions and the learner thinks aloud, so an utterance ends only after a
long silence, the silence window `end_silence_ms` (2000 ms by default; adult dialogue systems use about 800), which is adjustable
between 800 and 6000 ms and applies from the next utterance; the hold-to-talk button starts and ends an utterance whatever the
detector says; and no utterance is longer than 60 seconds. While the tutor speaks, a longer stretch of speech is needed before it
counts as the learner (barge-in), so the tutor's own voice leaking through the microphone does not cut it off. The numbers are
provisional configuration (VOX-Q7, VOX-Q18); the three bounds of the window are constants that other contexts may read
(`voice.contracts`): the tutoring service's silence timer must be longer than `MAX_END_SILENCE_MS` (`001` T162).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

MIN_END_SILENCE_MS = 800  # the shortest silence window the gateway accepts
DEFAULT_END_SILENCE_MS = 2000  # provisional, VOX-Q18
MAX_END_SILENCE_MS = 6000  # the longest: the tutoring service's silence timer is longer than this, whatever the setting


def _is_milliseconds(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


@dataclass(frozen=True)
class EndpointerConfig:
    start_ms: int = 120  # consecutive speech before an utterance starts
    barge_in_start_ms: int = 300  # the same while the tutor speaks
    end_silence_ms: int = DEFAULT_END_SILENCE_MS  # silence that ends an utterance: the window of VOX-D23
    max_utterance_ms: int = 60_000  # no utterance is longer

    def __post_init__(self) -> None:
        for name in ("start_ms", "barge_in_start_ms", "end_silence_ms", "max_utterance_ms"):
            if not _is_milliseconds(getattr(self, name)):
                raise ValueError(f"{name} is a positive whole number of milliseconds")
        if self.barge_in_start_ms < self.start_ms:
            raise ValueError("barge_in_start_ms is at least start_ms")
        if not MIN_END_SILENCE_MS <= self.end_silence_ms <= MAX_END_SILENCE_MS:
            raise ValueError(f"end_silence_ms is from {MIN_END_SILENCE_MS} to {MAX_END_SILENCE_MS} milliseconds")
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
    button: bool = False  # the hold-to-talk button is held
    next_window_ms: int | None = None  # in speech: a window chosen meanwhile, which applies from the next utterance

    @property
    def end_silence_ms(self) -> int:
        """The silence window in force: that of the utterance under way, or of the next one when none is."""
        return self.config.end_silence_ms

    def set_window(self, ms: int) -> Endpointer:
        """Change the silence window (VOX-D23). An utterance under way ends by the window it began with; the change applies from the next.

        The bounds are the configuration's: a window outside 800 to 6000 ms, or not shorter than the longest utterance, raises
        `ValueError` and changes nothing.
        """
        chosen = replace(self.config, end_silence_ms=ms)  # validated here
        if self.in_speech:
            return replace(self, next_window_ms=chosen.end_silence_ms)
        return replace(self, config=chosen)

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
        """The learner presses and holds the talk button: an utterance starts, if none is under way, and stays open."""
        if self.button:
            return self, ()
        if self.in_speech:
            return replace(self, button=True), ()
        return replace(self, in_speech=True, candidate_ms=0, utterance_ms=0, silence_ms=0, button=True), (
            SpeechStarted(by_button=True),
        )

    def button_up(self) -> Step:
        """The learner lets go: the utterance ends at once."""
        if not self.button:
            return self, ()
        return self._idle(), (SpeechEnded("button", self.utterance_ms),)

    def _idle(self) -> Endpointer:
        """No utterance is under way: a window chosen meanwhile takes effect now, for the next one."""
        if self.next_window_ms is None:
            return Endpointer(self.config)
        return Endpointer(replace(self.config, end_silence_ms=self.next_window_ms))
