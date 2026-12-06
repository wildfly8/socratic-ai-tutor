"""FAM-P2 against the real gate, registry and consent flow: a vendor that moves, the guardian that has not re-consented, a
recording processor, and the rule that learner data reaches an adapter only with a token (GS-CONSENT-04)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from socratic_ai_tutor.family.application.audit import RegistryFinding, audit_registry
from socratic_ai_tutor.family.application.consent import ConsentDone
from socratic_ai_tutor.family.contracts import LESSON, GateToken, ProcessorGuard, ProcessorNotPermitted, RegistryRow
from tests.fixtures.family.world import LEARNER, MODEL, SHOWN, SPEECH, SPEECH_MOVED, World

CORE = frozenset({"core"})
MOVED = (SHOWN - {SPEECH.hash}) | {SPEECH_MOVED.hash}  # what the account holder must have accepted once the vendor has moved
SRC = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor"


class RecordingProcessor:
    """A fake processor: it records what it received and in which region it processes."""

    def __init__(self, region: str) -> None:
        self.region, self.received = region, []

    def receive(self, payload: str) -> str:
        self.received.append(payload)
        return "ok"


def adapter_for(entry, processor: RecordingProcessor) -> ProcessorGuard:
    return ProcessorGuard(entry, endpoints=entry.endpoints[:1], region=entry.region)


def send(world: World, guard: ProcessorGuard, processor: RecordingProcessor, payload: str, purpose: str = LESSON) -> str:
    with world.begin() as tx:
        token = world.gates.token(tx, LEARNER)
        return guard.call(token, purpose, lambda: processor.receive(payload))


@pytest.mark.invariant("FAM-P2", "integration")
def test_gs_consent_04_a_vendor_that_moves_receives_nothing_until_the_guardian_re_consents(make_world) -> None:
    world = make_world()
    scope, _ = world.family()
    learner = LEARNER
    world.new_learner(learner)
    scope = type(scope)(scope.guardian_id, frozenset({learner}))
    assert world.consent.grant(scope, learner, world.request(disclosure=world.consent.offer(CORE).required)) == ConsentDone(learner, 1, "granted")
    old_host, new_host = RecordingProcessor("region-a"), RecordingProcessor("region-b")
    old_guard = adapter_for(SPEECH, old_host)
    assert send(world, old_guard, old_host, "audio-1") == "ok" and old_host.received == ["audio-1"]

    world.registry.register(RegistryRow(SPEECH_MOVED, CORE))  # the vendor moves its processing: a new entry, not an edit
    world.registry.retire(SPEECH.hash)
    new_guard = adapter_for(SPEECH_MOVED, new_host)  # the adapter is reconfigured with the new entry
    with pytest.raises(ProcessorNotPermitted):
        send(world, new_guard, new_host, "audio-2")
    assert new_host.received == []  # nothing was sent: the lesson uses the disclosed fallback or pauses (GS-CONSENT-04)
    assert [r.learner_id for r in world.reconsent.scan()] == [learner] and world.notifier.asked == [(learner, frozenset({SPEECH_MOVED.hash}))]
    assert audit_registry(world.registry.rows(), [world.gate(learner)]) == (RegistryFinding("uncovered", learner, SPEECH_MOVED.hash),)

    refused = world.consent.update(scope, learner, world.request(disclosure=SHOWN))
    assert refused.code == "disclosure-incomplete"  # an old screen does not cover the new entry
    offer = world.consent.offer(CORE)
    assert offer.required == MOVED and SPEECH_MOVED.hash in offer.required and SPEECH.hash not in offer.required
    assert world.consent.update(scope, learner, world.request(disclosure=offer.required)) == ConsentDone(learner, 2, "updated")
    assert send(world, new_guard, new_host, "audio-3") == "ok" and new_host.received == ["audio-3"]
    assert audit_registry(world.registry.rows(), [world.gate(learner)]) == ()  # the disclosure covers the registry again
    with pytest.raises(ProcessorNotPermitted):
        send(world, old_guard, old_host, "audio-4")  # the old entry is no longer accepted: the account holder re-consented to the new one
    assert old_host.received == ["audio-1"] and world.reconsent.scan() == ()


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_consent_without_the_vision_scope_refuses_the_vision_adapter_and_a_revocation_refuses_everything(make_world) -> None:
    from tests.fixtures.family.world import VISION

    world = make_world()
    world.granted_learner(scopes=CORE, disclosure=SHOWN | {VISION.hash})
    camera = RecordingProcessor("region-c")
    guard = adapter_for(VISION, camera)
    with pytest.raises(ProcessorNotPermitted):
        send(world, guard, camera, "frame", "vision")
    from socratic_ai_tutor.family.domain.learner_gate import RevokeConsent, UpdateConsent

    world.command(LEARNER, UpdateConsent(frozenset({"core", "vision"}), SHOWN | {VISION.hash}, frozenset()))
    assert send(world, guard, camera, "frame", "vision") == "ok"
    world.command(LEARNER, RevokeConsent())
    with pytest.raises(ProcessorNotPermitted):
        send(world, guard, camera, "frame", "vision")
    assert camera.received == ["frame"]


@pytest.mark.invariant("FAM-P2", "integration")
def test_the_model_gateway_in_record_mode_sends_only_what_the_token_permits(make_world) -> None:
    """A stand-in for `platform.model_gateway`: it calls the guard with the request's own token and records every send."""
    world = make_world()
    world.granted_learner(disclosure=frozenset({MODEL.hash}))  # the account holder accepted the model provider, not the speech vendor
    model, speech = RecordingProcessor("region-a"), RecordingProcessor("region-a")
    sends = [("model", adapter_for(MODEL, model), model), ("speech", adapter_for(SPEECH, speech), speech)]
    outcomes = []
    for name, guard, processor in sends:
        try:
            outcomes.append((name, send(world, guard, processor, f"{name}-payload")))
        except ProcessorNotPermitted:
            outcomes.append((name, "refused"))
    assert outcomes == [("model", "ok"), ("speech", "refused")]
    assert model.received == ["model-payload"] and speech.received == []


