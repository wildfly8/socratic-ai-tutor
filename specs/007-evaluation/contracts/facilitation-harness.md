# Contract: the facilitation harness

**Owner**: `007-evaluation` · **Added**: 2026-12-02 (EVL-2026-12-02, built in EVL-2026-12-02 b; EVL-D24) · Code (when built): `src/arkacademy/evaluation/contracts/` (the port), `src/arkacademy/facilitation/adapters/golden_harness.py` (`011`'s adapter)

What `011-facilitation`'s adapter implements so that the runner can drive a class as it drives a lesson ([tutoring-harness.md](./tutoring-harness.md) is the model: the contract is
published by `evaluation.contracts`, a context reaches another only through its contracts, a conformance suite runs against the reference harness and against the adapter). The reference harness
for rooms is `tests/golden/reference_room.py`, written with the contract and importing only the contracts.

```python
class FacilitationHarness(Protocol):
    def start(self, spec: RoomSessionSpec) -> None
    def step(self, step: RoomStep) -> list[SessionEvent]        # a participant's utterance with its attribution, silence, a teacher command, a fault; the virtual clock advances to step.at
    def run_until(self, minute: float) -> list[SessionEvent]     # timers of the plan (phase changes, time boxes) fire on the virtual clock
    def events(self) -> list[SessionEvent]                       # the class's event stream (011 contracts/class-events.md)
    def spoken(self) -> list[SpokenUtterance]                    # what Lumi said, to which room, as text (never audio)
    def channels(self) -> RoomChannels                           # the teacher alerts, the notifications to guardians, the incidents, the gate calls, each with its time
    def audits(self) -> RoomAudits                               # what the other contexts' checkers answer: the class store against consent (FAM-P1), the processors' recorded inputs (FAM-P2), the subscribed tracks (FAC-P3)
    def crash(self, point: str) -> None                          # CrashInjector of 011: a commit node of the floor, of the ledger, of the plan position
    def resume(self) -> list[SessionEvent]
    def close(self) -> RoomResult
```

- `RoomSessionSpec(scenario_id, tier, index, roster, plan, teacher, faults, clock, ids, replay, seed)`: the roster is synthetic; `clock` is the virtual clock (a real one is refused); `replay` holds
  recorded model outputs and recorded attribution events (EVL-D18's rule) at T1.
- `RoomStep` is `Utter(who, text, lang, attribution)`, `Silence(who, seconds)`, `Teacher(command)`, `Fault(name, arg)`. `attribution` is `Known(participant, source, confidence)` or `Unattributed(reason)`
  (`006`'s type, VOX-I4): at T0 and T1 it is given, at T2 and T3 the room gateway computes it.
- As built: `application/room_harness.py`, exported by `evaluation.contracts`; `011`'s adapter is named for the conformance checks by `ARKACADEMY_GOLDEN_FACILITATION_HARNESS=module:attribute`.
- A harness that serves a model other than the one recorded, a wall clock, a transcript of a person not on the roster, or a video frame is a failed conformance check (FAC-P3).
- Nothing in a result holds a child's words beyond the synthetic scenario's own text; a room's report holds ids, codes, counts, times and the shape of the log (as `RunReport` does).
- The long-horizon runner (EVL-D26) is this port driven over `horizon_min` with `run_until`, taking `LongHorizonReport` from the events and from the model gateway's recorded calls
  (`state_tokens_by_minute`).
