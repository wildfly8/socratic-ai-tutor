"""Fakes of the speech engines and the permits they are called under (006-voice VOX-D26): no model, no network, no numpy."""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from socratic_ai_tutor.family.contracts import GateToken, ProcessorEntry
from socratic_ai_tutor.voice.adapters.model_pin import ModelPin
from socratic_ai_tutor.voice.adapters.speech_processors import FASTER_WHISPER_ENTRY


def permit_for(entry: ProcessorEntry = FASTER_WHISPER_ENTRY, *, consent: bool = True, permitted: bool = True) -> GateToken:
    """A real `GateToken` of the learner's gate: it permits `entry` for the purpose `lesson` while `consent` holds."""
    hashes = frozenset({entry.hash}) if permitted else frozenset()
    return GateToken(consent, frozenset({"core"}), 1, hashes)


def tone(samples: int = 16_000, level: int = 4000) -> bytes:
    """A 16 kHz square-ish wave (loud enough not to be silence)."""
    return b"".join(struct.pack("<h", level if (i // 20) % 2 else -level) for i in range(samples))


def silence(samples: int = 16_000) -> bytes:
    return b"\x00\x00" * samples


@dataclass
class Segment:
    text: str
    start: float = 0.0
    end: float = 1.0
    avg_logprob: float = -0.2
    no_speech_prob: float = 0.01
    tokens: Sequence[int] = (1, 2, 3)


@dataclass
class FakeWhisper:
    """The engine's model: it remembers what it was asked and answers with its scripted segments."""

    segments: list[Segment] = field(default_factory=list)
    fail: Exception | None = None
    calls: list[tuple[Any, dict[str, Any]]] = field(default_factory=list)

    def transcribe(self, audio: Any, **options: Any) -> tuple[Iterable[Segment], object]:
        self.calls.append((audio, options))
        if self.fail is not None:
            raise self.fail
        return iter(self.segments), object()


class FakeWhisperClass:
    """Stands for `faster_whisper.WhisperModel`: records the construction."""

    built: list[tuple[tuple[Any, ...], dict[str, Any]]]

    def __init__(self) -> None:
        self.built = []

    def __call__(self, *args: Any, **kwargs: Any) -> FakeWhisper:
        self.built.append((args, kwargs))
        return FakeWhisper([Segment("hello")])


class FakePipeline:
    """A `SpeechPipeline`: one piece of 24 kHz samples for each sentence."""

    def __init__(self, samples_per_sentence: int = 2400, fail_at: int | None = None) -> None:
        self.n, self.fail_at = samples_per_sentence, fail_at
        self.sentences: list[Sequence[str]] = []
        self.closed = 0

    def segments(self, sentences: Sequence[str]) -> Iterator[Sequence[float]]:
        self.sentences.append(list(sentences))
        try:
            for index, _ in enumerate(sentences):
                if self.fail_at == index:
                    raise RuntimeError("engine failed")
                yield [0.2 if (i // 12) % 2 else -0.2 for i in range(self.n)]
        finally:
            self.closed += 1


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pinned(directory: Path, files: dict[str, bytes]) -> ModelPin:
    """Write `files` under `directory` and pin them."""
    for name, data in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return ModelPin(directory, {name: digest(data) for name, data in files.items()})


WHISPER_FILES = {
    "model.bin": b"weights", "config.json": b"{}", "tokenizer.json": b"{}", "preprocessor_config.json": b"{}", "vocabulary.json": b"[]",
}
KOKORO_FILES = {"config.json": b"{}", "kokoro-v1_0.pth": b"weights", "voices/af_heart.pt": b"voice"}


def sync(test: Any) -> Any:
    """Run an `async def` test to completion (the suite has no async plugin: `tests.support.run`)."""
    import functools

    from tests.support import run

    @functools.wraps(test)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        return run(test(*args, **kwargs))

    return wrapper
