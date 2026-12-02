# Contract: room protocol

**Owner**: `006-voice` (co-owned with `011-facilitation` for the runner's channel) · **Last amended**: 2026-12-02 (VOX-2026-12-02 b: built over fakes, codecs and ports as in `application/room_ports.py` and `application/room_protocol.py`; VOX-D30 to VOX-D34; before: VOX-2026-12-02, proposed; VOX-D22 to VOX-D29)

What a `RoomConnection` exchanges with the conference platform (the `RoomTransport` port) and with the facilitation runner (`RoomLink`, an
authenticated internal channel, VOX-D8's pattern). Encoding and bounds are those of [voice-protocol.md](./voice-protocol.md): JSON text
frames with a `type`, bounded strings, total decoders, a protocol error is counted and never echoed.

## RoomTransport (the anti-corruption layer to the conference platform; audio only, VOX-D29, FAC-P3)

```python
class RoomTransport(Protocol):
    def join(self, room: RoomRef, credential: RoomCredential) -> RoomSession: ...      # credential: audio-subscribe-only grants (009), minted per room
    def subscribe(self, track: TrackSubscription) -> None: ...                        # TrackSubscription exists only for an audio track whose kind the platform itself reports
    def unsubscribe(self, track_id: str) -> None: ...
    def publish_audio(self, stream_id: str, pcm: bytes) -> None: ...                  # Lumi's one outbound track, paced by the room connection
    def events(self) -> Iterator[TransportEvent]: ...   # ParticipantJoined/Left(identity), TrackPublished(track_id, kind, identity), TrackEnded, AudioFrame(track_id, pcm16 16 kHz, at)
class Diarizer(Protocol):                                                              # VOX-D27; configuration hash and typed failure; fallback all-unattributed
    def segment(self, track_id: str, pcm: bytes) -> DiarizedSegment | DiarizationFailure: ...   # clusters (anonymous ids) with confidences, overlap flag
class EchoReference(Protocol):                                                         # VOX-D26: scores from the exact PCM sent
    def score(self, segment: bytes, outbound: bytes, overlap: Interval) -> float: ...
class SecondVoiceCheck(Protocol):
    def probability(self, track_id: str, pcm: bytes) -> float: ...                     # another voice on an own-device track (VOX-D24)
```

There is no video frame handler and no video type in the transport: a `TrackPublished` of any kind but audio is ignored and counted (FAC-P3).

## RoomLink (runner ↔ room connection)

| Direction | Message | Fields |
|---|---|---|
| runner → gateway | `room_open` | `class_id`, `room_id`, `epoch`, `tau`, `roster [{participant, role, eligible, device?}]`, `yield_to_children`, parameters (lead, tail, bounds) |
| gateway → runner | `room_opened` | `room_connection_id`, `epoch` |
| runner → gateway | `subscriptions` | `roster [{participant, role, eligible, device?}]` (the exact roster; a track is subscribed iff its participant, or every child seated at its `device`, is an eligible child; a participant who is not eligible is unsubscribed; amended VOX-2026-12-02 b: the roster, not a list of ids, because a shared device's children come from `device`) |
| runner → gateway | `invite` | `room_id`, `track_id` (the shared device), `participant`, `from_ms`, `until_ms`: whom `011` invited to answer on that shared microphone, and the response window; the only thing that can anchor a binding (VOX-I4 S3; added VOX-2026-12-02 b) |
| gateway → runner | `speech_observed` | `room_id`, `utterance_id`, `attribution {known: {participant, source, confidence} \| unattributed: {reason}}`, `tau`, `kind` (`child`, `teacher`, `unknown`), `duration_ms`, `text` (redacted, `Known` only), `at`; at least once with the same id |
| gateway → runner | `floor_event` | `room_id`, `track_owner?`, `started` \| `ended` \| `overlap`, `at`; activity only, never text, echo excluded |
| runner → gateway | `speak` | `room_id`, `event_id`, `text`, `verdict {text_hash, policy_version, kind}`; the gateway checks the hash (VOX-I1 (c)) |
| gateway → runner | `speech_ended` | `room_id`, `event_id`, `outcome` (`completed`, `yielded`, `refused: teacher_speaking`) |
| runner → gateway | `yield` | `room_id`, `cause` (`teacher`, `child_spoke`, `eligibility`, `safety`, `crash`) |
| runner → gateway | `heartbeat` | `room_connection_id`, `epoch` (the deadman: no heartbeat for `R` seconds closes the room, FAC-P4 S-P4.5) |
| gateway → runner | `room_closed` | `room_connection_id`, `reason` (`fenced`, `ended`, `facilitator_lost`, `error`) |

Routing: `speech_observed` and `floor_event` go to the room's runner with the highest epoch; `fence` closes a smaller epoch. `speak`
and `yield` are applied to the room connection of that `room_id` only. A `speech_observed` is retried until acknowledged by the runner's
next command (its id is the command's cause, so a redelivery is a no-op, `011` FAC-P4 S-P4.3).

## As built (VOX-2026-12-02 b)

- Every message is a JSON object with a `type` (`speech_observed`, `floor_event`, as `room_protocol.py` encodes them); the decoders of the runner's commands (`room_open`, `subscriptions`, `speak`, `yield`, `invite`, `heartbeat`) are total, bound the strings (ids 100 characters, text 2000, a roster of at most 64) and never quote the frame. The `speak` command's `room_id` is the `SpeakMessage`'s session id.
- **Track naming**: a track is named by the platform's track id, except a shared device's track, which the room connection names by the device's identity (the roster's `device`), because `011` knows the device and not the platform's track id. Which kind a track is comes from the roster and the platform's tag: Lumi's identity is Lumi's own track, a teacher's identity a `Teacher` track, an identity that is some child's `device` a `Shared` track, any other an `Own` track of that identity.
- **Time**: every input that depends on time carries `at`, whole milliseconds on one monotonic clock; the state machine reads no clock.
- **Ports added to those above**: `RoomRecognizer.recognize(track_id, pcm16, holders)` (the real one asks the tokens of every holder before it sends a byte, `permits_all`; a track that may carry a non-permitting child or a guest is not sent: `None`), `RoomVoice.render(speech)` (the synthesized audio of verified speech, under the class-speech permit), `ClassAudioGate.transaction(child_ids)` (`004`'s class audio gate, one transaction with every holder's share lock in ascending id order; the fake stands in until `004` builds it).

## Rules

- The attribution is assigned once, at finalization (VOX-I4); the runner never sends one; a `Known` below `tau` is never sent.
- No text is sent for an unattributed utterance (FAC-I6 S5); a `Teacher` track yields `floor_event` only.
- The outbound audio is paced at about real time with a lead of at most 250 ms (VOX-I5 S3); chunks carry a `stream_id`, and a stale one is refused at the sink.
- The shapes of `Attribution` here and in `011`'s `class-events.md` are pinned by a contract test on both sides.
