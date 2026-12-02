"""The facilitation harness contract is published by `evaluation.contracts` and keeps its shape (specs/007-evaluation contracts/facilitation-harness.md)."""

from __future__ import annotations

import dataclasses
import inspect

import arkacademy.evaluation.contracts as contracts

PORT = ("start", "step", "run_until", "events", "spoken", "channels", "audits", "crash", "resume", "close")


def test_the_port_has_exactly_the_methods_of_the_contract() -> None:
    methods = [n for n, _ in inspect.getmembers(contracts.FacilitationHarness, inspect.isfunction) if not n.startswith("_")]
    assert sorted(methods) == sorted(PORT)


def test_the_session_spec_and_the_steps_have_the_contracts_fields() -> None:
    assert [f.name for f in dataclasses.fields(contracts.RoomSessionSpec)] == [
        "scenario_id", "tier", "index", "roster", "plan", "teacher", "faults", "clock", "ids", "replay", "seed"]
    assert [f.name for f in dataclasses.fields(contracts.Utter)][:4] == ["who", "text", "lang", "attribution"]
    assert [f.name for f in dataclasses.fields(contracts.Known)] == ["participant", "source", "confidence"]
    assert [f.name for f in dataclasses.fields(contracts.Unattributed)] == ["reason"]
    assert {contracts.Utter, contracts.Silence, contracts.Teacher, contracts.Fault} <= set(contracts.RoomStep.__args__)  # type: ignore[attr-defined]


def test_an_absent_channel_or_audit_is_none_not_empty() -> None:
    assert contracts.RoomChannels().get("teacher_alerts") is None and contracts.RoomAudits().get("FAM-P1") is None
