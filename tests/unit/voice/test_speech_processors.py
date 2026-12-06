"""The registry entries of the self-hosted stack and the permit check of every adapter (006-voice VOX-D26, VOX-D20, T037; 004 FAM-P2)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.contracts import EndpointMismatch, GateToken, entry_hash
from socratic_ai_tutor.platform.application.processors import ProcessorDeclaration, Registry, check_declarations
from socratic_ai_tutor.voice.adapters.speech_processors import (
    FASTER_WHISPER_ENTRY,
    IN_PROCESS,
    KOKORO_ENTRY,
    LIVEKIT_ENTRY,
    ROWS,
    SELF_HOSTED_REGION,
    authorize,
    entries,
    guard_for,
)
from socratic_ai_tutor.voice.application.ports import ProcessorNotPermitted
from tests.fakes_speech import permit_for


def test_the_three_entries_are_self_hosted_and_the_operator_is_the_only_party() -> None:
    assert len(ROWS) == 3 and entries() == (FASTER_WHISPER_ENTRY, KOKORO_ENTRY, LIVEKIT_ENTRY)
    for entry in entries():
        assert entry.region.startswith("self-hosted") and "no third party" in entry.legal_entity
        assert entry.retention.startswith("none")
    assert len({entry_hash(entry) for entry in entries()}) == 3


def test_the_rows_are_active_and_need_the_core_scope() -> None:
    assert all(row.active and row.scopes == {"core"} for row in ROWS)
    assert Registry(ROWS).required_for(frozenset({"core"})) == {entry.hash for entry in entries()}


def test_the_registry_check_passes_for_the_declarations_of_the_adapters_as_configured() -> None:
    registry = Registry(ROWS)
    declared = [ProcessorDeclaration(e, e.endpoints, e.region) for e in entries()]
    assert check_declarations(registry, declared) == ()
    stray = ProcessorDeclaration(KOKORO_ENTRY, ("tts.example.com",), SELF_HOSTED_REGION)
    assert [p.code for p in check_declarations(registry, [stray])] == ["endpoint-mismatch"]


def test_an_adapter_configured_for_another_endpoint_or_region_is_not_built() -> None:
    with pytest.raises(EndpointMismatch):
        guard_for(FASTER_WHISPER_ENTRY, endpoints=("https://stt.example.com",), region=SELF_HOSTED_REGION)
    with pytest.raises(EndpointMismatch):
        guard_for(FASTER_WHISPER_ENTRY, endpoints=(IN_PROCESS,), region="eu-central")


def test_authorize_returns_for_a_permit_that_names_the_entry() -> None:
    authorize(guard_for(FASTER_WHISPER_ENTRY, endpoints=(IN_PROCESS,), region=SELF_HOSTED_REGION), permit_for(FASTER_WHISPER_ENTRY))


@pytest.mark.parametrize(
    "permit",
    [None, object(), "yes", GateToken(False, frozenset({"core"}), 1, frozenset({FASTER_WHISPER_ENTRY.hash})),
     GateToken(True, frozenset({"core"}), 1, frozenset()), GateToken(True, frozenset({"audio"}), 1, frozenset({FASTER_WHISPER_ENTRY.hash}))],
    ids=["none", "object", "text", "no-consent", "not-disclosed", "wrong-scope"],
)
def test_a_missing_or_refusing_permit_is_not_permitted(permit: object) -> None:
    guard = guard_for(FASTER_WHISPER_ENTRY, endpoints=(IN_PROCESS,), region=SELF_HOSTED_REGION)
    with pytest.raises(ProcessorNotPermitted):
        authorize(guard, permit)  # type: ignore[arg-type]


def test_a_permit_for_another_entry_does_not_permit_this_one() -> None:
    guard = guard_for(KOKORO_ENTRY, endpoints=(IN_PROCESS,), region=SELF_HOSTED_REGION)
    with pytest.raises(ProcessorNotPermitted):
        authorize(guard, permit_for(FASTER_WHISPER_ENTRY))
