# Contract: voice protocol

**Owner**: `006-voice` (co-owned with `001-tutoring` for the internal channel) · **Last amended**: 2026-11-28 (VOX-2026-11-28 d: the tablet's rules)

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
dropped. The tablet's frames are a whole number of 10 ms (320 bytes), from one to a hundred of them (at most one second,
32 000 bytes); a frame that is empty, not a whole number of 10 ms or longer than that is a protocol error and the connection is
closed with reason `error` (the tablet never sends one).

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

## The tablet's rules (VOX-2026-11-28 d)

What the talk screen (`web/`) does with this protocol, written down because building it found the contract silent on each.
The tablet's side of these rules is tested against the bytes that the Python codecs generate
(`tests/fixtures/voice/web_protocol.json`, built by `tests/integration/voice/web_protocol_fixtures.py`) and end to end in headless
Chromium (`tests/e2e/test_talk_screen.py`).

| Subject | Rule | Gap it closes |
|---|---|---|
| Opening | One socket, to `/voice` of the origin that served the page and to no other address. `hello` is its first text frame; the tablet sends no audio, and no `talk_button`, before the gateway's first `state`, which is what opens the connection. | The first state's meaning for the tablet was not said. |
| Connection id | A new UUIDv7 for every connection, a reconnection's included (`001` derives the resume command's id from it, TUT-D3: reusing one would make the resume a no-op). | Not said. |
| Epoch | The tablet never sees the epoch (it travels between the gateway and `001`). Its only rule is that a connection closed with `fenced` stays closed. | Not said. |
| `closed` | `fenced`: final; the screen says the lesson continues on another tablet; no reconnection (a fenced tablet that came back would fence the other in turn). `ended`: final. `error`, and a close with no `closed` message at all (the network, a restart): the connection is lost. | What each reason means to the tablet. |
| Reconnection | A lost connection is retried after a delay of half to all of `min(10 s, 500 ms × 2ⁿ⁻¹)` before attempt n; attempts are counted since the last connection that reached its first `state`; after ten the tablet stops and asks a grown-up (VOX-Q8). These are settings of the client with safe defaults, not part of the wire. | Not said. |
| `closed: error` | It answers a malformed frame, an invalid or expired token and an unanswered open (`001` silent past `open_timeout`) alike, so the tablet cannot tell them apart; it retries as for a lost connection. | Causes that cannot be told apart. |
| Credential | `session_token` is held in memory, sent in `hello` and nowhere else, and never logged; how it reaches the tablet and how it is renewed are open (VOX-Q8). | Not said. |
| Audio, tablet to gateway | 16 kHz mono PCM16 little-endian, continuous while the lesson is live (the gateway's detector needs the silences, and hears a barge-in in the stream), in frames of 20 ms (640 bytes). A float sample becomes PCM16 as: clamp to [-1, 1], scale by 32 768 below zero and by 32 767 above, round half up, NaN is silence. | The conversion rule, and the frame length chosen within the allowed sizes. |
| Audio, gateway to tablet (`audio_out`) | Frames of one byte or more, of any length, which may end in the middle of a sample (a vendor's HTTP chunks do): the tablet joins them. A stream's frames all precede the next `state` message. They may arrive faster than real time; the tablet plays them in order on its own clock. | Frame sizes and pacing were not said. |
| What `listening` after `speaking` means | The gateway says `listening` when the stream has ended or has been stopped (barge-in, VOX-D5): the two look alike, and the tablet may still hold seconds of audio. The tablet tells them apart by its own hearing of the child and by the button (VOX-D17). | The ambiguity of the end of a stream. Open improvement: the gateway paces `audio_out` at about real time with a lead of at most 250 ms, so that the two ends coincide (T041). |
| Barge-in | There is no message from the tablet for it: the gateway infers it from the audio that the tablet streams (the endpointer, VOX-D14) or from `talk_button` `down`, which starts an utterance whatever the detector says and so stops the tutor at once. The tablet stops its own playback on the gateway's word, or at once on a press. | What "saying so" is: the stream and the button. Open: a tablet-side hint to shorten the 300 ms decision (T041, only if measurements on tablets ask for it). |
| Tail of a sentence | While the tablet still plays audio after the gateway has finished, the frames it sends are silence of the same length, so that the tutor's voice does not reach recognition (VOX-I1 at the tablet's edge, VOX-D17). | VOX-I1(b) is about the gateway's stream, not the tablet's buffer. |
| `display` | `picture_asset_id` is an asset id with no address: the tablet fetches `/pictures/<id>` from its own origin (VOX-Q9) and shows it with no caption (FR-TUT-17); `null` clears it; an id that names a folder (`.`, `..`) is not fetched. | No address for the picture. |
| Unknown frames | A text frame from the gateway that is not a message of this contract, or a message with a field that does not decode, is ignored and counted, never quoted or echoed (forward compatibility: a newer gateway may say more). | Not said. |
