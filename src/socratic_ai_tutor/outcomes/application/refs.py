"""`003-curriculum`'s references and this context's pins (specs/008-outcomes data-model.md section 0).

The domain holds its own values for the inquiries and claims a protocol pins (`domain/claims.py`: `InquiryPin`, `ClaimPin`), because a
domain package imports only the standard library and the shared kernel; the application reads `003`'s contract types through its ports and
converts here, at the edge. A conversion never changes what is named: the same inquiry id, version and content hash, the same claim id. The
two directions are inverse to each other, and a pin or a reference is compared only with one of its own kind.
"""

from __future__ import annotations

from socratic_ai_tutor.curriculum.contracts import ClaimRef, InquiryRef
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey, ClaimPin, InquiryPin


def inquiry_pin(ref: InquiryRef) -> InquiryPin:
    return InquiryPin(ref.inquiry_id, ref.version, ref.content_hash)


def inquiry_ref(pin: InquiryPin) -> InquiryRef:
    return InquiryRef(pin.inquiry_id, pin.version, pin.content_hash)


def claim_pin(ref: ClaimRef) -> ClaimPin:
    return ClaimPin(inquiry_pin(ref.inquiry), ref.claim_id)


def claim_ref(pin: ClaimPin) -> ClaimRef:
    return ClaimRef(inquiry_ref(pin.inquiry), pin.claim_id)


def claim_key(ref: ClaimRef) -> ClaimKey:
    """The identity of a claim of `003`, whatever the version: its inquiry id and its claim id."""
    return ClaimKey(ref.inquiry.inquiry_id, ref.claim_id)
