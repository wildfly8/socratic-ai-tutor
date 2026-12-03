# Contract: voice protocol

**Owner**: `006-voice` (co-owned with `001-tutoring` for the internal channel) · **Last amended**: 2026-12-03 (VOX-2026-12-03 b: the protocol for the Socratic AI Tutor: `text`, `stop` and `caption` added, `modality` on every contribution, `display` and `languages_detected` removed, the transport port; the rules are specified here and built by the code wave, T103; before: 2026-11-28, VOX-2026-11-28 d: the client's rules)

**Status**: the rules of 2026-11-28 are built; everything marked *(2026-12-03)* is specified and not built.

## Encoding (VOX-2026-11-28 b)

Control messages are JSON objects in WebSocket text frames, each with a `type` field; audio travels in binary frames
(16-bit little-endian PCM, 16 kHz, mono) in both directions. A text frame is at most 64 KiB and holds exactly one
object; strings are bounded (`text` at most 2000 characters, at most 50 `terms` of at most 100 characters, ids at most
100 characters); numbers are finite. A frame that does not decode, an unknown `type`, a missing or mistyped field or
a field over its bound is a protocol error: the client's connection is closed with reason `error`, and a message on the
internal channel is refused and counted, never echoed into a log. The decoders are total: every input yields a
message or a protocol error.

## Client ↔ gateway (WebSocket over TLS, the baseline; the platform adapter carries the same messages, VOX-D22)

| Direction | Message | Fields |
|---|---|---|
| client → gateway | `hello` | `session_token` (minted by the API at start or resume, short-lived), `connection_id` (UUIDv7) |
| client → gateway | `audio` | binary frames, 16 kHz mono PCM |
| client → gateway | `talk_button` | `down` or `up` (hold-to-talk fallback) |
| client → gateway | `text` *(2026-12-03)* | `text` (a typed message, at most 2000 characters), `pasted` (true if any of it was pasted; `001` reads a pasted message at band Low, `001` TUT-D7) |
| client → gateway | `stop` *(2026-12-03)* | none (the Stop control) |
| gateway → client | `state` | `listening`, `thinking`, `speaking` |
| gateway → client | `audio_out` | binary frames of the current synthesis stream |
| gateway → client | `caption` *(2026-12-03)* | `speaker` (`tutor` or `learner`), `id` (the event id of the tutor's utterance, or the `utteranceId` of the learner's contribution), `text` |
| gateway → client | `closed` | `reason`: `fenced`, `ended`, `error` |
| client → gateway | `settings` *(planned, VOX-Q18; not part of the contract until the owner answers)* | `end_silence_ms` (800 to 6000), the silence window of VOX-D23 |

JSON shapes: `{"type":"hello","session_token":…,"connection_id":…}`; `{"type":"talk_button","state":"down"|"up"}`;
`{"type":"text","text":…,"pasted":true|false}`; `{"type":"stop"}`; `{"type":"state","state":"listening"|"thinking"|"speaking"}`;
`{"type":"caption","speaker":"tutor"|"learner","id":…,"text":…}`; `{"type":"closed","reason":…}`. The first text frame of a connection is `hello`; audio, `text`, `stop`
and `talk_button` before it are dropped. The client's audio frames are a whole number of 10 ms (320 bytes), from one to a hundred of them (at most one second,
32 000 bytes); a frame that is empty, not a whole number of 10 ms or longer than that is a protocol error and the connection is
closed with reason `error` (the client never sends one). A `text` that is empty or only white space is a protocol error as well; the client does not send one.

The `display` message of the earlier design (a picture card) is **removed** *(2026-12-03)*: the product has no pictures.

**Captions** *(2026-12-03)*. A `caption` goes to the page that spoke and to no one else, and the gateway keeps nothing of it. The tutor's caption is the committed text of a speak message that
passed the hash check, sent when the message is accepted. The learner's caption is the text that the gateway delivers to `001` for that contribution, that is, **after the edge redaction**, so
that the learner sees what the tutor sees; it is sent when the contribution is finalized, spoken or typed. The page shows captions as the transcript option (FR-VOX-14) and keeps them in memory only (VOX-D18).

## Gateway ↔ tutoring service (authenticated internal WebSocket, one per session, `001` A6, VOX-D8)

