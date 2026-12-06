"""The contexts that are swapped by now (INTEGRATION 1), wired to one real learner gate of `004-family`, for the scenarios that cross
them: the family context's gate, consent flow and purge job (in memory or on PostgreSQL), the progress consumer and its store, the
vision route with its gate reader and the Nuance adapter over a fake transport, `005-safety`'s escalation commit, and the voice
gateway (the real hub and endpointing, a recording stand-in for the speech vendor (an open decision, 006 VOX-Q17), `GatePermits` and the audio store over the
family gate). What is not swapped stays out: `001-tutoring`, whose lesson is only a lease taken through the gate here. A guardian with
consent for `core`, `audio` and `vision` and two learners (the second is the sibling whose data must be left alone). Synthetic data
only: invented ids, no frame, no recording, no network, no real learner."""

from __future__ import annotations

import asyncio
import itertools
import json
import threading
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

from socratic_ai_tutor.family.application.consent import ConsentDone, ConsentPolicy
from socratic_ai_tutor.family.contracts import LESSON, ProcessorEntry, ProcessorGuard, ProcessorPermit, RegistryRow
from socratic_ai_tutor.family.contracts import ProcessorNotPermitted as FamilyNotPermitted
from socratic_ai_tutor.progress.adapters.family import FamilyGate, ProgressPurgeTarget
from socratic_ai_tutor.progress.adapters.memory import InMemoryProgressStore
from socratic_ai_tutor.progress.application.consumer import DeliveryResult, EvidenceConsumer
from socratic_ai_tutor.progress.application.intake import ConfiguredZone
from socratic_ai_tutor.progress.domain.evidence import Evidence, SessionFact
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.safety.application.notifier import EscalationCommit
from socratic_ai_tutor.safety.contracts import Escalation
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.shared.scope import GuardianScope
from socratic_ai_tutor.vision.adapters.family_gate import FamilyGateReader
from socratic_ai_tutor.vision.adapters.nuance import ENTRY, nuance_adapter
from socratic_ai_tutor.vision.application.route import VisionRoute
from socratic_ai_tutor.vision.domain.session import VisionSession
from socratic_ai_tutor.voice.adapters.audio_store import AudioPurgeTarget, LearnerObjectStore, audio_store_for
from socratic_ai_tutor.voice.adapters.energy_vad import EnergyVad
from socratic_ai_tutor.voice.adapters.family_gate import GatePermits
from socratic_ai_tutor.voice.application.gateway import GatewayConfig, GatewayHub, TabletConnection
from socratic_ai_tutor.voice.application.ports import ProcessorNotPermitted
from socratic_ai_tutor.voice.contracts import DEFAULT_END_SILENCE_MS
from socratic_ai_tutor.voice.domain.recognition import Hypothesis, Recognition, RecognitionStatus
from socratic_ai_tutor.voice.domain.speech import VerifiedSpeech
from tests.fixtures.family.world import SPEECH as SPEECH_ENTRY
from tests.fixtures.family.world import World, registry_rows
from tests.integration.progress.harness import closed_row, evidence_row
from tests.integration.progress.pg_world import PgWorld
from tests.integration.vision.rig import LABELS, FakeCamera, FakeClock, synthetic_frame
from tests.integration.voice.gateway_rig import FakeTabletSocket, LoopbackTutoring, TokenVerifier, eventually, push, quiet, tone
from tests.integration.voice.harness import InMemoryObjects
from tests.property.progress.strategies import ZONE

CORE_AND_VISION = frozenset({"core", "vision"})
ALL_SCOPES = frozenset({"core", "audio", "vision"})
CORE_AND_AUDIO = frozenset({"core", "audio"})
SPEECH = b"\x01\x00" * 160 * 8  # what the synthetic vendor streams back for a sentence
ANSWER = {"partner": "nuance", "model_version": "m-1", "frame_time": 0.0, "detections": [{"name": "face", "score": 0.9}]}


@dataclass(frozen=True)
class VendorCall:
    """One request that reached the speech vendor: the kind of call and the host it went to."""

    kind: str  # "recognition" or "synthesis"
    host: str


