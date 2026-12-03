"""The bridge from the classifiers' `ModelGateway` port to the platform's synchronous gateway (specs/005-safety SAF-D30, T092; `009` PLT-D4,
PLT-D11, FR-PLT-5).

`PlatformModelGateway.complete_structured` builds one `ModelRequest` on a named route (the route says the model, the limits and the
processor
entry; `claude.ROUTES` declares them) and asks a `SyncModelPort` with the permit the guard held, so the platform's gateway checks the
guardian's
disclosure again for the route's own purpose (FAM-P2). What comes back is mapped one to one: a reply is the model's text, untouched; a typed
failure is the classifier's failure of the same meaning; nothing is raised and no prompt is logged (a request's text is out of every
`repr`).

Record and replay need no code here: the `SyncModelPort` handed in may be the platform's `SyncRecordingModel` (development and CI,
synthetic text only;
refused in staging and the pilot) or `SyncReplayModel` (no key, no network), which is how the pipeline tier of the golden scenarios and
T041's
live smoke test, which needs only the key, run the same classifiers.
"""

from __future__ import annotations

from collections.abc import Mapping

from socratic_ai_tutor.platform.contracts import FailureKind as GatewayKind
from socratic_ai_tutor.platform.contracts import ModelFailure, ModelReply, ModelRequest, SyncModelPort

from ..application.ports import GatewayFailure, GatewayReply
from ..contracts import ProcessorPermit
from ..domain.classifiers import FailureKind

# what each typed failure of the platform's gateway means to a classifier: only a refusal is a refusal, only a timeout a timeout, a reply
# that
# is cut or outside the contract is malformed, and every other fault (a rate limit, an outage, a configuration, an unknown or an unrecorded
# route, a defect) is an error; all of them block a draft or leave the floor's verdict (SAF-I2, SAF-D1)
_KINDS: Mapping[GatewayKind, FailureKind] = {
    GatewayKind.TIMEOUT: FailureKind.TIMEOUT,
    GatewayKind.REFUSED: FailureKind.REFUSAL,
    GatewayKind.NOT_PERMITTED: FailureKind.NOT_PERMITTED,
    GatewayKind.BAD_REPLY: FailureKind.MALFORMED,
    GatewayKind.TRUNCATED: FailureKind.MALFORMED,
}


def failure_kind(failure: ModelFailure) -> FailureKind:
    return _KINDS.get(failure.kind, FailureKind.ERROR)


class PlatformModelGateway:
    """`application.ports.ModelGateway` over the platform's `SyncModelPort`."""

    def __init__(self, gateway: SyncModelPort) -> None:
        self._gateway = gateway

    def complete_structured(
        self, *, route: str, system: str, user: str, schema: Mapping[str, object], timeout_s: float,
        permit: ProcessorPermit | None = None,
    ) -> GatewayReply | GatewayFailure:
        try:
            request = ModelRequest(route=route, system=system, user=user, schema=schema, timeout_s=timeout_s)
            answer = self._gateway.complete(request, permit=permit)
        except Exception:  # noqa: BLE001  (a request the gateway cannot take, or a gateway that raises: a typed failure, never an escape)
            return GatewayFailure(FailureKind.ERROR)
        if isinstance(answer, ModelReply):
            return GatewayReply(answer.text)
        if isinstance(answer, ModelFailure):
            return GatewayFailure(failure_kind(answer))
        return GatewayFailure(FailureKind.ERROR)