# --- learner data reaches an adapter only with a token (the import contract, as a test until `.importlinter` has it) ----------

LEARNER_DATA_TYPES = {"Transcript", "RedactedText", "Frame", "Observation"}
TOKEN_TYPES = {"GateToken", "ProcessorPermit"}


def untokened_adapter_methods(source: str) -> list[str]:
    """Functions of an adapter module that take a learner-data type but no token or permit."""
    offences = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            annotations = {ast.unparse(a.annotation) for a in (*node.args.args, *node.args.kwonlyargs) if a.annotation}
            mentioned = {name for text in annotations for name in LEARNER_DATA_TYPES if name in text}
            if mentioned and not any(token in text for text in annotations for token in TOKEN_TYPES):
                offences.append(f"{node.name}({', '.join(sorted(mentioned))})")
    return offences


def test_the_check_finds_an_adapter_method_that_takes_learner_data_without_a_token() -> None:
    bad = "class A:\n    def send(self, text: Transcript) -> None: ...\n"
    good = "class A:\n    def send(self, text: Transcript, token: GateToken) -> None: ...\n    def hear(self, audio: bytes, *, permit: ProcessorPermit): ...\n"
    assert untokened_adapter_methods(bad) == ["send(Transcript)"]
    assert untokened_adapter_methods(good) == []


# A context whose adapter takes learner data without a token is listed here with its reason until it is fixed. `010-vision`'s partner
# client took a frame and left the permit check to its route; the scan found it on 2026-11-28 and INTEGRATION 1 (2026-11-29) cleared it:
# `NuanceClient.post_frame` now takes the token and checks it through a `ProcessorGuard` before any byte leaves. `006-voice` followed the
# same day (its stand-ins for the token, the permit and the entry became `family.contracts`' own; the speech adapter (the Azure one, removed 2026-12-03)
# was built for one registry entry through a `ProcessorGuard` and ask the token for the purpose `lesson` before any request is made:
# its contract tests, since removed). The scan is strict for every context now: empty on purpose, and a new entry
# here is a defect that has a date to be fixed by.
PENDING: dict[str, str] = {}
CONTEXTS = sorted(path.name for path in SRC.iterdir() if (path / "adapters").is_dir())


@pytest.mark.invariant("FAM-P2", "integration")
@pytest.mark.parametrize(
    "context",
    [pytest.param(name, marks=pytest.mark.xfail(reason=PENDING[name])) if name in PENDING else name for name in CONTEXTS],
)
def test_no_adapter_takes_learner_data_without_a_token(context: str) -> None:
    offences = []
    for path in sorted((SRC / context / "adapters").glob("*.py")):
        offences += [f"{path.relative_to(SRC)}: {item}" for item in untokened_adapter_methods(path.read_text(encoding="utf-8"))]
    assert offences == []