class Vendor:
    """A stand-in for the speech vendor as the gateway would reach it, for one learner's tablet: every call that arrives is recorded, and an
    answer can be kept waiting (`hold`: a call in flight, with the learner's audio already gone). The real vendor is an open decision (VOX-Q17)."""

    def __init__(self, host: str) -> None:
        self.host = host
        self.requests: list[VendorCall] = []
        self.hold: asyncio.Event | None = None
        self.in_call = threading.Event()

    async def call(self, kind: str) -> None:
        self.requests.append(VendorCall(kind, self.host))
        self.in_call.set()
        if self.hold is not None:
            await self.hold.wait()

    @property
    def heard(self) -> int:
        """How many utterances of the learner reached the vendor."""
        return sum(1 for request in self.requests if request.kind == "recognition")

    @property
    def spoke(self) -> int:
        """How many sentences of the tutor reached the vendor."""
        return len(self.requests) - self.heard


class VendorRecognizer:
    """The recognizer port over the stand-in vendor, built for one registry entry and asking the permit before any call, as an adapter does."""

    def __init__(self, vendor: Vendor, entry: ProcessorEntry) -> None:
        self._vendor = vendor
        self._guard = ProcessorGuard(entry, endpoints=entry.endpoints, region=entry.region)

    async def recognize(self, pcm16: bytes, *, sample_rate: int, permit: ProcessorPermit, keyterms=()) -> Recognition:
        try:
            self._guard.call(permit, LESSON, lambda: None)
        except FamilyNotPermitted as refusal:
            raise ProcessorNotPermitted("recognition: the consent in force does not permit the speech vendor") from refusal
        await self._vendor.call("recognition")
        return Recognition(RecognitionStatus.RECOGNIZED, (Hypothesis("brave", "Brave.", 0.91), Hypothesis("brain", "Brain.", 0.42)))


class VendorSynthesizer:
    """The synthesizer port over the stand-in vendor, with the same guard."""

    def __init__(self, vendor: Vendor, entry: ProcessorEntry) -> None:
        self._vendor = vendor
        self._guard = ProcessorGuard(entry, endpoints=entry.endpoints, region=entry.region)

    async def stream(self, speech: VerifiedSpeech, *, permit: ProcessorPermit):
        try:
            self._guard.call(permit, LESSON, lambda: None)
        except FamilyNotPermitted as refusal:
            raise ProcessorNotPermitted("synthesis: the consent in force does not permit the speech vendor") from refusal
        await self._vendor.call("synthesis")
        yield SPEECH

    async def synthesize(self, speech: VerifiedSpeech, *, permit: ProcessorPermit) -> bytes:
        return b"".join([chunk async for chunk in self.stream(speech, permit=permit)])


