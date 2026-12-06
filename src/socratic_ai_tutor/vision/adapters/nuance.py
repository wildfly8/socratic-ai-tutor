"""The anti-corruption layer to Nuance Lab (010-vision VIS-D2, VIS-I1 S1.4): the only module that imports the partner client.

The client checks the consent's token before any frame leaves (FAM-P2 S3, S5), for the purpose `vision`; this layer calls the
partner and returns the answer in the neutral payload shape (`domain.observation`). The partner's real response shape is unknown
until VIS-Q1; a response that is not the neutral shape fails closed as a contract violation, and everything past `translate` is
vendor-neutral. `ENTRY` is a `family.contracts.ProcessorEntry` since INTEGRATION 1 (2026-11-29, T043); its details are still to be
confirmed, so no disclosure shown to an account holder can cover it, and no consent permits this adapter until `009`'s registry holds
the real entry.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from socratic_ai_tutor.family.contracts import GateToken, ProcessorEntry, ProcessorGuard
from socratic_ai_tutor.shared.learnerdata import Frame

from ..application.ports import PartnerContractViolation
from .nuance_client import NuanceClient, Send

ENTRY = ProcessorEntry(
    processor="Nuance Lab vision",
    legal_entity="Nuance Lab (to be confirmed, VIS-Q1)",
    region="to be confirmed (VIS-Q1)",
    endpoints=("to be confirmed (VIS-Q1)",),
    purpose="observable-behaviour detection on ephemeral camera frames",
    data_categories=("camera frame",),
)


class NuanceAdapter:
    def __init__(self, client: NuanceClient) -> None:
        self._client = client
        self.entry = client.entry

    async def analyze(self, frame: Frame, *, permit: GateToken) -> Mapping[str, Any]:
        answer = await self._client.post_frame(frame, permit=permit)
        if not isinstance(answer, Mapping) or not isinstance(answer.get("detections"), list):
            raise PartnerContractViolation("the partner's answer is not the expected shape")
        return answer


def nuance_adapter(
    send: Send, *, endpoints: Iterable[str], region: str, entry: ProcessorEntry = ENTRY, timeout_s: float = 1.0
) -> NuanceAdapter:
    """The adapter for one registry entry. It refuses to be built (`EndpointMismatch`) when the endpoints or the region it is
    configured with are not all the entry's: a process that would send a learner's frame somewhere the account holder was not shown must not
    start (FAM-P2 S5)."""
    return NuanceAdapter(NuanceClient(send, guard=ProcessorGuard(entry, endpoints=endpoints, region=region), timeout_s=timeout_s))