| Direction | Message | Fields |
|---|---|---|
| gateway → tutoring | `connection_opened` | `session_id`, `connection_id` (the API commits `ResumeSession`; epoch returned) |
| tutoring → gateway | `opened` | `connection_id`, `epoch` (the answer to `connection_opened`; the gateway waits for it, by default 5 seconds, and closes the connection with reason `error` if it does not come) |
| gateway → tutoring | `transcript_final` | `session_id`, `connection_id`, `epoch`, `utterance_id`, `modality` (`voice`, `typed` or `control`) *(2026-12-03)*, `text` (redacted at the edge; empty for a control), for `voice`: `hypotheses [{text (redacted), confidence}]` (n-best, calibrated, VOX-D10) and `asr_confidence` (of the top hypothesis); for `typed`: `pasted` (band Low for `001`, TUT-D7); for `control`: `control` (`stop`); `at`. *(`languages_detected` is removed, 2026-12-03.)* |
| tutoring → gateway | `ack` | `utterance_id` (after `RecordResponse` committed or found applied) |
| tutoring → gateway | `speak` | `session_id`, `event_id`, `text`, `verdict {text_hash, policy_version, kind}` |
| tutoring → gateway | `keyterms` | `session_id`, `terms[]` (the open question's concept names and rubric terms, VOX-D4; no learner data) |
| tutoring → gateway | `fence` | `session_id`, `epoch` (connections with a smaller epoch close) |
| gateway → tutoring | `connection_closed` | `session_id`, `connection_id`, `reason` (the API may commit `PauseSession(Disconnected)`) |

Routing (VOX-D15): `speak` and `keyterms` go to the session's open connection with the highest epoch; `fence`
to every connection of the session; `ack` to the connection that delivered the contribution (an unknown id is counted and
ignored). `connection_closed` is not sent for a fenced connection: the newer connection owns the
session. `transcript_final` is delivered at least once until acknowledged, with the same `utterance_id` and the
connection's epoch each time (VOX-I2); the gateway retries every second. Every modality takes this path, so that a typed message and a Stop are applied once, exactly as a spoken
answer is (`001` derives its command ids from the `utterance_id`, TUT-D3).

A `typed` or `control` contribution that arrives while the tutor speaks stops the synthesis stream first (barge-in, VOX-I1), and then it is finalized.

Speech and platform credentials exist only in the gateway (`009-platform`); the tutoring service never calls a synthesis provider.

## The client's rules (VOX-2026-11-28 d, restated 2026-12-03)

What the talk screen (`web/`) does with this protocol, written down because building it found the contract silent on each.
The client's side of these rules is tested against the bytes that the Python codecs generate
(`tests/fixtures/voice/web_protocol.json`, built by `tests/integration/voice/web_protocol_fixtures.py`) and end to end in headless
Chromium (`tests/e2e/test_talk_screen.py`). The earlier text said *tablet*; the client is any browser (VOX-Q19).

| Subject | Rule | Gap it closes |
|---|---|---|
| Opening | One socket, to `/voice` of the origin that served the page and to no other address (once a platform adapter exists, the platform's origin is the one addition, VOX-D22). `hello` is its first text frame; the client sends no audio, no `text`, no `stop` and no `talk_button` before the gateway's first `state`, which is what opens the connection. | The first state's meaning for the client was not said. |
| Connection id | A new UUIDv7 for every connection, a reconnection's included (`001` derives the resume command's id from it, TUT-D3: reusing one would make the resume a no-op). | Not said. |
| Epoch | The client never sees the epoch (it travels between the gateway and `001`). Its only rule is that a connection closed with `fenced` stays closed. | Not said. |
| `closed` | `fenced`: final; the screen says the session continues in another window; no reconnection (a fenced window that came back would fence the other in turn). `ended`: final. `error`, and a close with no `closed` message at all (the network, a restart): the connection is lost. | What each reason means to the client. |
| Reconnection | A lost connection is retried after a delay of half to all of `min(10 s, 500 ms × 2ⁿ⁻¹)` before attempt n; attempts are counted since the last connection that reached its first `state`; after ten the client stops and asks the learner (VOX-Q8). These are settings of the client with safe defaults, not part of the wire. | Not said. |
| `closed: error` | It answers a malformed frame, an invalid or expired token and an unanswered open (`001` silent past `open_timeout`) alike, so the client cannot tell them apart; it retries as for a lost connection. | Causes that cannot be told apart. |
| Credential | `session_token` is held in memory, sent in `hello` and nowhere else, and never logged; how it reaches the client and how it is renewed are open (VOX-Q8). | Not said. |
| Audio, client to gateway | 16 kHz mono PCM16 little-endian, continuous while the session is live and the microphone is open (the gateway's detector needs the silences, and hears a barge-in in the stream), in frames of 20 ms (640 bytes). A float sample becomes PCM16 as: clamp to [-1, 1], scale by 32 768 below zero and by 32 767 above, round half up, NaN is silence. In typed mode the microphone is closed and no audio is sent. | The conversion rule, and the frame length chosen within the allowed sizes. |
| Audio, gateway to client (`audio_out`) | Frames of one byte or more, of any length, which may end in the middle of a sample (a provider's HTTP chunks do): the client joins them. A stream's frames all precede the next `state` message. They may arrive faster than real time; the client plays them in order on its own clock. | Frame sizes and pacing were not said. |
| What `listening` after `speaking` means | The gateway says `listening` when the stream has ended or has been stopped (barge-in, VOX-D5): the two look alike, and the client may still hold seconds of audio. The client tells them apart by its own hearing of the learner, by the button and by a typed message (VOX-D17). | The ambiguity of the end of a stream. Open improvement: the gateway paces `audio_out` at about real time with a lead of at most 250 ms, so that the two ends coincide (T041). |
| Barge-in | There is no message from the client for a spoken one: the gateway infers it from the audio that the client streams (the endpointer, VOX-D14) or from `talk_button` `down`, which starts an utterance whatever the detector says and so stops the tutor at once. A `text` or a `stop` stops the tutor at once as well. The client stops its own playback on the gateway's word, or at once on a press, a typed message or Stop. | What "saying so" is: the stream, the button, a typed message and Stop. Open: a client-side hint to shorten the 300 ms decision (T041, only if measurements ask for it). |
| Tail of a sentence | While the client still plays audio after the gateway has finished, the frames it sends are silence of the same length, so that the tutor's voice does not reach recognition (VOX-I1 at the client's edge, VOX-D17). | VOX-I1(b) is about the gateway's stream, not the client's buffer. |
| Silence window *(2026-12-03)* | The gateway ends an utterance after the silence window of VOX-D23 (provisional default 2000 ms), at once on `talk_button` `up`, or at 60 s. The client sends audio continuously and never decides the end itself. A thinking pause shorter than the window is part of the utterance. | The earlier text had a fixed window for children. |
| `text` and `stop` *(2026-12-03)* | The client sends `text` when the learner submits a typed message (one message, not keystrokes) and `stop` when the learner presses Stop; both are available in the live phases and, with the microphone refused, in `blocked`. The client shows the learner's own typed text at once and replaces it with the `caption` that comes back. | Typed input and Stop had no path. |
| `caption` *(2026-12-03)* | A `caption` for the tutor and one for the learner are shown in order by `id`; a caption with an unknown field is ignored and counted. The page keeps captions in memory for the session and nowhere else. | The transcript option had no path. |
| Unknown frames | A text frame from the gateway that is not a message of this contract, or a message with a field that does not decode, is ignored and counted, never quoted or echoed (forward compatibility: a newer gateway may say more). | Not said. |

## The transport port and the platform adapter *(2026-12-03, planned: VOX-D22, VOX-Q17)*

`ClientTransport` is the port; the WebSocket above is its baseline. A platform adapter carries the same messages (control messages on the platform's data channel, the audio on its audio tracks) and must keep what
the rest of this contract and the invariants depend on, which a contract test checks of every adapter (T106; assumption A4 of [invariants.md](../invariants.md)):

- one learner per connection: the room or socket is bound to one session by the product's token, the room holds the learner and the tutor only, and `text`, `stop` and `talk_button` come only from the learner's participant;
- the token is issued by the product's backend only after the learner's gate says yes (`004`), is audio-only (publish the microphone, subscribe to the tutor's audio; no camera, `010`'s tripwire) and is short-lived;
- the first message is the `hello` (or the room token's equivalent) and the epoch comes from `001`'s `opened`; fencing closes the room's connection; a fenced connection delivers nothing more;
- the platform's recording, egress and observability are off, and its own turn detection is advice only: it may extend a hold and never end an utterance before the silence window has passed (VOX-D23);
- the platform is a processor of the registry (FAM-P2): no audio reaches it before the registry entry and the disclosure exist (T037), and the page's policy gains exactly its origin and nothing else (VOX-D18).