class Voice:
    """The voice gateway of one learner's tablet: the real hub, voice detection and endpointing, the stand-in vendor adapters, the real `GatePermits` and audio store over `004`'s gate for that learner, and a loopback tutoring service. The audio store
    is chosen at connect, from the gate, the way a composition root would (VOX-I3 S2)."""

    def __init__(self, world: World, learner: str, objects: InMemoryObjects, number: int, entry: ProcessorEntry | None = None) -> None:
        self.world, self.learner, self.session = world, learner, f"session-{number}"
        self.token = f"tok-{number}"
        entry = entry or SPEECH_ENTRY
        self.vendor, self.tutoring = Vendor(entry.endpoints[0]), LoopbackTutoring()
        self.gate = world.gates.audio_gate(learner)
        numbers = itertools.count(1)
        self.hub = GatewayHub(
            verifier=TokenVerifier({self.token: self.session}),
            tutoring_for=lambda session: self.tutoring,
            recognizer=VendorRecognizer(self.vendor, entry),
            synthesizer=VendorSynthesizer(self.vendor, entry),
            permit_for=lambda session: GatePermits(self.gate),
            audio_for=lambda session, connection: audio_store_for(
                self.gate, LearnerObjectStore(objects, learner), granted_at_connect=self.audio_granted_now()),
            new_utterance_id=lambda: f"utt-{number}-{next(numbers)}",
            redact=lambda text: text,
            clock=time.monotonic,
            new_vad=EnergyVad,
            config=GatewayConfig(retry_interval_s=0.05, open_timeout_s=2.0),
        )
        self.tutoring.hub = self.hub
        self.connection: TabletConnection | None = None
        self.socket = FakeTabletSocket()

    def audio_granted_now(self) -> bool:
        with self.gate.transaction() as token:
            return token.consent_granted and "audio" in token.scopes

    @property
    def runner(self):
        assert self.connection is not None and self.connection.runner is not None
        return self.connection.runner

    async def connect(self, connection_id: str = "conn-1") -> Voice:
        """The tablet opens its connection: `hello`, the epoch from the tutoring service, and the audio store of that moment."""
        self.socket = FakeTabletSocket()
        self.connection = self.hub.connect(self.socket)
        await self.connection.on_text(json.dumps({"type": "hello", "session_token": self.token, "connection_id": connection_id}))
        return self

    async def learner_says(self) -> None:
        """The learner speaks for 0.4 s and is then quiet for a little longer than the gateway's silence window (VOX-D23): the utterance ends,
        and the call to the vendor is made (or refused)."""
        assert self.connection is not None
        await push(self.connection, quiet(300))
        await push(self.connection, tone(400))
        await push(self.connection, quiet(DEFAULT_END_SILENCE_MS + 100))

    @property
    def delivered(self) -> int:
        """How many different utterances reached the tutoring service (a delivery is retried until it is acknowledged)."""
        return len({message["utterance_id"] for message in self.tutoring.of_type("transcript_final")})

    async def tutor_says(self, text: str = "Can you say brave?", event: str = "e-1") -> None:
        await self.tutoring.speak(self.session, text, event=event)
        await eventually(lambda: not self.runner.speaking, timeout_s=5)

    async def close(self) -> None:
        if self.connection is not None:
            await self.connection.on_close()


