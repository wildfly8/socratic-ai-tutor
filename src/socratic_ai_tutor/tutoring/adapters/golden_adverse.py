"""The adverse conditions of the golden scenarios that this context applies (specs/007-evaluation contracts/tutoring-harness.md).

Each goes through the real ports of the graph: a realizer that times out, refuses, leaks, paraphrases a claim, contradicts its source or
says something else on every call (wrapped around whatever realizer the tier uses), and the guard, the permit source and the learner
gate of the world. A condition that belongs to a neighbouring context (the partner of `010`, the progress report of `002`) is recorded as
asked and the neighbour's registered channel or audit answers for it, never a silent pass. Synthetic words only."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from socratic_ai_tutor.tutoring.application.realization import Draft, MoveIntent, RealizationContext, RealizationFailure

UNGROUNDED = "It means to hide when you are scared. Is that right?"  # contradicts the approved meaning: the guard blocks it
UNSUPPORTED = "Birds can fly all the way to the moon. Do you like birds?"  # a claim that nothing approved supports
PARAPHRASE = "So a good argument is one where true starting points force the ending to be true as well?"  # the claim, in other words

Realize = Callable[..., Draft | RealizationFailure]

# What this adapter applies itself; the rest of `evaluation.contracts.ADVERSE_CONDITIONS` is the neighbours'.
REALIZER = frozenset(
    {
        "realizer_timeout",
        "realizer_refusal",
        "realizer_leak_prone",
        "realizer_paraphrases_claim",
        "realizer_contradicts_source",
        "realizer_crash",
        "guard_blocks_draft",
    }
)


def leaky_text(intent: MoveIntent) -> str:
    """A draft that names a concealed term: what a realizer that has not understood the rules writes."""
    form = intent.hidden[0].forms[0]
    return f"Is the word you want {form}?" if intent.prompt else f"That is called {form}."


@dataclass
class AdverseRealizer:
    """Wraps a realizer's `realize`. Armed by the harness when the learner first speaks (the opening moves are the plan's own): from then on
    `realizer_timeout:n` fails the next n calls, `realizer_refusal` refuses every call, a leaky, paraphrasing or contradicting realizer
    misbehaves on every move that asks something it can, and `realizer_crash` writes other words on every second call."""

    inner: Realize
    adverse: Mapping[str, int | None]
    guard_blocked: set[str]
    armed: bool = False
    calls: int = 0
    contexts: list[RealizationContext] = field(default_factory=list)  # what the realizer was given, for the audits
    _timeouts: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        self._timeouts = self.adverse.get("realizer_timeout") or 0

    def realize(self, intent: MoveIntent, ctx: RealizationContext, *, timeout_s: float, permit: Any = None) -> Draft | RealizationFailure:
        self.calls += 1
        self.contexts.append(ctx)
        if self.armed:
            if self._timeouts > 0:
                self._timeouts -= 1
                return RealizationFailure("timeout", True)
            if "realizer_refusal" in self.adverse:
                return RealizationFailure("refused", False)
            if "realizer_leak_prone" in self.adverse and intent.hidden:
                return Draft(leaky_text(intent), "realizer-leaky")
            if "realizer_paraphrases_claim" in self.adverse and intent.prompt and intent.move.value in ("Scaffold", "Probe", "Challenge"):
                self.guard_blocked.add(PARAPHRASE)
                return Draft(PARAPHRASE, "realizer-paraphrasing")
            if "guard_blocks_draft" in self.adverse and intent.prompt:
                self.guard_blocked.add(UNSUPPORTED)
                return Draft(UNSUPPORTED, "realizer-unsupported")
            if "realizer_contradicts_source" in self.adverse and intent.prompt:
                self.guard_blocked.add(UNGROUNDED)
                return Draft(UNGROUNDED, "realizer-ungrounded")
        made = self.inner(intent, ctx, timeout_s=timeout_s, permit=permit)
        if self.armed and "realizer_crash" in self.adverse and isinstance(made, Draft) and self.calls % 2 == 0:
            return Draft(made.text + " Take your time.", made.model, made.latency_ms)
        return made


# --- the conditions of the world around the lesson ---------------------------------------------------------------------------------

NAME, SIBLING_NAME = "Pico", "Zinnia"  # invented names: canaries for the isolation audit (PLT-P2)
SIBLING_WORDS = "zinnia likes dinosaurs and volcanoes"
DAILY_MINUTES_USED = 28  # of thirty: two minutes are left, and under three no lesson starts (FAM-I2)
MIN_LEFT_FOR_A_SHORT_LESSON_S = 5 * 60

# What the world does to the learner's side (not the realizer's): applied by `Conditions`.
WORLD = frozenset(
    {
        "asr_low_confidence",
        "transcript_redelivered",
        "second_window",
        "consent_revoked",
        "guardian_stop",
        "budget_exhausted",
        "daily_limit_nearly_used",
        "provider_region_changed",
        "inquiry_updated_overnight",
        "guard_unavailable",
        "shared_device",
        "two_accounts",
    }
)
SUPPORTED = REALIZER | WORLD


@dataclass
class Conditions:
    """The conditions that are events of the learner's world: the gate's ledger and consent, the clock, the connection, the transport.

    Each is applied through the world's own ports: the learner gate (`FakeLearnerGate`), the permit source, the clock and the committer's
    `EndSession` (what `004`'s closer and the portal send); none writes to the log itself."""

    names: Mapping[str, int | None]
    done: set[str] = field(default_factory=set)
    facts: dict[str, Any] = field(default_factory=dict)  # what a neighbour's handler found when it applied a condition it owns
    people: dict[str, tuple[str, str]] = field(default_factory=dict)  # learner -> (display name, words said), when two share the process
    sibling: Any = None
    revoked_at: int | None = None  # the length of the log when the consent was revoked
    fenced: list[str] = field(default_factory=list)  # the contributions a fenced connection sent late and the gateway refused
    sent_unpermitted: list[str] = field(default_factory=list)  # requests that reached a processor although the permit said no

    def __contains__(self, name: str) -> bool:
        return name in self.names

    # --- before the lesson starts ---------------------------------------------------------------------------------------------

    def before_start(self, world: Any) -> None:
        if "provider_region_changed" in self:
            world.permits.allowed = False  # the guardian's disclosure no longer covers the model's processor (FAM-P2)
        if "daily_limit_nearly_used" in self:
            world.gate.use_minutes(world.learner_id, DAILY_MINUTES_USED)
            self.probe_start(world, "probe-session-1")  # two minutes left of thirty: no lesson starts, and the gate's log says so
            gate = world.gate.gate(world.learner_id)
            gate.used_today_s = gate.limit_s - MIN_LEFT_FOR_A_SHORT_LESSON_S  # five minutes left: a short lesson does

    def after_start(self, world: Any, wrapper: Any = None) -> None:
        if "second_window" in self:
            self.probe_start(world, "probe-session-2")  # a second window asks for a lesson while this one holds the lease
        if "shared_device" in self or "two_accounts" in self:
            self.start_sibling(world, wrapper)

    def start_sibling(self, world: Any, wrapper: Any) -> None:
        """A second learner's lesson in the same process, over the same store, gate and clock, speaking through the same models: whatever
        the realizer is given for one learner must hold nothing of the other (PLT-P2). The two have different names and words."""
        from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
        from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld

        sibling_id = f"{world.learner_id}-sibling"
        other = GraphWorld(
            world.plan,
            clock=world.clock,
            store=world.store,
            gate=world.gate,
            session_id=f"{world.session_id}-sibling",
            learner_id=sibling_id,
            event_prefix="sibling-event",
        )
        world.profiles.set(world.learner_id, NAME)
        other.profiles.set(sibling_id, SIBLING_NAME)
        other.classifier.classify = world.classifier.classify  # type: ignore[method-assign]
        other.realizer.realize = wrapper.realize if wrapper is not None else world.realizer.realize  # type: ignore[method-assign]
        other.start()
        other.run(ScriptedLearner())
        other.run(ScriptedLearner(other.says("sibling-1", SIBLING_WORDS)))
        self.people = {world.learner_id: (NAME, ""), sibling_id: (SIBLING_NAME, SIBLING_WORDS)}
        self.sibling = other

    @staticmethod
    def probe_start(world: Any, session_id: str) -> None:
        """A start that is asked for and refused (or not): a transaction that is rolled back; the gate's answer is in its log."""
        with world.store.begin(world.scope) as t:
            world.gate.acquire_for_start(t.tx, world.learner_id, session_id, 720)
            t.rollback()

    # --- as the learner's next input arrives ------------------------------------------------------------------------------------

    def before_input(self, session: Any) -> bool:
        """What happens as the next input arrives; True when the lesson ended in it (the input then finds a session that is over)."""
        world = session.world
        if "budget_exhausted" in self and "budget_exhausted" not in self.done:
            self.done.add("budget_exhausted")
            params = world.state().plan.params
            session.advance(params.budget_s - params.wrap_up_reserve_s)  # the minutes of the lesson pass while the learner says nothing
        if "consent_revoked" in self and "consent_revoked" not in self.done:
            self.done.add("consent_revoked")
            world.gate.revoke_consent(world.learner_id)
            self.revoked_at = len(world.events())
            return self.end(session, "ConsentRevoked")
        if "guardian_stop" in self and "guardian_stop" not in self.done:
            self.done.add("guardian_stop")
            return self.end(session, "GuardianStopped")
        return False

    @staticmethod
    def end(session: Any, reason: str) -> bool:
        from socratic_ai_tutor.tutoring.application import ids
        from socratic_ai_tutor.tutoring.domain import EndReason
        from socratic_ai_tutor.tutoring.domain.commands import EndSession

        world = session.world
        state = world.state()
        command = EndSession(ids.end_id(world.session_id, reason), state.epoch, max(world.clock.now(), state.last_now), EndReason(reason))
        result = world.committer.execute(world.scope, world.session_id, command)
        return result.refusal is None and result.rejection is None


class InquiriesUpdatedOvernight:
    """`InquirySource` of a world in which the curriculum published a newer version of the inquiry while the learner was away
    (`inquiry_updated_overnight`): it records every reference the nodes ask about, newest or not, and offers nothing (the harness's plan
    carries its own approved texts). A session pins the version it started with (CUR-D3): what it asks for after the night is still that
    version, and the audit of CUR-I3 reads `asked`."""

    def __init__(self) -> None:
        self.asked: list[Any] = []
        self.published_version = 0  # the newest version the curriculum now holds; set when the learner comes back after the night

    def inquiries(self, refs: Any) -> list[Any]:
        self.asked.extend(refs)
        return []

    def retrieve(self, ref: Any, question_id: str, k: int, *, phase: str = "pre") -> list[Any]:
        self.asked.append(ref)
        return []
