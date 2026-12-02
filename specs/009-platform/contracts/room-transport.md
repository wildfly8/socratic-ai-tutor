# Contract: the real-time room transport and its latency budget

**Owner**: `009-platform` · **Consumers**: `006-voice` (the room gateway implements it), `011-facilitation` · **Added**: 2026-12-02 (PLT-2026-12-02; PLT-D28, PLT-D29) · **Built 2026-12-02**: the port, `FakeRoomTransport`, the budget and its measurement; the numbers stay proposals until `007` EVL-Q11 (PLT-Q14); no real adapter (PLT-Q13)

Which conference platform Ark's classes run on is the owner's open question (analysis Q1; PLT-Q13). The port is the same whatever it is; the adapter is the anti-corruption layer (PLT-D15) with a
configuration hash, a processor entry (`004` FAM-D32 purpose `class-transport`) and a capability benchmark (`007` EVL-D27) before any real class.

```python
# as built: platform.application.room (the Protocols), platform.domain.room_transport (the types, the failures, the budget), platform.adapters.fake_room
class RoomTransport(Protocol):
    def join(self, room: RoomRef, role: Literal["facilitator"]) -> RoomConnection        # Lumi joins as one outbound voice; there is no other role
    # RoomConnection:
    def audio_tracks(self) -> AsyncIterator[TrackEvent]      # TrackPublished(participant, track, device_group), TrackEnded, ParticipantJoined, ParticipantLeft, ActiveSpeaker (a hint, never attribution)
    def read(self, track: TrackId) -> AsyncIterator[AudioFrame | TrackLost]               # an audio track of the room: the only thing that can be subscribed to; a track that is not audio, is gone or unknown gives a TrackLost and ends
    def speak(self, utterance: Speakable, room: RoomId) -> SpeakHandle | SpeakFailed      # the one outbound voice (one per room: a second is SpeakFailed("already_speaking")); the handle can be cut within the floor-yield bound
    def yield_floor(self, room: RoomId) -> None                                           # stops speaking at once (FAC-I3, VOX-I5)
    def leave(self) -> None
```

- **Audio only, structurally** (FAC-P3, VIS-P1): the port has **no method** that subscribes to or reads a video track and no option to; the adapter is configured so that the conference platform sends Lumi no
  video, a track of another kind is ignored at the edge and counted, and a test that calls the adapter with a video-bearing session proves no frame is received. An animated avatar is outbound video, never ingested
  (analysis Q5) and is not this port's business.
- **One outbound voice per room**; the participant list and the device groups (own device, or a shared microphone with its assigned children) come from the transport and from `011`'s roster, never from the audio.
- **A fake room** (`FakeRoomTransport`) is the reference implementation: scripted participants with tracks, a virtual clock, injected overlap, echo, a lost track and a lost console; `007`'s reference room harness
  and every test of `006` and `011` use it. No real adapter is written until the owner names the platform (PLT-Q13).
- A transport failure is a typed result (`RoomLost`, `TrackLost`, `SpeakFailed`, each with a code from a closed set), never an exception; `011` hands back to the teacher on `RoomLost` (FAC-P2, FAC-P4).
- **`Speakable`** (as built): the port takes anything with a `text_hash`; `001`'s `SpeakableUtterance` is one, so the platform imports nothing of `tutoring`. The adapter synthesizes the text it is handed by its owner and
  never logs it; the fake keeps the hash and the start time only. `join` raises `ValueError` for a role other than `"facilitator"` (a programming error, not a failure of the room).
- **Tests** (as built): `tests/contract/platform/test_room_transport.py` runs the contract on every adapter listed in `ADAPTERS` (the fake today; a real adapter joins that list and must pass it): the port has no
  method or option that reaches video; a recorded session holding video and data tracks delivers no frame (`video_frames_delivered == 0`) and counts what it ignored (`room.track_ignored`); one voice; the typed
  failures; overlap and echo are hints; a yield silences within 800 ms. `tests/unit/platform/test_room_meter.py` measures the budget on the fake's virtual clock.

## The latency budget (proposed; ratified with `007` EVL-Q11; built as `LatencyBudget` and `LatencyMeter`)

The end-to-end target is the time from a floor change that the domain decided (`FloorGranted(child)`) to the first audio of the invitation reaching a participant. The decision itself calls **no model** (FAC-I2:
the policy over the roster is deterministic); a pre-approved invitation needs no realization.

| Segment | Budget p95 | What |
|---|---|---|
| Floor decision (`ClassSession.decide`) | ≤ 50 ms | pure, in process |
| Invitation text | ≤ 100 ms pre-approved (a move of `003`) · ≤ 1.2 s model-worded | the gateway's route timeout is this segment's budget (PLT-D21 per-route timeouts) |
| Output guard | ≤ 150 ms deterministic checks · pre-approved text skips the classifier (SAF-D4) | the grounding and safety classifiers are used only for model-worded text |
| Synthesis, first audio chunk | ≤ 400 ms | `006` |
| Transport to the listener | ≤ 300 ms | the adapter's measured path |
| **End to end, pre-approved invitation** | **≤ 1.0 s** | the sum of the segments above (50 + 100 + 150 + 400 + 300 = 1000 ms: no slack, which `LatencyBudget` allows and refuses to exceed) |
| **End to end, model-worded invitation** | **≤ 2.5 s** | 50 + 1200 + 150 + 400 + 300 = 2100 ms: 400 ms of slack for the classifiers the table's guard row names |
| **Floor yield** (a teacher's voice onset to Lumi's silence) | **≤ 800 ms** | `speak` handle cut plus the outbound buffer, `006` VOX-I5 |

Every segment is a span with allow-listed attributes (ids, enums, milliseconds; PLT-P1), so the budget is measured and never inferred; the dashboards read the spans and no text. The 1:1 turn's budget
(`008` SC-OUT-8, 3.0 s) is unchanged. A segment over budget is a finding of the benchmark (`007` `group-floor`), not a silent degradation: the domain does not wait for a late invitation, it releases the turn
(FAC-I2: a missed turn is released and the next child is invited).

**As built.** `LatencyMeter` (`platform.application.room`) times an invitation as a span `room.invitation` holding one span per segment (`room.floor_decision`, `room.invitation_text`, `room.output_guard`, `room.synthesis`,
`room.transport`) and a floor yield as `room.floor_yield`; each is also an observation (`room.segment_ms`, `room.invitation_ms`, `room.floor_yield_ms`) and a bound exceeded is counted (`room.over_budget`); attributes are
`class_id`, `room_id`, the segment (`stage`) and the variant (`kind`), ids, enums and milliseconds only (PLT-P1). `evaluate` turns the samples into a `LatencyReport`: p95 per segment and variant, p95 end to end, p95 of
the floor yield and a `Finding` for each bound exceeded; `LatencyReport.as_dict()` is what `007`'s `group-floor` benchmark reads. `platform.adapters.room_harness.run_group_floor` plays invitations and yields on the fake room
with the script's segment durations; a real adapter is measured the same way from the spans of the real pipeline. `is_late` is the domain's rule that an invitation past its end-to-end bound is released, not waited for.
`class_invitation_route` builds the gateway route of a model-worded invitation, `facilitation.invite`, whose timeout is the text segment (1.2 s) and whose purpose is `class-model` (`004` FAM-D32); its default model
(`claude-haiku-5-5`) is a placeholder until the group benchmark chooses one.
