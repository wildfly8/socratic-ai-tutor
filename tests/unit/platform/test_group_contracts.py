"""What the platform offers a facilitated class through its `contracts` package (specs/009-platform FR-PLT-16 to FR-PLT-19): every name in the four new
modules resolves, and they hand over types and ports, not adapters (the contexts reach the platform through `contracts` only)."""

from __future__ import annotations

import importlib

import pytest

MODULES = ("room", "class_prompt", "class_timers", "console")


@pytest.mark.parametrize("name", MODULES)
def test_every_exported_name_resolves_and_none_is_an_adapter(name: str) -> None:
    module = importlib.import_module(f"arkacademy.platform.contracts.{name}")
    assert module.__all__ and len(set(module.__all__)) == len(module.__all__)
    for exported in module.__all__:
        value = getattr(module, exported)
        owner = getattr(value, "__module__", "")
        assert not owner.startswith("arkacademy.platform.adapters"), (name, exported)


def test_the_ports_the_other_contexts_implement_or_consume_are_there() -> None:
    from arkacademy.platform.contracts import class_prompt, class_timers, console, room

    assert {"RoomTransport", "RoomConnection", "SpeakHandle", "Speakable", "BUDGET", "evaluate", "RoomLost", "TrackLost", "SpeakFailed"} <= set(room.__all__)
    assert {"ClassPromptContext", "ClassScopedValue", "FIELDS"} <= set(class_prompt.__all__)
    assert {"ClassTimers", "TimerSink", "RunningClasses", "ClassOps", "ClassLedger", "ClassAudit", "class_jobs"} <= set(class_timers.__all__)
    assert {"ConsoleBackend", "OperatorAuthenticator", "ConsoleCommand", "ConsoleReply", "ROUTES"} <= set(console.__all__)