class Staged:
    """An outbox whose rows exist only once the transaction that wrote them has committed (`Tx.after_commit`)."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, dict[str, Any]]] = []

    def add(self, tx: Any, topic: str, payload: Any) -> None:
        tx.after_commit(lambda seq: self.rows.append((topic, dict(payload))))


@dataclass
class Stack:
    backend: str
    family: World
    guardian: GuardianScope
    learners: list[str]
    store: Any  # the progress store: in memory, or `PgProgressStore` as the application role
    consumer: EvidenceConsumer
    gate: FamilyGate
    purge_target: ProgressPurgeTarget
    route: VisionRoute
    clock: FakeClock
    camera: FakeCamera
    sent: list[bytes]
    outbox: Staged
    escalation: EscalationCommit
    objects: InMemoryObjects  # the object store of the audio, for every learner
    audio_purge_target: AudioPurgeTarget
    voices: dict[str, Voice] = field(default_factory=dict)
    session_epoch: list[int] = field(default_factory=lambda: [1])  # what `001` says the connection's lesson epoch is
    hold: list[asyncio.Event | None] = field(default_factory=lambda: [None])  # a transport that waits for it: a call in flight
    in_call: Any = None  # a threading.Event set when a frame is with the partner
    _close: Callable[[], None] = lambda: None
    _pg: PgWorld | None = None

    @property
    def learner(self) -> str:
        return self.learners[0]

    @property
    def sibling(self) -> str:
        return self.learners[1]

    def voice(self, learner: str | None = None, entry: ProcessorEntry | None = None) -> Voice:
        """The voice gateway of the learner's tablet (the first learner's by default), built on first use; `entry` is the registry entry
        the gateway is deployed with (the family fixture's speech entry unless a scenario says the vendor moved)."""
        who = learner or self.learner
        if who not in self.voices:
            self.voices[who] = Voice(self.family, who, self.objects, len(self.voices) + 1, entry)
        return self.voices[who]

    def run(self, scenario: Coroutine[Any, Any, None]) -> None:
        """Runs a scenario on a loop of its own and closes the voice gateways it opened, whatever happened."""

        async def guarded() -> None:
            try:
                await scenario
            finally:
                for voice in self.voices.values():
                    await voice.close()

        asyncio.run(guarded())

    def consent(self, scopes: frozenset[str] = ALL_SCOPES, *, evidence: str = "form-synthetic-1") -> Any:
        """A consent request that shows the guardian everything the scopes need (the registry's `required`)."""
        return self.family.request(scopes, disclosure=self.family.consent.offer(scopes).required, evidence=evidence)

    async def deliver(self, *records: Evidence | SessionFact, learner: str | None = None) -> list[DeliveryResult]:
        who = learner or self.learner
        return [await self.consumer.handle(closed_row(r, learner=who) if isinstance(r, SessionFact) else evidence_row(r, learner=who))
                for r in records]

    async def progress_of(self, learner: str | None = None) -> LearnerProgress:
        async with self.store.begin(learner or self.learner, read_only=True) as tx:
            return await tx.load()

    def unsafe_response(self, event_id: str, learner: str | None = None) -> None:
        """`001`'s commit of an unsafe response, as far as safety's part of it goes: the block and the row, in one transaction."""
        who = learner or self.learner
        with self.family.begin(30, who) as tx:
            self.escalation.record(tx, Escalation(f"sess-{event_id}", who, event_id, f"v-{event_id}", E.ABUSE))

    async def open_camera(self, frames: int = 3) -> None:
        """The client obeys `camera_on` and sends frames."""
        await self.route.open_camera()
        for number in range(frames):
            await self.clock.advance(0.1)
            await self.route.on_frame(synthetic_frame(number))

    def close(self) -> None:
        self._close()


def build(backend: str, pg_database: Any = None) -> Stack:
    rows = (*registry_rows(), RegistryRow(ENTRY, frozenset({"vision"})))  # the registry lists the partner the adapter is built for
    options = {"rows": rows, "policy": ConsentPolicy(vision_gate_open=True)}  # the family's own switch, in a test world
    pg: PgWorld | None = None
    if backend == "pg":
        pg = PgWorld(pg_database, app_role=True, audit_role=True, family_options=options)
        asyncio.run(pg.setup(grant=False))
        world, store, consumer, gate = pg.family, pg.store, pg.consumer, pg.gate
    else:
        world = World(**options)
        gate = FamilyGate(world.gates, lambda who: world.begin(30, who))
        store = InMemoryProgressStore(gate)
        consumer = EvidenceConsumer(store, ConfiguredZone(ZONE))
    guardian, learners = world.family(learners=2)
    for learner in learners:
        done = world.consent.grant(guardian, learner, world.request(ALL_SCOPES, disclosure=world.consent.offer(ALL_SCOPES).required))
        assert done == ConsentDone(learner, 1, "granted"), done
    clock, camera, sent, outbox = FakeClock(), FakeCamera(), [], Staged()
    objects = InMemoryObjects()
    stack = Stack(backend, world, guardian, learners, store, consumer, gate, ProgressPurgeTarget(consumer), None,  # type: ignore[arg-type]
                  clock, camera, sent, outbox, EscalationCommit(world.gates, outbox), objects,
                  AudioPurgeTarget(objects, world.gates.audio_gate))
    stack.in_call = threading.Event()

    async def transport(data: bytes) -> dict[str, Any]:
        sent.append(data)
        stack.in_call.set()
        if stack.hold[0] is not None:
            await stack.hold[0].wait()
        return ANSWER

    reader = FamilyGateReader(world.gates, lambda who: world.begin(30, who), learners[0], gate_open=lambda: True,
                              session_epoch=lambda: stack.session_epoch[0])
    numbers = itertools.count(1)
    stack.route = VisionRoute(VisionSession(1, LABELS), gate=reader, partner=nuance_adapter(transport, endpoints=ENTRY.endpoints, region=ENTRY.region),
                              camera=camera, clock=clock, new_frame_id=lambda: f"frame-{next(numbers)}")
    stack._pg = pg
    stack._close = pg.close if pg is not None else (lambda: None)
    return stack
