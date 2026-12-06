"""The processor entries of the self-hosted voice stack, and the permit check that every adapter makes (006-voice VOX-D26, VOX-D20, T037;
`004-family` FAM-D11, FAM-P2).

The stack is self-hosted: recognition, synthesis and the transport server run on the operator's own host, and no audio, text or
transcript goes to a third party (docs/voice-stack-decision.md). Each is still a processor of the registry, because what a guardian or
an adult learner accepts is a list of where the data goes, and the list says "nowhere beyond the deployment's own host". The entries are
`family.contracts`' `ProcessorEntry`; the type has no `kind` field and adding one would change every entry's hash (`entry_hash`), so the
kind is said in the `region` text, "self-hosted: ...", and in the legal entity, which is the operator and not a vendor.

`ROWS` are what a reviewed migration of `009-platform` would insert (T015); nothing here writes a registry, and no migration is added:
the registry's content, and the disclosure text that cites it (FAM-D11), are the owner's to review. Silero is not an entry: it runs
inside the gateway process on audio that is already there, calls nothing outside and is not behind a permit (`Vad` has none).

`authorize` is the one place where a vendor-neutral adapter asks the permit: through the family's `ProcessorGuard`, built for exactly
one entry (`EndpointMismatch` when the endpoints or the region configured differ from the entry's), with the purpose `lesson`. A permit
that is missing, refuses, or is not a permit at all is `ProcessorNotPermitted`, and then nothing was sent and no model was called.
"""

from __future__ import annotations

from collections.abc import Iterable

from socratic_ai_tutor.family.contracts import LESSON, ProcessorEntry, ProcessorGuard, ProcessorPermit, RegistryRow
from socratic_ai_tutor.family.contracts import ProcessorNotPermitted as FamilyNotPermitted

from ..application.ports import ProcessorNotPermitted

SELF_HOSTED_REGION = "self-hosted: the deployment's own host (the region is the host's, PLT-Q5, PLT-Q16)"
OPERATOR = "the operator of this deployment (self-hosted: no third party, no vendor)"
IN_PROCESS = "in-process"  # recognition and synthesis are libraries of the gateway process: there is no endpoint to call
LIVEKIT_SERVER_PLACEHOLDER = "the deployment's own LiveKit server (host to be confirmed with the infrastructure, T112, PLT-Q5)"

FASTER_WHISPER_ENTRY = ProcessorEntry(
    processor="faster-whisper recognition (self-hosted)",
    legal_entity=OPERATOR,
    region=SELF_HOSTED_REGION,
    endpoints=(IN_PROCESS,),
    purpose="recognition of the learner's speech, in English",
    data_categories=("learner voice audio",),
    retention="none: the audio of an utterance is held in memory for the length of the call",
)

KOKORO_ENTRY = ProcessorEntry(
    processor="Kokoro-82M synthesis (self-hosted)",
    legal_entity=OPERATOR,
    region=SELF_HOSTED_REGION,
    endpoints=(IN_PROCESS,),
    purpose="synthesis of the tutor's verified utterances, in English",
    data_categories=("tutor utterance text, which may greet the learner by name",),
    retention="none: the text of an utterance is held in memory for the length of the call",
)

LIVEKIT_ENTRY = ProcessorEntry(
    processor="LiveKit audio transport (self-hosted)",
    legal_entity=OPERATOR,
    region=SELF_HOSTED_REGION,
    endpoints=(LIVEKIT_SERVER_PLACEHOLDER,),
    purpose="carrying the learner's voice and typed messages to the gateway and the tutor's voice and captions back, one room per session",
    data_categories=("learner voice audio", "learner typed messages", "tutor captions and audio"),
    retention="none: no recording, no egress and no observability of media (VOX-D22)",
)

ROWS: tuple[RegistryRow, ...] = tuple(
    RegistryRow(entry, scopes=frozenset({"core"})) for entry in (FASTER_WHISPER_ENTRY, KOKORO_ENTRY, LIVEKIT_ENTRY)
)
"""What the registry would hold for the stack, as a migration would insert it (nothing does): `scopes` is the consent scope that the purpose
`lesson` needs (`PURPOSE_SCOPES`)."""


def entries() -> tuple[ProcessorEntry, ...]:
    return tuple(row.entry for row in ROWS)


def guard_for(entry: ProcessorEntry, *, endpoints: Iterable[str], region: str) -> ProcessorGuard:
    """The guard of an adapter built for one entry; `EndpointMismatch` (family) when it is configured for anything else."""
    return ProcessorGuard(entry, endpoints=tuple(endpoints), region=region)


def authorize(guard: ProcessorGuard, permit: ProcessorPermit | None) -> None:
    """Ask the permit for the purpose `lesson`, before anything is sent or loaded; `ProcessorNotPermitted` (voice's own) when it does not
    say yes."""
    if permit is None or not callable(getattr(permit, "permits", None)):
        raise ProcessorNotPermitted("a call to a processor carries a permit from the learner's gate")
    try:
        guard.call(permit, LESSON, _nothing)
    except FamilyNotPermitted as refusal:
        raise ProcessorNotPermitted(str(refusal)) from refusal


def _nothing() -> None:
    return None
