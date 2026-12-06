"""The anti-corruption layer to Nuance Lab against recorded response shapes (010-vision VIS-D2; constitution, Testing
Requirements: contract tests against recorded fixtures). The partner's real API is unknown until VIS-Q1, so the fixtures are
synthetic shapes in the neutral payload and the transport is injected; there is no live smoke test yet, and none could run with a
learner's data in any case.

Since the swap to `004-family`'s contracts (VIS-2026-11-29, T043) the client is built for one processor entry through a
`ProcessorGuard` (FAM-P2 S5), takes the gate token with every frame (S3) and asks it for the purpose `vision`: a consent that
holds `core` and the disclosure of the partner, but not the `vision` scope, sends nothing."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from socratic_ai_tutor.family.contracts import EndpointMismatch, GateToken, ProcessorEntry, ProcessorGuard, ProcessorNotPermitted
from socratic_ai_tutor.shared.learnerdata import Frame
from socratic_ai_tutor.vision.adapters.nuance import ENTRY, NuanceAdapter, nuance_adapter
from socratic_ai_tutor.vision.adapters.nuance_client import NuanceClient
from socratic_ai_tutor.vision.application.ports import PartnerContractViolation, PartnerError, PartnerUnavailable

FIXTURES = json.loads((Path(__file__).resolve().parents[2] / "fixtures" / "vision" / "partner_payloads.json").read_text(encoding="utf-8"))
PIXELS = b"SYNTHETIC-PIXELS-CONTRACT"
REFUSED = "^the consent in force does not permit this processor for this purpose$"

PERMIT = GateToken(True, frozenset({"core", "vision"}), 1, frozenset({ENTRY.hash}))  # the account holder accepted the partner and `vision`
OTHER = ProcessorEntry("Another vision partner", "Another Ltd", "Seoul", ("https://example.invalid",), "benchmark", ("camera frame",))


class Ended:
    """A transaction that has ended: a token read in it permits nothing any more (FAM-P1 S2)."""

    tx_id = "tx-ended"
    is_open = False


class AskedPermit:
    """A permit that records exactly how it was asked, and answers as told."""

    def __init__(self, allowed: bool) -> None:
        self.allowed, self.asked = allowed, []

    def permits(self, entry: ProcessorEntry, purpose: str = "lesson") -> bool:
        self.asked.append((entry, purpose))
        return self.allowed


def guard_for(entry: ProcessorEntry = ENTRY) -> ProcessorGuard:
    return ProcessorGuard(entry, endpoints=entry.endpoints, region=entry.region)


def client_with(transport, entry: ProcessorEntry = ENTRY, **client_arguments) -> NuanceClient:
    return NuanceClient(transport, guard=guard_for(entry), **client_arguments)


def adapter_with(transport, entry: ProcessorEntry = ENTRY, **client_arguments) -> NuanceAdapter:
    return NuanceAdapter(client_with(transport, entry, **client_arguments))


def analyze(adapter: NuanceAdapter, permit=PERMIT):
    return asyncio.run(adapter.analyze(Frame(PIXELS), permit=permit))


def post(client: NuanceClient, permit=PERMIT):
    return asyncio.run(client.post_frame(Frame(PIXELS), permit=permit))


# --- the client ---------------------------------------------------------------------------------------------------------------


def test_the_client_sends_the_bytes_of_the_frame_and_returns_the_answer_as_it_came() -> None:
    sent, answer = [], {"detections": []}

    async def transport(data: bytes):
        sent.append(data)
        return answer

    assert post(client_with(transport)) is answer
    assert sent == [PIXELS]


@pytest.mark.parametrize("timeout", [0, -1.0, float("nan")])
def test_a_timeout_is_positive(timeout: float) -> None:
    async def transport(data: bytes):
        return {}

    with pytest.raises(ValueError, match="^a timeout is positive$"):
        client_with(transport, timeout_s=timeout)


def test_a_partner_that_does_not_answer_in_time_is_unavailable() -> None:
    async def slow(data: bytes):
        await asyncio.sleep(5)

    with pytest.raises(PartnerUnavailable, match="^the partner did not answer in time$") as failure:
        post(client_with(slow, timeout_s=0.02))
    assert isinstance(failure.value.__cause__, TimeoutError)


def test_a_transport_that_fails_is_unavailable_and_says_nothing_of_the_frame() -> None:
    async def broken(data: bytes):
        raise ConnectionResetError("reset by peer")

    with pytest.raises(PartnerUnavailable, match="^the partner could not be reached$") as failure:
        post(client_with(broken))
    assert isinstance(failure.value.__cause__, ConnectionResetError)
    assert "SYNTHETIC" not in str(failure.value) and "SYNTHETIC" not in repr(failure.value)


def test_a_transport_that_raises_before_it_returns_anything_to_wait_for_is_unavailable_too() -> None:
    def broken(data: bytes):  # not a coroutine function: it fails when it is called, inside the guard
        raise ConnectionResetError("reset by peer")

    with pytest.raises(PartnerUnavailable, match="^the partner could not be reached$") as failure:
        post(client_with(broken))
    assert isinstance(failure.value.__cause__, ConnectionResetError)


def test_a_typed_failure_from_the_transport_passes_through_unchanged() -> None:
    original = PartnerUnavailable("the transport's own words")

    async def failing(data: bytes):
        raise original

    with pytest.raises(PartnerUnavailable) as failure:
        post(client_with(failing))
    assert failure.value is original


def test_a_call_that_is_cancelled_is_cancelled_and_not_swallowed_as_a_failure() -> None:
    async def scenario() -> None:
        started = asyncio.Event()

        async def waits(data: bytes):
            started.set()
            await asyncio.sleep(30)

        task = asyncio.create_task(client_with(waits, timeout_s=60).post_frame(Frame(PIXELS), permit=PERMIT))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


# --- FAM-P2: the client takes the token and the guard checks it before any byte leaves ------------------------------------------


@pytest.mark.invariant("VIS-P1", "unit")
@pytest.mark.parametrize("refusing", [
    GateToken(False, frozenset(), 2, frozenset({ENTRY.hash}), consent_status="revoked"),  # revoked
    GateToken(False, frozenset(), 0, frozenset(), consent_status="none"),  # never consented
    GateToken(True, frozenset({"core"}), 1, frozenset({ENTRY.hash})),  # `core` and the partner's disclosure, no `vision` scope
    GateToken(True, frozenset({"core", "audio", "research"}), 1, frozenset({ENTRY.hash})),  # every scope of the pilot but `vision`
    GateToken(True, frozenset({"core", "vision"}), 1, frozenset()),  # the account holder was shown no processor
    GateToken(True, frozenset({"core", "vision"}), 1, frozenset({OTHER.hash})),  # another partner's entry
    GateToken(True, frozenset({"core", "vision"}), 1, frozenset({ENTRY.hash}), "learner-synthetic-1", Ended(), "granted"),  # it ended
], ids=["revoked", "never-consented", "core-only", "pilot-scopes-without-vision", "nothing-disclosed", "other-entry",
        "token-of-an-ended-transaction"])
def test_a_token_that_does_not_cover_this_partner_for_the_vision_purpose_sends_nothing(refusing: GateToken) -> None:
    sent: list[bytes] = []

    async def transport(data: bytes):
        sent.append(data)
        return {"detections": []}

    with pytest.raises(ProcessorNotPermitted, match=REFUSED):
        post(client_with(transport), refusing)
    with pytest.raises(ProcessorNotPermitted, match=REFUSED):
        analyze(adapter_with(transport), refusing)
    assert sent == [], "a frame left although the token does not permit the partner for the camera"


@pytest.mark.invariant("VIS-P1", "unit")
def test_a_consent_with_core_and_the_partners_disclosure_but_without_vision_would_pass_the_default_purpose_and_must_not_pass_here() -> None:
    """The trap of T043: `GateToken.permits(entry)` defaults to the purpose `lesson`, whose scope is `core`."""
    core_only = GateToken(True, frozenset({"core"}), 1, frozenset({ENTRY.hash}))
    assert core_only.permits(ENTRY) is True and core_only.permits(ENTRY, "vision") is False
    sent: list[bytes] = []

    async def transport(data: bytes):
        sent.append(data)
        return {"detections": []}

    with pytest.raises(ProcessorNotPermitted):
        analyze(adapter_with(transport), core_only)
    assert sent == []
    assert PERMIT.permits(ENTRY, "vision") is True and analyze(adapter_with(transport)) == {"detections": []} and sent == [PIXELS]


def test_the_refusal_is_not_a_partner_failure_and_never_retried_as_one() -> None:
    assert issubclass(ProcessorNotPermitted, Exception) and not issubclass(ProcessorNotPermitted, PartnerError)


@pytest.mark.invariant("VIS-P1", "unit")
def test_the_guard_asks_the_permit_about_its_own_entry_for_the_purpose_vision_and_refuses_before_any_frame_leaves() -> None:
    sent: list[bytes] = []

    async def transport(data: bytes):
        sent.append(data)
        return {"detections": []}

    permit = AskedPermit(False)
    with pytest.raises(ProcessorNotPermitted, match=REFUSED):
        analyze(adapter_with(transport), permit)
    assert permit.asked == [(ENTRY, "vision")] and sent == []


@pytest.mark.invariant("VIS-P1", "unit")
def test_a_permit_that_allows_lets_exactly_one_call_through_and_returns_the_answer_unchanged() -> None:
    sent: list[bytes] = []
    answer = {"partner": "nuance", "model_version": "m-1", "frame_time": 1.0, "detections": [{"name": "face", "score": 0.5}]}

    async def transport(data: bytes):
        sent.append(data)
        return answer

    permit = AskedPermit(True)
    assert analyze(adapter_with(transport), permit) is answer
    assert sent == [PIXELS] and permit.asked == [(ENTRY, "vision")]


def test_the_adapter_is_built_for_the_entry_of_its_guard_and_asks_about_that_one() -> None:
    async def transport(data: bytes):
        return {"detections": []}

    permit = AskedPermit(True)
    adapter = adapter_with(transport, OTHER)
    analyze(adapter, permit)
    assert adapter.entry is OTHER and permit.asked == [(OTHER, "vision")]


def test_the_entry_is_the_family_contracts_class_and_says_plainly_that_its_details_are_not_confirmed_so_no_consent_can_cover_it() -> None:
    assert isinstance(ENTRY, ProcessorEntry) and type(ENTRY).__module__ == "socratic_ai_tutor.family.contracts.processors"
    assert ENTRY.processor == "Nuance Lab vision" and ENTRY.data_categories == ("camera frame",)
    assert "VIS-Q1" in ENTRY.legal_entity and "VIS-Q1" in ENTRY.region and all("VIS-Q1" in e for e in ENTRY.endpoints)
    assert ENTRY.purpose == "observable-behaviour detection on ephemeral camera frames"
    assert len(ENTRY.hash) == 64 and NuanceAdapter(client_with(lambda data: None)).entry is ENTRY


def test_an_adapter_is_built_only_for_the_endpoints_and_the_region_of_its_entry() -> None:
    async def transport(data: bytes):
        return {"detections": []}

    built = nuance_adapter(transport, endpoints=ENTRY.endpoints, region=ENTRY.region)
    assert built.entry is ENTRY
    other = nuance_adapter(transport, endpoints=OTHER.endpoints[:1], region=OTHER.region, entry=OTHER, timeout_s=0.5)
    assert other.entry is OTHER
    with pytest.raises(EndpointMismatch, match="^the configured endpoints are not all in the processor entry$"):
        nuance_adapter(transport, endpoints=("https://elsewhere.invalid",), region=ENTRY.region)
    with pytest.raises(EndpointMismatch, match="^the configured endpoints are not all in the processor entry$"):
        nuance_adapter(transport, endpoints=(), region=ENTRY.region)
    with pytest.raises(EndpointMismatch, match="^the configured region is not the processor entry's region$"):
        nuance_adapter(transport, endpoints=ENTRY.endpoints, region="somewhere else")


# --- the neutral shape --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("case", FIXTURES["cases"], ids=[c["id"] for c in FIXTURES["cases"]])
def test_every_recorded_shape_of_the_neutral_payload_passes_the_adapter_untouched(case: dict) -> None:
    async def transport(data: bytes):
        return case["payload"]

    assert analyze(adapter_with(transport)) == case["payload"]


@pytest.mark.parametrize("case", FIXTURES["contract_violations"], ids=[c["id"] for c in FIXTURES["contract_violations"]])
def test_an_answer_that_is_not_the_neutral_shape_is_a_contract_violation_and_a_partner_error(case: dict) -> None:
    async def transport(data: bytes):
        return case["payload"]

    with pytest.raises(PartnerContractViolation, match="^the partner's answer is not the expected shape$") as failure:
        analyze(adapter_with(transport))
    assert isinstance(failure.value, PartnerError)
    assert "SYNTHETIC" not in str(failure.value)
