# Fixtures of the model gateway

Answers of the Anthropic Messages API in the shape its documentation gives (`POST /v1/messages`, API version 2026-10-21), used by the
contract tests of `src/socratic_ai_tutor/platform/adapters/anthropic_http.py` and `src/socratic_ai_tutor/platform/domain/wire.py` (`009-platform` T012).

They are **not recordings of a live call**: no key and no network were used, and every word in them is synthetic (no real learner's words).
The live smoke test is `test_anthropic_live.py`, skipped unless `ANTHROPIC_LIVE=1`; a recording of the real API replaces these when one is made.

| File | What it shows |
|---|---|
| `anthropic_message_text.json` | a finished text with an (empty) thinking block, cache reads, `inference_geo: us` |
| `anthropic_message_structured.json` | a Haiku classifier's JSON answer |
| `anthropic_message_refusal.json` | `stop_reason: refusal` with an empty content |
| `anthropic_message_fallback.json` | an answer by the fallback model of a server-side refusal fallback, with cache creation |
| `anthropic_error_400.json`, `_429.json`, `_529.json` | the API's error bodies: only `error.type` is ever read |

`recordings/` holds recordings made by `RecordingModel` in the format of `domain/recording.py` (the model's text and numbers under the hash of the
request, no prompt): the replay tests read them, and a change of the request hash makes them fail, which is the signal to record again.
