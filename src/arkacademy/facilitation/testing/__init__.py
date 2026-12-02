"""Fakes of the neighbours of the application layer (specs/011-facilitation plan.md `testing/`): the room gateway with its hash check, a
scripted model, guards, a clock and recording alerts. Synthetic only."""

from .fakes import (
    FakeClock,
    FakeRoomGateway,
    RecordingAlerts,
    ScriptedGuard,
    ScriptedInput,
    ScriptedModel,
)

__all__ = ["FakeClock", "FakeRoomGateway", "RecordingAlerts", "ScriptedGuard", "ScriptedInput", "ScriptedModel"]
