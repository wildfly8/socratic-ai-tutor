"""What the root does with the table (009 T094; plan.md "How a process starts"): registers the relay's consumers and the scheduler's jobs,
names what a profile may not start with, and runs the pieces of the API process until a stop event is set.

Nothing here reads a secret or opens a connection: the stores, the connection factory and the handlers are given. The development fakes of
a context (a recording handler, an authenticator that signs anyone in, a text that is still a draft) are refused by `profile_problems`
for a production profile, with the same codes the contexts' own start-up checks use where they have them."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from socratic_ai_tutor.family.adapters.http_portal import PortalConfig
from socratic_ai_tutor.family.adapters.http_portal import configuration_problems as portal_problems
from socratic_ai_tutor.family.adapters.http_portal_auth import Authenticators, GuardianAuthenticator
from socratic_ai_tutor.family.adapters.http_portal_texts import PortalTextCatalog
from socratic_ai_tutor.platform.application.costs import UsageRecorder
from socratic_ai_tutor.platform.application.jobs import Job, Scheduler
from socratic_ai_tutor.platform.application.relay import Relay
from socratic_ai_tutor.platform.contracts.outbox import OutboxHandler, OutboxRow

from .table import JOBS, SOURCES, TOPICS, Status

__all__ = [
    "ApiProcess", "Incomplete", "RecordingHandler", "profile_problems", "run_api", "wire_relay", "wire_scheduler",
]


class Incomplete(Exception):
    """A process was about to start without a consumer or a job that the table says is wired, or with one the table says waits."""

    def __init__(self, codes: tuple[str, ...]) -> None:
        super().__init__("the composition is incomplete: " + ", ".join(codes))
        self.codes = codes


class RecordingHandler:
    """The development stand-in of a consumer: counts the rows it was handed (never their content) and does nothing else. A production
    profile refuses it."""

    development_only = True

    def __init__(self) -> None:
        self.rows = 0

    async def handle(self, row: OutboxRow) -> None:
        self.rows += 1


def wire_relay(relay: Relay, handlers: Mapping[str, OutboxHandler], *, require_all: bool = True) -> tuple[str, ...]:
    """Register every consumer of the table that `handlers` supplies (keyed by the consumer's name), as `topic/name`. A wired consumer with
    no handler raises `Incomplete` when `require_all`; a handler for a consumer the table says waits, or one it does not know, raises
    always (the table is amended in the same change that builds the consumer, so that it never says "waits" for what is wired)."""
    known = {c.name: c for plan in TOPICS for c in plan.consumers}
    problems = [f"unknown-consumer:{name}" for name in sorted(set(handlers) - set(known))]
    problems += [f"table-says-waits:{name}" for name in sorted(set(handlers) & {n for n, c in known.items() if c.status is Status.WAITS})]
    if require_all:
        problems += [f"missing-consumer:{n}" for n, c in sorted(known.items()) if c.status is Status.WIRED and n not in handlers]
    if problems:
        raise Incomplete(tuple(problems))
    done: list[str] = []
    for plan in TOPICS:
        for consumer in plan.consumers:
            handler = handlers.get(consumer.name)
            if handler is not None:
                relay.register(SOURCES[plan.source], plan.topic, consumer.name, handler)
                done.append(f"{plan.topic}/{consumer.name}")
    return tuple(done)


def wire_scheduler(scheduler: Scheduler, jobs: Mapping[str, Job], *, require_all: bool = True) -> tuple[str, ...]:
    """Register the jobs of the table that `jobs` supplies (keyed by name); the same rules as `wire_relay`."""
    known = {j.name: j for j in JOBS}
    problems = [f"unknown-job:{name}" for name in sorted(set(jobs) - set(known))]
    problems += [f"table-says-waits:{name}" for name in sorted(set(jobs) & {n for n, j in known.items() if j.status is Status.WAITS})]
    problems += [f"job-name-differs:{key}" for key, job in sorted(jobs.items()) if job.name != key]
    if require_all:
        problems += [f"missing-job:{n}" for n, j in sorted(known.items()) if j.status is Status.WIRED and n not in jobs]
    if problems:
        raise Incomplete(tuple(problems))
    for name in known:
        if name in jobs:
            scheduler.register(jobs[name])
    return tuple(name for name in known if name in jobs)


def profile_problems(
    *,
    production: bool,
    portal: tuple[PortalConfig, Authenticators | GuardianAuthenticator, PortalTextCatalog] | None = None,
    handlers: Mapping[str, OutboxHandler] | None = None,
) -> tuple[str, ...]:
    """What a production profile is refused for (empty for any other): the
    portal's own checks (origins, the CSRF key, a development guardian authenticator, a text that is still a draft), a consumer that is
    only a recording stand-in, and a wired consumer or job that is missing. `portal` is `(config, authenticators, texts)`:
    `Authenticators(guardians, learners)`, or a guardian's authenticator alone while the learner's is not built."""
    if not production:
        return ()
    found: list[str] = []
    if portal is not None:
        found += [f"portal:{c}" for c in portal_problems(*portal)]
    for name, handler in sorted((handlers or {}).items()):
        if getattr(handler, "development_only", False):
            found.append(f"development-handler:{name}")
    found += [f"missing-consumer:{c.name}" for plan in TOPICS for c in plan.consumers
              if c.status is Status.WIRED and c.name not in (handlers or {})]
    return tuple(dict.fromkeys(found))


@dataclass
class ApiProcess:
    """The pieces of the API process, as `plan.md` orders them: the servers (ASGI applications by name), the relay, the scheduler and
    the usage recorder. `run_api` runs the loops until `stop` is set; a server is run by the caller."""

    servers: Mapping[str, Any] = field(default_factory=dict)
    relay: Relay | None = None
    scheduler: Scheduler | None = None
    recorder: UsageRecorder | None = None
    poll_interval_s: float = 5.0


async def run_api(process: ApiProcess, stop: asyncio.Event) -> None:
    """The loops that end when `stop` is set: the usage recorder (it flushes once more as it stops), the relay and the scheduler."""
    loops = []
    if process.recorder is not None:
        loops.append(process.recorder.run_forever(stop))
    if process.relay is not None:
        loops.append(process.relay.run_forever(stop))
    if process.scheduler is not None:
        loops.append(process.scheduler.serve(stop, poll_interval_s=process.poll_interval_s))
    await asyncio.gather(*loops)
