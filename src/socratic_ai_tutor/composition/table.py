"""The composition table (009 T094): for every topic that a context publishes, who consumes it, or the decision that nobody does yet;
for every job a spec names, whether the root registers it; and what each process mounts, and whose pages the portal serves.

A consumer or job that is `WIRED` is registered by `wiring.wire_relay` / `wire_scheduler` when its handler or body is supplied, and the
production profile refuses to start without it. One that is `WAITS` names the task of the owning context that builds what is missing
(`tests/integration/platform/test_composition.py` checks that the task exists in that context's tasks.md): the table never says "done"
for what is not. A topic with no consumer at all is a `NoConsumer` with its reason: a decision, not an omission."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from socratic_ai_tutor.platform.domain.outbox import OutboxSource


class Status(Enum):
    WIRED = "wired"  # an adapter exists in `handlers` / the job's body is a context function the root registers
    WAITS = "waits"  # the owning context's task builds the missing part; the root registers nothing until then


@dataclass(frozen=True)
class Consumer:
    name: str  # the delivery state's key on the relay: stable (a rename redelivers every row)
    context: str  # the package that owns the handler
    status: Status
    task: str | None = None  # for WAITS: `NNN-context Tnnn`, a task of tasks.md that builds what is missing


@dataclass(frozen=True)
class NoConsumer:
    reason: str
    task: str | None = None  # the task or decision record that says so, when there is one


@dataclass(frozen=True)
class TopicPlan:
    topic: str
    source: str  # the outbox table (a key of `SOURCES`), or `-` for a topic no table carries yet
    producer: str
    consumers: tuple[Consumer, ...] = ()
    no_consumer: NoConsumer | None = None


@dataclass(frozen=True)
class JobPlan:
    name: str
    context: str
    status: Status
    task: str | None = None


@dataclass(frozen=True)
class Process:
    name: str
    servers: tuple[str, ...]  # what it mounts or serves
    relay: bool
    scheduler: bool
    usage_recorder: bool
    pages: tuple[str, ...] = ()  # whose pages the portal serves: `guardian` (a minor's account), `learner` (their own; `004` T131, T133)


SOURCES: dict[str, OutboxSource] = {
    "tutoring.outbox": OutboxSource("tutoring.outbox"),
    "family.outbox": OutboxSource("family.outbox"),
}

TOPICS: tuple[TopicPlan, ...] = (
    TopicPlan("tutoring.evidence", "tutoring.outbox", "001", (Consumer("progress.evidence", "progress", Status.WIRED),)),
    TopicPlan("tutoring.lifecycle", "tutoring.outbox", "001", (
        Consumer("progress.lifecycle", "progress", Status.WIRED),
        Consumer("outcomes.exposure", "outcomes", Status.WAITS, "008-outcomes T094"),
    )),
    TopicPlan("tutoring.safety", "tutoring.outbox", "001", (Consumer("safety.incident", "safety", Status.WIRED),)),
    TopicPlan("family.consent", "family.outbox", "004", (Consumer("family.revocation", "family", Status.WAITS, "004-family T048"),)),
    TopicPlan("family.deletion", "family.outbox", "004", (Consumer("family.revocation", "family", Status.WAITS, "004-family T048"),)),
    TopicPlan("family.safety_ack", "family.outbox", "004", (Consumer("safety.acknowledgement", "safety", Status.WIRED),)),
)

# the outbox of a context that publishes through no table yet: recorded so that the completeness test does not read the silence as a pass
NO_TABLE: dict[str, NoConsumer] = {}

# every job the specs of the redefined contexts name, each under the task that schedules it (2026-12-03): `001`'s two (a session
# paused after two silent prompts and ended after seven days; the checkpoint threads of a closed session deleted after the
# retention: TUT-D14, TUT-D17), `002`'s weekly report and its two nightly audits, `003`'s nightly audit of the retrieval log,
# `004`'s nightly audit, and `008`'s two (the delay window of the protocol, and the expiry of an offer's record, which stays with
# the offer, dormant: OUT-D12, T094). A learner's local day is read in the body of a job (PLT-Q20), never in its schedule
JOBS: tuple[JobPlan, ...] = (
    JobPlan("tutoring.inactivity", "tutoring", Status.WAITS, "001-tutoring T102"),
    JobPlan("tutoring.checkpoint_retention", "tutoring", Status.WAITS, "001-tutoring T102"),
    JobPlan("progress.weekly_report", "progress", Status.WAITS, "002-learner-progress T037"),
    JobPlan("progress.audit_outbox", "progress", Status.WAITS, "002-learner-progress T037"),
    JobPlan("progress.audit_reports", "progress", Status.WAITS, "002-learner-progress T037"),
    JobPlan("curriculum.retrieval_audit", "curriculum", Status.WAITS, "003-curriculum T091"),
    JobPlan("family.nightly_audit", "family", Status.WAITS, "004-family T090"),
    JobPlan("outcomes.delay_window", "outcomes", Status.WAITS, "008-outcomes T094"),
    JobPlan("outcomes.offer_expiry", "outcomes", Status.WAITS, "008-outcomes T094"),
)

# the api process serves the portal, one application with the guardian's pages for a minor's account and the learner's own pages
# (an adult's account and settings, a minor's progress and AI notice); the talk screen and the voice socket are the voice
# gateway's, another process (006)
PROCESSES: tuple[Process, ...] = (
    Process("api", ("portal",), relay=True, scheduler=True, usage_recorder=True, pages=("guardian", "learner")),
    Process("voice-gateway", ("talk-screen", "voice"), relay=False, scheduler=False, usage_recorder=True),
)
