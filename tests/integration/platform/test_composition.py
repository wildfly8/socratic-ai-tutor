"""The composition table and its completeness (specs/009-platform T094, T053; plan.md "How a process starts"): every topic that a context
publishes has a registered consumer or a recorded decision that it has none; every job a spec names is registered or waits on a task that exists;
the root registers exactly what the table says is wired; and a production profile starts with no development fake. No database is needed: the
relay and the scheduler run over the in-memory doubles. Synthetic data only."""

from __future__ import annotations

import asyncio
import importlib
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from socratic_ai_tutor.composition import handlers as row_handlers
from socratic_ai_tutor.composition.table import JOBS, NO_TABLE, PROCESSES, SOURCES, TOPICS, Status
from socratic_ai_tutor.composition.wiring import Incomplete, RecordingHandler, profile_problems, wire_relay, wire_scheduler
from socratic_ai_tutor.family.adapters.http_portal import PortalConfig
from socratic_ai_tutor.family.adapters.http_portal_auth import FakeGuardianAuthenticator
from socratic_ai_tutor.family.adapters.http_portal_texts import PortalTextCatalog
from socratic_ai_tutor.platform.adapters.memory_jobs import MemoryJobStore
from socratic_ai_tutor.platform.application.jobs import Job, Scheduler
from socratic_ai_tutor.platform.application.relay import Relay
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxRow
from socratic_ai_tutor.platform.domain.outbox import RetryPolicy
from socratic_ai_tutor.platform.domain.schedule import Every
from socratic_ai_tutor.shared.clock import ManualClock
from tests.unit.platform.doubles import MemoryRelayStore

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "socratic_ai_tutor"
PUBLISHERS = ("tutoring", "family")  # the contexts whose contracts name the topics of an outbox table
ADAPTERS = {"progress.evidence": "progress", "progress.lifecycle": "progress", "safety.incident": "incident",
            "safety.acknowledgement": "acknowledgement"}
TASK = re.compile(r"^(?P<spec>\d{3}-[a-z-]+) (?P<id>T\d{3}[a-z]?)$")


def topics_in_contracts() -> set[str]:
    found: set[str] = set()
    for context in PUBLISHERS:
        module = importlib.import_module(f"socratic_ai_tutor.{context}.contracts")
        text = (SRC / context / "contracts" / "events.py").read_text(encoding="utf-8")
        for name in re.findall(r"^(TOPIC_[A-Z_]+) =", text, re.MULTILINE):
            value = getattr(module, name, None) or getattr(importlib.import_module(f"socratic_ai_tutor.{context}.contracts.events"), name)
            found.add(value)
    return found


