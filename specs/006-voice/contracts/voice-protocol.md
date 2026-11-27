# Contract: voice protocol

**Owner**: `006-voice` (co-owned with `001-tutoring` for the internal channel) · **Last amended**: 2026-11-27 (VOX-2026-11-27 b)

## Tablet ↔ gateway (WebSocket over TLS)

| Direction | Message | Fields |
|---|---|---|
| tablet → gateway | `hello` | `session_token` (minted by the API at start or resume, short-lived), `connection_id` (UUIDv7) |
| tablet → gateway | `audio` | binary frames, 16 kHz mono PCM |
| tablet → gateway | `talk_button` | `down` or `up` (tap-to-talk fallback) |
| gateway → tablet | `state` | `listening`, `thinking`, `speaking` |
| gateway → tablet | `audio_out` | binary frames of the current synthesis stream |
| gateway → tablet | `display` | `{picture_asset_id}` or `clear` (from `001`, FR-TUT-17) |
| gateway → tablet | `closed` | `reason`: `fenced`, `ended`, `error` |

## Gateway ↔ tutoring service (authenticated internal WebSocket, `001` A6)

| Direction | Message | Fields |
|---|---|---|
| gateway → tutoring | `connection_opened` | `session_id`, `connection_id` (the API commits `ResumeSession`; epoch returned) |
| gateway → tutoring | `transcript_final` | `session_id`, `connection_id`, `epoch`, `utterance_id`, `text` (redacted at the edge), `hypotheses [{text (redacted), confidence}]` (n-best, calibrated, VOX-D10), `asr_confidence` (of the top hypothesis), `languages_detected`, `at` |
| tutoring → gateway | `ack` | `utterance_id` (after `RecordResponse` committed or found applied) |
| tutoring → gateway | `speak` | `session_id`, `event_id`, `text`, `verdict {text_hash, policy_version, kind}` |
| tutoring → gateway | `keyterms` | `session_id`, `terms[]` (target, variants, Korean-transfer pronunciations, distractors of the open question) |
| tutoring → gateway | `fence` | `session_id`, `epoch` (connections with a smaller epoch close) |
| gateway → tutoring | `connection_closed` | `session_id`, `connection_id`, `reason` (the API may commit `PauseSession(Disconnected)`) |

Speech credentials exist only in the gateway (`009-platform`); the tutoring service never calls a synthesis vendor.
