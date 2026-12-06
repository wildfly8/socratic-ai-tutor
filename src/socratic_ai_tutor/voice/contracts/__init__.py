"""What the voice context offers other contexts: the only module other contexts may import from it (constitution, Dependency Rules).

The bounds of the silence window (006-voice VOX-D23): an utterance ends after `end_silence_ms` of silence following speech, a
window of `MIN_END_SILENCE_MS` to `MAX_END_SILENCE_MS` milliseconds that the gateway accepts and the screen may let the learner choose.
`001`'s configuration check (T162) reads `MAX_END_SILENCE_MS`: the tutoring service's silence timer must be longer than the largest
window, or the tutor would nudge a learner who is still thinking aloud. Plain integers, so that the check imports no code of the
gateway.
"""

from ..domain.endpointer import DEFAULT_END_SILENCE_MS, MAX_END_SILENCE_MS, MIN_END_SILENCE_MS

__all__ = ["DEFAULT_END_SILENCE_MS", "MAX_END_SILENCE_MS", "MIN_END_SILENCE_MS"]