def topics_in_tables() -> dict[str, str]:
    """`topic -> outbox table` from the CHECK constraint of each context's own outbox table."""
    found: dict[str, str] = {}
    for sql in sorted(SRC.glob("*/adapters/migrations/0001_*.sql")):
        for table, check in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+\.outbox) \(.*?CHECK \(topic IN \((.*?)\)\)", sql.read_text(encoding="utf-8"), re.DOTALL):
            for topic in re.findall(r"'([a-z_.]+)'", check):
                found[topic] = table
    return found


def wired_handlers() -> dict[str, Any]:
    return {c.name: RecordingHandler() for plan in TOPICS for c in plan.consumers if c.status is Status.WIRED}


def relay() -> Relay:
    return Relay(MemoryRelayStore(), ManualClock(), policy=RetryPolicy(max_attempts=2, base_delay_s=1.0))


async def nothing() -> None:
    return None


# --- the table is complete ---------------------------------------------------------------------------------------------------------------


def test_every_topic_a_context_publishes_is_in_the_table_with_a_consumer_or_a_recorded_decision() -> None:
    published = topics_in_contracts() | set(topics_in_tables())
    planned = {plan.topic for plan in TOPICS}
    assert published == planned, (sorted(published - planned), sorted(planned - published))
    for plan in TOPICS:
        assert bool(plan.consumers) != (plan.no_consumer is not None), f"{plan.topic}: a consumer or a decision, not both and not neither"
        assert plan.source in SOURCES and plan.producer


def test_the_tables_source_of_every_topic_is_the_outbox_table_that_carries_it() -> None:
    carried = topics_in_tables()
    for plan in TOPICS:
        assert carried[plan.topic] == plan.source, plan.topic


def test_a_context_that_publishes_through_no_table_is_a_recorded_decision() -> None:
    assert not NO_TABLE and not list((SRC / "safety").glob("adapters/migrations/*outbox*"))  # no context publishes through no table since 2026-12-03
    assert not any("safety.outbox" in path.read_text(encoding="utf-8") for path in SRC.glob("safety/adapters/migrations/*.sql"))


def tasks_of(spec: str) -> str:
    return (ROOT / "specs" / spec / "tasks.md").read_text(encoding="utf-8")


def every_task_reference() -> Iterator[str]:
    for plan in TOPICS:
        for consumer in plan.consumers:
            if consumer.status is Status.WAITS:
                yield consumer.task or ""
        if plan.no_consumer is not None and plan.no_consumer.task:
            yield plan.no_consumer.task
    yield from (job.task or "" for job in JOBS if job.status is Status.WAITS)
    yield from (d.task for d in NO_TABLE.values() if d.task)


def test_what_waits_names_a_task_of_its_owning_context_that_exists() -> None:
    if not (ROOT / "specs").is_dir():
        pytest.skip("the mutation runs copy `src` and `tests` only: the task lists are read where the repository is")
    for reference in every_task_reference():
        match = TASK.fullmatch(reference)
        assert match, f"{reference!r}: a waiting consumer or job names `NNN-context Tnnn`"
        assert re.search(rf"^- \[[ x]\] {match['id']}\b", tasks_of(match["spec"]), re.MULTILINE), reference


def test_a_wired_consumer_or_job_waits_on_nothing_and_a_waiting_one_names_its_task() -> None:
    for plan in TOPICS:
        for consumer in plan.consumers:
            assert (consumer.status is Status.WAITS) == (consumer.task is not None), consumer.name
            if consumer.status is Status.WIRED:  # the adapter the root wraps the context's consumer in
                assert hasattr(row_handlers, ADAPTERS[consumer.name]), consumer.name
    for job in JOBS:
        assert (job.status is Status.WAITS) == (job.task is not None), job.name


# what the task that schedules a job says about it (lower case): a task that is renumbered, or reworded into another one's work, fails here
JOB_WORDS = {
    "tutoring.inactivity": ("inactivity",), "tutoring.checkpoint_retention": ("checkpoint-retention",),
    "progress.weekly_report": ("weekly report",), "progress.audit_outbox": ("audit_outbox",), "progress.audit_reports": ("audit_reports",),
    "curriculum.retrieval_audit": ("nightly job", "retrieval"), "family.nightly_audit": ("nightly job",),
    "outcomes.delay_window": ("delaywindowjob",), "outcomes.offer_expiry": ("expire_due",),
}


def task_text(reference: str) -> str:
    match = TASK.fullmatch(reference)
    assert match, reference
    found = re.search(rf"^- \[[ x]\] {match['id']}\b.*?(?=^- \[|^## |\Z)", tasks_of(match["spec"]), re.MULTILINE | re.DOTALL)
    assert found, reference
    return found.group(0).lower()


def test_every_job_a_spec_names_is_in_the_table() -> None:
    names = {job.name for job in JOBS}
    assert names == set(JOB_WORDS), "a job added to the table is added here with the words of the task that schedules it"
    assert not [job.name for job in JOBS if job.name.startswith("class.")]  # the class jobs left with the group program (2026-12-03)
    assert {job.context for job in JOBS} == {"tutoring", "progress", "curriculum", "family", "outcomes"}  # the contexts whose specs schedule work


def test_each_job_names_the_task_that_schedules_it_and_that_task_speaks_of_it() -> None:
    if not (ROOT / "specs").is_dir():
        pytest.skip("the mutation runs copy `src` and `tests` only: the task lists are read where the repository is")
    for job in JOBS:
        text = task_text(job.task or "")
        assert all(word in text for word in JOB_WORDS[job.name]), (job.name, job.task)


def test_a_job_is_named_context_dot_name_and_its_context_is_a_package() -> None:
    for job in JOBS:
        context, _, rest = job.name.partition(".")
        assert context == job.context and rest and (SRC / context).is_dir(), job.name


def test_the_processes_of_the_plan_and_what_each_runs() -> None:
    by_name = {p.name: p for p in PROCESSES}
    assert set(by_name) == {"api", "voice-gateway"}
    api = by_name["api"]
    assert api.relay and api.scheduler and api.usage_recorder and {"portal"} <= set(api.servers)
    assert api.pages == ("guardian", "learner")  # the guardian's pages for a minor's account, the learner's own account and settings (004 T131, T133)
    voice = by_name["voice-gateway"]
    assert not voice.relay and not voice.scheduler  # another process: it does the first steps for itself
    assert {"talk-screen", "voice"} <= set(voice.servers) and voice.pages == ()  # the talk screen is the gateway's, not the portal's


# --- the root registers what the table says ------------------------------------------------------------------------------------------------


def test_the_root_registers_every_wired_consumer_on_the_topic_and_table_of_the_table_and_nothing_else() -> None:
    r = relay()
    done = wire_relay(r, wired_handlers())
    expected = {(plan.source, plan.topic, c.name) for plan in TOPICS for c in plan.consumers if c.status is Status.WIRED}
    assert r.registrations() == expected and len(done) == len(expected)
    assert {"tutoring.evidence", "tutoring.lifecycle", "tutoring.safety", "family.safety_ack"} <= {t for _, t, _ in expected}


def test_a_wired_consumer_without_a_handler_a_handler_the_table_says_waits_and_an_unknown_one_stop_the_process() -> None:
    handlers = wired_handlers()
    missing = dict(handlers)
    del missing["safety.incident"]
    with pytest.raises(Incomplete) as raised:
        wire_relay(relay(), missing)
    assert raised.value.codes == ("missing-consumer:safety.incident",)
    assert wire_relay(relay(), missing, require_all=False)  # a development run may leave one out
    with pytest.raises(Incomplete, match="table-says-waits:outcomes.exposure"):
        wire_relay(relay(), {**handlers, "outcomes.exposure": RecordingHandler()})
    with pytest.raises(Incomplete, match="unknown-consumer:nobody"):
        wire_relay(relay(), {**handlers, "nobody": RecordingHandler()})


def test_the_root_registers_the_wired_jobs_and_refuses_one_the_table_says_waits_or_a_job_under_another_name() -> None:
    scheduler = Scheduler(MemoryJobStore(), ManualClock())
    wired = {j.name: Job(j.name, Every(5), nothing) for j in JOBS if j.status is Status.WIRED}
    assert wire_scheduler(scheduler, wired) == tuple(wired) and scheduler.names() == tuple(wired)
    with pytest.raises(Incomplete, match="table-says-waits:progress.weekly_report"):
        wire_scheduler(Scheduler(MemoryJobStore(), ManualClock()), {**wired, "progress.weekly_report": Job("progress.weekly_report", Every(5), nothing)})
    with pytest.raises(Incomplete, match="job-name-differs:progress.weekly_report"):
        wire_scheduler(Scheduler(MemoryJobStore(), ManualClock()), {"progress.weekly_report": Job("progress.other", Every(5), nothing)})


# --- the production profile --------------------------------------------------------------------------------------------------------------


def test_a_production_profile_refuses_every_development_fake_and_every_missing_consumer() -> None:
    portal = (PortalConfig(), FakeGuardianAuthenticator(object(), ManualClock()), PortalTextCatalog())  # type: ignore[arg-type]
    problems = profile_problems(production=True, portal=portal, handlers=wired_handlers())
    assert "portal:development-authenticator" in problems
    assert any(p.startswith("portal:draft-text:") for p in problems), "a draft text is refused"
    assert "development-handler:progress.evidence" in problems
    bare = profile_problems(production=True, handlers={})
    assert {"missing-consumer:progress.evidence", "missing-consumer:safety.incident"} <= set(bare)


def test_a_development_profile_is_refused_nothing_and_a_real_set_of_handlers_leaves_no_consumer_missing() -> None:
    assert profile_problems(production=False) == ()
    real = {name: object() for name in wired_handlers()}  # stand-ins that do not declare themselves development fakes
    assert not [p for p in profile_problems(production=True, handlers=real) if p.startswith(("missing-consumer", "development-handler"))]


# --- the adapters and the development process ----------------------------------------------------------------------------------------------------


def test_the_progress_adapter_gives_up_a_row_that_is_not_the_envelope_and_the_payload_adapter_hands_the_payload_as_published() -> None:
    class Consumer:
        def __init__(self) -> None:
            self.got: list[object] = []

        async def handle(self, delivery: object) -> None:
            self.got.append(delivery)

    consumer = Consumer()
    handler = row_handlers.ProgressHandler(consumer)  # type: ignore[arg-type]
    bad = OutboxRow("tutoring.outbox", "1", "tutoring.evidence", {"event_id": "e1"})
    with pytest.raises(GiveUp, match="malformed_envelope"):
        asyncio.run(handler.handle(bad))
    good = OutboxRow("tutoring.outbox", "2", "tutoring.evidence", {
        "event_id": "e1", "learner_id": "l1", "session_id": "s1", "schema": "QuestionResolved@v1", "at": datetime(2027, 1, 18, tzinfo=UTC).isoformat(),
        "payload": {"x": 1}})
    asyncio.run(handler.handle(good))
    assert len(consumer.got) == 1
    seen: list[object] = []
    asyncio.run(row_handlers.PayloadHandler(seen.append).handle(OutboxRow("family.outbox", "3", "family.safety_ack", {"a": 1})))
    assert seen == [{"a": 1}]