def test_the_scan_sees_the_voice_adapters() -> None:
    assert "voice" in CONTEXTS and list(SRC.glob("voice/adapters/*.py"))


# --- audio is bytes, and the scan above knows learner data by the name of its type: for the speech adapters the rule is checked on what
# --- they take (`006-voice`, the module that reaches the vendor): a public method that takes audio or a sentence to speak takes a permit too

SPEECH_DATA = re.compile(r"\b(bytes|VerifiedSpeech)\b")


def untokened_speech_methods(source: str) -> list[str]:
    """Public methods of a module that calls a vendor over `httpx` that take audio (`bytes`) or a `VerifiedSpeech` but no token or permit."""
    tree = ast.parse(source)
    imports_httpx = any(
        (isinstance(node, ast.Import) and any(alias.name.split(".")[0] == "httpx" for alias in node.names))
        or (isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "httpx")
        for node in ast.walk(tree)
    )
    offences = []
    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        for method in cls.body:
            if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) or method.name.startswith("_") or not imports_httpx:
                continue
            texts = [ast.unparse(a.annotation) for a in (*method.args.args, *method.args.kwonlyargs) if a.annotation]
            if any(SPEECH_DATA.search(text) for text in texts) and not any(token in text for text in texts for token in TOKEN_TYPES):
                offences.append(f"{cls.name}.{method.name}")
    return offences


def test_the_speech_check_finds_a_vendor_method_that_takes_audio_or_speech_without_a_permit() -> None:
    bad = "import httpx\nclass R:\n    async def recognize(self, pcm16: bytes, *, language: str): ...\n    async def stream(self, speech: VerifiedSpeech): ...\n"
    good = (
        "import httpx\nclass R:\n    async def recognize(self, pcm16: bytes, *, permit: ProcessorPermit): ...\n"
        "    async def _request(self, pcm16: bytes): ...\n    def configuration_hash(self) -> str: ...\n"
    )
    local = "class Store:\n    def put(self, key: str, data: bytes): ...\n"  # no vendor client: not an outbound adapter
    assert untokened_speech_methods(bad) == ["R.recognize", "R.stream"]
    assert untokened_speech_methods(good) == [] and untokened_speech_methods(local) == []


@pytest.mark.invariant("FAM-P2", "integration")
def test_every_public_method_of_the_speech_adapters_that_takes_audio_or_speech_takes_a_permit() -> None:
    """No speech vendor adapter is wired since 2026-12-03 (006 VOX-D13 withdrawn, VOX-Q17): the rule is checked on every voice adapter
    that exists, and on a synthetic adapter that breaks it, so that the scan is known to see what it is for."""
    for path in sorted((SRC / "voice" / "adapters").glob("*.py")):
        assert untokened_speech_methods(path.read_text(encoding="utf-8")) == [], path.name
    offender = "import httpx\n\nclass A:\n    async def recognize(self, pcm16: bytes):\n        pass\n"
    assert untokened_speech_methods(offender) == ["A.recognize"] or untokened_speech_methods(offender)


@pytest.mark.invariant("FAM-P2", "integration")
def test_a_token_that_was_read_before_the_re_consent_does_not_cover_the_transfer_after_it(make_world) -> None:
    world = make_world()
    world.granted_learner(disclosure=frozenset({SPEECH.hash}))
    processor = RecordingProcessor("region-a")
    guard = adapter_for(SPEECH, processor)
    tx = world.begin()
    old: GateToken = world.gates.token(tx, LEARNER)
    tx.commit()
    from socratic_ai_tutor.family.domain.learner_gate import UpdateConsent

    world.command(LEARNER, UpdateConsent(CORE, frozenset(), frozenset()))  # the guardian takes the processor out of their disclosure
    with pytest.raises(ProcessorNotPermitted):
        guard.call(old, LESSON, lambda: processor.receive("late"))  # a token of an ended transaction
    assert processor.received == []
    assert send_or_refused(world, guard, processor) == "refused"


def send_or_refused(world: World, guard: ProcessorGuard, processor: RecordingProcessor) -> str:
    try:
        return send(world, guard, processor, "fresh")
    except ProcessorNotPermitted:
        return "refused"
