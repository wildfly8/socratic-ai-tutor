"""What other contexts import: the processor entry and its hash, the purposes, the gate token and the adapters' guard."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace

import pytest

from arkacademy.family import contracts
from arkacademy.family.contracts import (
    AUDIO_REVIEW,
    GUARDIAN_NOTICE,
    LESSON,
    PURPOSE_SCOPES,
    REFUSAL_CODES,
    RESEARCH,
    VISION,
    EndpointMismatch,
    GateRefusal,
    GateRefused,
    GateToken,
    ProcessorEntry,
    ProcessorGuard,
    ProcessorNotPermitted,
    scope_for,
    verify_startup,
)
from tests.fixtures.family.world import AZURE, AZURE_MOVED, CHILD, CLAUDE


class Tx:
    def __init__(self, tx_id: str = "tx-1", open_: bool = True) -> None:
        self.tx_id, self.is_open = tx_id, open_


def entry(**changes) -> ProcessorEntry:
    base = dict(processor="Speech vendor", legal_entity="Vendor Inc.", region="koreacentral",
                endpoints=("stt.example", "tts.example"), purpose="recognition", data_categories=("audio", "transcripts"))
    return ProcessorEntry(**{**base, **changes})


# --- the processor entry -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"processor": ""}, "a processor is a non-empty text"),
        ({"legal_entity": "  "}, "a legal entity is a non-empty text"),
        ({"region": 5}, "a region is a non-empty text"),
        ({"purpose": ""}, "a purpose is a non-empty text"),
        ({"endpoints": ()}, "endpoints are a non-empty tuple of texts"),
        ({"endpoints": ["a"]}, "endpoints are a non-empty tuple of texts"),
        ({"endpoints": ("a", "")}, "endpoints is a non-empty text"),
        ({"data_categories": ()}, "data categories are a non-empty tuple of texts"),
        ({"data_categories": ("audio", None)}, "data categories is a non-empty text"),
    ],
)
def test_a_malformed_entry_cannot_be_built(changes: dict, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        entry(**changes)


def test_the_hash_is_the_sha256_of_the_entrys_content() -> None:
    content = {"v": 1, "processor": "Speech vendor", "legal_entity": "Vendor Inc.", "region": "koreacentral",
               "endpoints": ["stt.example", "tts.example"], "purpose": "recognition", "data_categories": ["audio", "transcripts"]}
    expected = hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    assert entry().hash == expected and re.fullmatch(r"[0-9a-f]{64}", expected)


def test_the_order_and_repetition_of_endpoints_and_categories_do_not_change_the_identity() -> None:
    assert entry(endpoints=("tts.example", "stt.example", "stt.example")).hash == entry().hash
    assert entry(data_categories=("transcripts", "audio")).hash == entry().hash


@pytest.mark.invariant("FAM-P2", "unit")
@pytest.mark.parametrize(
    "changes",
    [{"processor": "Other vendor"}, {"legal_entity": "Other Inc."}, {"region": "japaneast"}, {"endpoints": ("stt.example",)},
     {"purpose": "synthesis"}, {"data_categories": ("audio",)}],
)
def test_a_change_of_any_field_is_a_different_entry(changes: dict) -> None:
    assert entry(**changes).hash != entry().hash


@pytest.mark.invariant("FAM-P2", "unit")
def test_a_vendor_that_moves_its_processing_is_a_new_entry() -> None:
    assert AZURE_MOVED.hash != AZURE.hash and AZURE_MOVED.processor == AZURE.processor
    assert replace(AZURE, region="koreacentral").hash == AZURE.hash


def test_korean_text_is_hashed_as_it_is() -> None:
    assert entry(purpose="아이의 말을 인식").hash != entry(purpose="아이의 말을 인식 ").hash


# --- purposes and scopes -----------------------------------------------------------------------------------------------


def test_each_purpose_needs_one_scope_and_an_unknown_purpose_needs_none_that_exists() -> None:
    assert dict(PURPOSE_SCOPES) == {LESSON: "core", GUARDIAN_NOTICE: "core", AUDIO_REVIEW: "audio", RESEARCH: "research",
                                    VISION: "vision", "class-transport": "group_session", "class-speech": "group_session",
                                    "class-diarization": "group_session", "class-model": "group_session"}
    assert [scope_for(p) for p in (LESSON, GUARDIAN_NOTICE, AUDIO_REVIEW, RESEARCH, VISION)] == [
        "core", "core", "audio", "research", "vision"]
    assert scope_for("marketing") is None and scope_for("") is None
    assert (LESSON, GUARDIAN_NOTICE, AUDIO_REVIEW, RESEARCH, VISION) == ("lesson", "guardian-notice", "audio-review",
                                                                         "research", "vision")


def test_the_purposes_cannot_be_changed_from_outside() -> None:
    with pytest.raises(TypeError):
        PURPOSE_SCOPES["marketing"] = "core"  # type: ignore[index]


def test_the_purposes_use_only_scopes_the_gate_knows() -> None:
    from arkacademy.family.domain.child_gate import SCOPES

    assert set(PURPOSE_SCOPES.values()) <= SCOPES


# --- the gate token ----------------------------------------------------------------------------------------------------


def token(**changes) -> GateToken:
    base = dict(consent_granted=True, scopes=frozenset({"core"}), consent_epoch=1, disclosure=frozenset({AZURE.hash}),
                child_id=CHILD, tx=Tx())
    return GateToken(**{**base, **changes})


@pytest.mark.invariant("FAM-P2", "unit")
def test_a_token_permits_a_processor_the_guardian_accepted_for_a_purpose_the_scopes_cover() -> None:
    assert token().permits(AZURE) and token().permits(AZURE, LESSON) and token().permits(AZURE, GUARDIAN_NOTICE)


@pytest.mark.invariant("FAM-P2", "unit")
@pytest.mark.parametrize(
    ("changes", "purpose"),
    [
        ({"consent_granted": False}, LESSON),
        ({"scopes": frozenset()}, LESSON),
        ({"scopes": frozenset({"audio"})}, LESSON),
        ({"disclosure": frozenset()}, LESSON),
        ({"disclosure": frozenset({CLAUDE.hash})}, LESSON),
        ({"disclosure": frozenset({AZURE_MOVED.hash})}, LESSON),  # the vendor moved: the guardian accepted the old entry
        ({}, VISION),
        ({}, RESEARCH),
        ({}, AUDIO_REVIEW),
        ({}, "marketing"),
        ({"tx": Tx(open_=False)}, LESSON),
    ],
)
def test_a_token_permits_nothing_else(changes: dict, purpose: str) -> None:
    assert token(**changes).permits(AZURE, purpose) is False


@pytest.mark.invariant("FAM-P2", "unit")
def test_a_scope_permits_the_purposes_that_need_it() -> None:
    both = token(scopes=frozenset({"core", "vision", "audio", "research"}))
    assert all(both.permits(AZURE, p) for p in (LESSON, GUARDIAN_NOTICE, AUDIO_REVIEW, RESEARCH, VISION))
    only_audio = token(scopes=frozenset({"audio"}))
    assert [only_audio.permits(AZURE, p) for p in (LESSON, AUDIO_REVIEW, VISION)] == [False, True, False]


def test_a_token_made_without_a_transaction_is_a_value_and_cannot_expire() -> None:
    plain = GateToken(True, frozenset({"core"}), 3, frozenset({AZURE.hash}))
    assert plain.permits(AZURE) and plain.current and not plain.bound and plain.child_id is None
    assert plain == GateToken(True, frozenset({"core"}), 3, frozenset({AZURE.hash}), None, Tx())  # the transaction is not content


@pytest.mark.invariant("FAM-P1", "unit")
def test_a_token_is_current_while_its_transaction_is_open() -> None:
    tx = Tx()
    t = token(tx=tx)
    assert t.bound and t.current
    tx.is_open = False
    assert t.bound and not t.current and not t.permits(AZURE)


def test_a_token_shows_no_transaction_and_no_disclosure_in_its_repr() -> None:
    shown = repr(token())
    assert "Tx" not in shown and "tx=" not in shown and "consent_granted=True" in shown


@pytest.mark.invariant("FAM-P1", "unit")
@pytest.mark.parametrize(
    ("changes", "kwargs", "code"),
    [
        ({"tx": None}, {}, "token-unbound"),
        ({"tx": Tx(open_=False)}, {}, "token-expired"),
        ({}, {"tx": Tx("tx-2")}, "token-foreign"),
        ({"consent_granted": False}, {}, "consent-not-granted"),
        ({}, {"child_id": "child-synthetic-2"}, "wrong-child"),
        ({"child_id": None}, {"child_id": CHILD}, "wrong-child"),
        ({}, {"scope": "audio"}, "scope-missing"),
        ({}, {"epoch": 2}, "epoch-changed"),
    ],
)
def test_a_repository_asks_the_token_before_it_writes(changes: dict, kwargs: dict, code: str) -> None:
    t = token(**changes)
    assert t.refusal(**kwargs) == GateRefusal(code)
    with pytest.raises(GateRefused, match=f"^{code}$") as caught:
        t.require(**kwargs)
    assert caught.value.refusal == GateRefusal(code)


def test_a_token_that_satisfies_every_condition_is_accepted() -> None:
    tx = Tx()
    t = token(tx=tx)
    assert t.refusal(tx=tx, child_id=CHILD, scope="core", epoch=1) is None
    assert t.refusal() is None
    t.require(tx=tx, child_id=CHILD, scope="core", epoch=1)


@pytest.mark.invariant("FAM-P1", "unit")
def test_the_checks_come_in_order() -> None:
    everything_wrong = token(tx=None, consent_granted=False)
    assert everything_wrong.refusal(child_id="x", scope="audio", epoch=9).code == "token-unbound"
    expired = token(tx=Tx(open_=False), consent_granted=False)
    assert expired.refusal(tx=Tx("tx-2"), child_id="x", scope="audio", epoch=9).code == "token-expired"
    foreign = token(consent_granted=False)
    assert foreign.refusal(tx=Tx("tx-2"), child_id="x", scope="audio", epoch=9).code == "token-foreign"
    assert token(consent_granted=False).refusal(child_id="x", scope="audio", epoch=9).code == "consent-not-granted"
    assert token().refusal(child_id="x", scope="audio", epoch=9).code == "wrong-child"
    assert token().refusal(scope="audio", epoch=9).code == "scope-missing"


def test_the_refusal_codes_are_the_gates_vocabulary() -> None:
    assert REFUSAL_CODES == frozenset({
        "consent-not-granted", "core-scope-missing", "safety-block", "lease-held", "no-minutes-left", "not-lease-holder",
        "epoch-changed", "unknown-child", "invalid-request", "token-unbound", "token-expired", "token-foreign", "wrong-child", "scope-missing",
        "group-scope-missing", "no-class-minutes-left"})
    assert GateRefusal("lease-held") == GateRefusal("lease-held", "")


def test_the_package_exports_what_its_all_names() -> None:
    assert all(hasattr(contracts, name) for name in contracts.__all__)
    assert len(contracts.__all__) == len(set(contracts.__all__))


# --- the adapters' guard -------------------------------------------------------------------------------------------------


def test_an_adapter_is_built_for_one_entry_and_the_endpoints_it_is_configured_with() -> None:
    guard = ProcessorGuard(entry(), endpoints=("stt.example",), region="koreacentral")
    assert guard.entry == entry()
    ProcessorGuard(entry(), endpoints=iter(["tts.example", "stt.example"]), region="koreacentral")


@pytest.mark.invariant("FAM-P2", "unit")
@pytest.mark.parametrize(
    ("endpoints", "region", "message"),
    [
        (("stt.example", "evil.example"), "koreacentral", "the configured endpoints are not all in the processor entry"),
        (("other.example",), "koreacentral", "the configured endpoints are not all in the processor entry"),
        ((), "koreacentral", "the configured endpoints are not all in the processor entry"),
        (("stt.example",), "japaneast", "the configured region is not the processor entry's region"),
    ],
)
def test_an_adapter_that_would_call_another_endpoint_or_region_than_its_entry_does_not_start(endpoints, region, message) -> None:
    with pytest.raises(EndpointMismatch, match=f"^{re.escape(message)}$"):
        verify_startup(entry(), endpoints=endpoints, region=region)
    with pytest.raises(EndpointMismatch):
        ProcessorGuard(entry(), endpoints=endpoints, region=region)


def test_a_permitted_call_runs_the_send_and_returns_its_result() -> None:
    sent: list[str] = []
    guard = ProcessorGuard(AZURE, endpoints=AZURE.endpoints, region=AZURE.region)
    t = token()
    assert guard.call(t, LESSON, lambda: sent.append("audio") or "recognized") == "recognized" and sent == ["audio"]


@pytest.mark.invariant("FAM-P2", "unit")
def test_a_call_the_token_does_not_permit_sends_nothing() -> None:
    sent: list[str] = []
    guard = ProcessorGuard(AZURE, endpoints=AZURE.endpoints, region=AZURE.region)
    for t, purpose in ((token(consent_granted=False), LESSON), (token(), VISION), (token(disclosure=frozenset()), LESSON),
                       (token(tx=Tx(open_=False)), LESSON)):
        with pytest.raises(ProcessorNotPermitted, match="^the consent in force does not permit this processor for this purpose$"):
            guard.call(t, purpose, lambda: sent.append("leak"))
    assert sent == []


def test_the_guard_asks_with_the_entry_and_the_purpose_it_was_given() -> None:
    asked: list[tuple] = []

    class Permit:
        def permits(self, e, purpose="lesson") -> bool:
            asked.append((e, purpose))
            return True

    ProcessorGuard(AZURE, endpoints=AZURE.endpoints, region=AZURE.region).call(Permit(), RESEARCH, lambda: None)
    assert asked == [(AZURE, RESEARCH)]
