# Contract: voice protocol

**Owner**: `006-voice` (co-owned with `001-tutoring` for the internal channel) · **Last amended**: 2026-11-28 (VOX-2026-11-28 b)

## Encoding (VOX-2026-11-28 b)

Control messages are JSON objects in WebSocket text frames, each with a `type` field; audio travels in binary frames
(16-bit little-endian PCM, 16 kHz, mono) in both directions. A text frame is at most 64 KiB and holds exactly one
object; strings are bounded (`text` at most 2000 characters, at most 50 `terms` of at most 100 characters, ids at most
100 characters); numbers are finite. A frame that does not decode, an unknown `type`, a missing or mistyped field or
a field over its bound is a protocol error: the tablet's connection is closed with reason `error`, and a message on the
internal channel is refused and counted, never echoed into a log. The decoders are total: every input yields a
message or a protocol error.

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

JSON shapes: `{"type":"hello","session_token":…,"connection_id":…}`; `{"type":"talk_button","state":"down"|"up"}`;
`{"type":"state","state":"listening"|"thinking"|"speaking"}`; `{"type":"display","picture_asset_id":…|null}`
(`null` clears); `{"type":"closed","reason":…}`. The first text frame of a connection is `hello`; audio before it is
dropped. The tablet's frames may be any whole number of 10 ms (320 bytes).

## Gateway ↔ tutoring service (authenticated internal WebSocket, one per session, `001` A6, VOX-D8)

| Direction | Message | Fields |
|---|---|---|
| gateway → tutoring | `connection_opened` | `session_id`, `connection_id` (the API commits `ResumeSession`; epoch returned) |
| tutoring → gateway | `opened` | `connection_id`, `epoch` (the answer to `connection_opened`; the gateway waits for it, by default 5 seconds, and closes the connection with reason `error` if it does not come) |
| gateway → tutoring | `transcript_final` | `session_id`, `connection_id`, `epoch`, `utterance_id`, `text` (redacted at the edge), `hypotheses [{text (redacted), confidence}]` (n-best, calibrated, VOX-D10), `asr_confidence` (of the top hypothesis), `languages_detected`, `at` |
| tutoring → gateway | `ack` | `utterance_id` (after `RecordResponse` committed or found applied) |
| tutoring → gateway | `speak` | `session_id`, `event_id`, `text`, `verdict {text_hash, policy_version, kind}` |
| tutoring → gateway | `keyterms` | `session_id`, `terms[]` (target, variants, Korean-transfer pronunciations, distractors of the open question) |
| tutoring → gateway | `fence` | `session_id`, `epoch` (connections with a smaller epoch close) |
| tutoring → gateway | `display` | `session_id`, `picture_asset_id` or `null` (forwarded to the tablet; FR-TUT-17) |
| gateway → tutoring | `connection_closed` | `session_id`, `connection_id`, `reason` (the API may commit `PauseSession(Disconnected)`) |

Routing (VOX-D15): `speak`, `keyterms` and `display` go to the session's open connection with the highest epoch; `fence`
to every connection of the session; `ack` to the connection that delivered the transcript (an unknown id is counted and
ignored). `connection_closed` is not sent for a fenced connection: the newer connection owns the
session. `transcript_final` is delivered at least once until acknowledged, with the same `utterance_id` and the
connection's epoch each time (VOX-I2); the gateway retries every second.

Speech credentials exist only in the gateway (`009-platform`); the tutoring service never calls a synthesis vendor.
