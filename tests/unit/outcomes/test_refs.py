"""The edge between `003-curriculum`'s references and this context's pins (`application/refs.py`, data-model.md section 0): the conversions change
nothing about what is named, the two directions are inverse, and a claim's identity ignores the version. Synthetic references only."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.curriculum.contracts import ClaimRef, InquiryRef, synthetic_inquiry
from socratic_ai_tutor.outcomes.application import refs
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey, ClaimPin, InquiryPin

HASH = "sha256:" + "ab" * 32


def test_a_pin_has_the_values_of_the_reference_it_comes_from_and_back() -> None:
    reference = InquiryRef("inq-a1", 3, HASH)
    pin = refs.inquiry_pin(reference)
    assert pin == InquiryPin("inq-a1", 3, HASH) and (pin.inquiry_id, pin.version, pin.content_hash) == ("inq-a1", 3, HASH)
    assert refs.inquiry_ref(pin) == reference
    claim = ClaimRef(reference, "c2")
    claim_pin = refs.claim_pin(claim)
    assert claim_pin == ClaimPin(InquiryPin("inq-a1", 3, HASH), "c2") and refs.claim_ref(claim_pin) == claim


def test_the_conversions_are_made_of_new_values_of_the_other_kind() -> None:
    assert isinstance(refs.inquiry_pin(InquiryRef("inq-a1", 1, HASH)), InquiryPin)
    assert isinstance(refs.inquiry_ref(InquiryPin("inq-a1", 1, HASH)), InquiryRef)
    assert isinstance(refs.claim_pin(ClaimRef(InquiryRef("inq-a1", 1, HASH), "c1")), ClaimPin)
    assert isinstance(refs.claim_ref(ClaimPin(InquiryPin("inq-a1", 1, HASH), "c1")), ClaimRef)
    assert InquiryPin("inq-a1", 1, HASH) != InquiryRef("inq-a1", 1, HASH)  # compared only with one of its own kind


def test_the_references_of_003s_synthetic_inquiries_convert_without_loss() -> None:
    for inquiry_id, version in (("inq-a1", 1), ("inq-b2", 2), ("logic-1", 1)):
        reference = synthetic_inquiry(inquiry_id, version).ref
        assert refs.inquiry_ref(refs.inquiry_pin(reference)) == reference


def test_a_claims_key_is_its_inquiry_id_and_claim_id_whatever_the_version() -> None:
    first = ClaimRef(InquiryRef("inq-a1", 1, HASH), "c1")
    later = ClaimRef(InquiryRef("inq-a1", 2, "sha256:" + "cd" * 32), "c1")
    assert refs.claim_key(first) == refs.claim_key(later) == ClaimKey("inq-a1", "c1")
    assert refs.claim_key(first) == ClaimKey.of(refs.claim_pin(first))  # the same key from either side of the edge
    assert refs.claim_key(ClaimRef(first.inquiry, "c2")) != refs.claim_key(first)
    assert refs.claim_key(ClaimRef(InquiryRef("inq-a2", 1, HASH), "c1")) != refs.claim_key(first)


def test_a_claim_key_is_a_label_and_a_label_a_key() -> None:
    key = ClaimKey("inq-a1", "c1")
    assert key.label == "inq-a1/c1" and ClaimKey.parse(key.label) == key
    assert ClaimKey.parse("inq-b2/c10") == ClaimKey("inq-b2", "c10")
    for bad in ("", "inq-a1", "inq-a1c1", "/c1", "inq-a1/", "inq a1/c1", "inq-a1/c 1"):
        with pytest.raises(ValueError):
            ClaimKey.parse(bad)
    with pytest.raises(ValueError, match="^a claim label is an inquiry id and a claim id$"):
        ClaimKey.parse("inq-a1")


identifiers = st.from_regex(r"[a-z][a-z0-9-]{0,11}", fullmatch=True)
hashes = st.text("0123456789abcdef", min_size=64, max_size=64).map("sha256:".__add__)
inquiry_refs = st.builds(InquiryRef, identifiers, st.integers(1, 9), hashes)
claim_refs = st.builds(ClaimRef, inquiry_refs, identifiers)


@given(claim_refs)
def test_the_two_directions_are_inverse_for_any_reference(reference: ClaimRef) -> None:
    assert refs.claim_ref(refs.claim_pin(reference)) == reference
    assert refs.inquiry_ref(refs.inquiry_pin(reference.inquiry)) == reference.inquiry
    assert refs.claim_key(reference) == ClaimKey(reference.inquiry.inquiry_id, reference.claim_id)
    assert ClaimKey.parse(refs.claim_key(reference).label) == refs.claim_key(reference)
