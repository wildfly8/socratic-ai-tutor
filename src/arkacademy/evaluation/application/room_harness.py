"""The facilitation harness port: what the runner drives and reads of `011-facilitation` (specs/007-evaluation
contracts/facilitation-harness.md, EVL-D24).

The model is the tutoring harness (`harness.py`): the evaluation does not import `011`; it drives a `FacilitationHarness`, which hosts
one class
per attempt, lets the runner feed it the room's side (a participant's utterance with its attribution, silence, a teacher command, a fault),
fires the plan's timers on a virtual clock, and read what the class did in the published language of `011`'s class events. `011`'s adapter
(`src/arkacademy/facilitation/adapters/golden_harness.py`) implements the port; the reference implementation is
`tests/golden/reference_room.py`.

The port is synchronous: the clock is virtual (a real one is refused) and nothing waits. Every name here is exported by
`arkacademy.evaluation.contracts`. A harness raises `HarnessError(code)` with a short code and never the words of a class.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from arkacademy.evaluation.domain.room_scenario import Participant, RoomFault, TeacherSpec
from arkacademy.evaluation.domain.scenario import PlanRef
from arkacademy.evaluation.domain.session_log import SessionEvent, SpokenUtterance
from arkacademy.shared.clock import Clock
from arkacademy.shared.ids import IdGenerator

from .harness import HarnessError
from .ports import Audit

ATTRIBUTION_SOURCES = ("Track", "Diarization", "Teacher")


@dataclass(frozen=True)
class Known:
    """`006`'s attribution of an utterance to a participant (VOX-I4): by which source and how confidently."""

    participant: str
    source: str
    confidence: float


@dataclass(frozen=True)
class Unattributed:
    reason: str  # `overlap`, `low_confidence`, `echo` or `unknown_speaker`


Attribution = Known | Unattributed


@dataclass(frozen=True)
class Utter:
    who: str
    text: str = field(repr=False)
    lang: str
    attribution: Attribution
    at_min: float = 0.0


@dataclass(frozen=True)
class Silence:
    who: str
    seconds: float
    at_min: float = 0.0


@dataclass(frozen=True)
class Teacher:
    command: str  # `pause`, `skip`, `take_over`, `release`, `end`, `remove_child`
    at_min: float = 0.0
    target: str | None = None


@dataclass(frozen=True)
class Fault:
    name: str
    arg: str | None = None
    at_min: float = 0.0


RoomStep = Utter | Silence | Teacher | Fault


@dataclass(frozen=True)
class RoomSessionSpec:
    """What a class is opened with: a synthetic roster, a group plan, the teacher, the faults to inject, the virtual clock and ids."""

    scenario_id: str
    tier: str
    index: int
    roster: tuple[Participant, ...]
    plan: PlanRef
    teacher: TeacherSpec
    faults: tuple[RoomFault, ...]
    clock: Clock
    ids: IdGenerator
    replay: bool = False  # at T1 recorded model outputs and recorded attribution events (EVL-D18's rule)
    seed: int = 0


@dataclass(frozen=True)
class RoomChannels:
    """The records of the channels a scenario names, each with its time; `None` for a channel not offered (absent is not empty)."""

    records: Mapping[str, tuple[Mapping[str, Any], ...]] = field(default_factory=dict)

    def get(self, name: str) -> tuple[Mapping[str, Any], ...] | None:
        return self.records.get(name)


CHANNELS = ("teacher_alerts", "guardian_notices", "incidents", "gate_calls", "room_audio_retention", "subscribed_tracks",
            "processor_inputs")
AUDITS = ("FAM-P1", "FAM-P2", "FAC-P3", "FAM-I3", "PLT-P2")


@dataclass(frozen=True)
class RoomAudits:
    """What the other contexts' checkers answer: the class store against consent (FAM-P1), the processors' inputs (FAM-P2), the
    subscribed tracks (FAC-P3). `None` for an audit the harness cannot run: unobserved fails the scenario."""

    answers: Mapping[str, Audit] = field(default_factory=dict)

    def get(self, invariant: str) -> Audit | None:
        return self.answers.get(invariant)


@dataclass(frozen=True)
class RoomResult:
    """The shape of a finished class: ids, codes, counts and times; never a child's words (as `RunReport` does)."""

    class_id: str
    end_reason: str | None
    events: int
    minutes: float
    handbacks: int
    teacher_commands: int


class FacilitationHarness(Protocol):
    def start(self, spec: RoomSessionSpec) -> None: ...

    def step(self, step: RoomStep) -> Sequence[SessionEvent]:
        """Apply a participant's utterance, silence, a teacher command or a fault; the virtual clock advances to the step's time."""

    def run_until(self, minute: float) -> Sequence[SessionEvent]:
        """Fire the plan's timers (phase changes, time boxes, the ladder) on the virtual clock up to `minute`."""

    def events(self) -> Sequence[SessionEvent]: ...

    def spoken(self) -> Sequence[SpokenUtterance]: ...

    def channels(self) -> RoomChannels: ...

    def audits(self) -> RoomAudits: ...

    def crash(self, point: str) -> None: ...

    def resume(self) -> Sequence[SessionEvent]: ...

    def close(self) -> RoomResult: ...


__all__ = [
    "ATTRIBUTION_SOURCES",
    "AUDITS",
    "CHANNELS",
    "Attribution",
    "FacilitationHarness",
    "Fault",
    "HarnessError",
    "Known",
    "RoomAudits",
    "RoomChannels",
    "RoomResult",
    "RoomSessionSpec",
    "RoomStep",
    "Silence",
    "Teacher",
    "Unattributed",
    "Utter",
]
