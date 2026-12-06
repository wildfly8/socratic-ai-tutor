"""The outbox relay's rules, without any I/O: how long to wait before the next attempt, when to give up, which table is an outbox and
what a producer's outbox looks like (specs/009-platform FR-PLT-10, PLT-D8).

Delivery is at least once: a row is handed to each handler of its topic until the handler returns, so a crash, a timeout or a lost
acknowledgement means a second delivery, and idempotency is the handler's (LRN-P1, SAF-P1). A handler that fails is tried again
after an exponentially growing delay, and after `max_attempts` it is given up on: a dead letter, with a code and a count and nothing
of the payload.

Pure: the standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = [
    "CODE", "Dead", "OutboxSource", "Retry", "RetryPolicy", "decide", "delay_after", "failure_code", "is_code", "outbox_ddl",
    "outbox_grants",
]

CODE = re.compile(r"[a-z][a-z0-9_.:-]{0,63}")
_IDENT = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_TABLE = re.compile(r"[a-z_][a-z0-9_]{0,62}[.][a-z_][a-z0-9_]{0,62}")


def is_code(value: object) -> bool:
    """A failure code: a short lower-case token (`timeout`, `error:valueerror`). Codes say what kind of failure, never what the
    payload held, so they are safe in a table, a metric and a log line."""
    return isinstance(value, str) and CODE.fullmatch(value) is not None


def failure_code(error: BaseException) -> str:
    """The code of a failure that is not one the code chose: `error:` and the lower-cased name of its type, never its message (which may
    hold a learner's words). A type whose name is no code (one with another alphabet's letters) is `error:other`."""
    code = "error:" + type(error).__name__.lower()
    return code if is_code(code) else "error:other"


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 8
    base_delay_s: float = 2.0
    factor: float = 2.0
    max_delay_s: float = 900.0

    def __post_init__(self) -> None:
        if not (type(self.max_attempts) is int and self.max_attempts >= 1):
            raise ValueError("max_attempts is a positive integer")
        if not (self.base_delay_s > 0 and self.factor >= 1 and self.max_delay_s >= self.base_delay_s):
            raise ValueError("delays are positive, grow by a factor of at least 1 and are capped at no less than the first")


@dataclass(frozen=True)
class Retry:
    delay_s: float


@dataclass(frozen=True)
class Dead:
    """Give up: no more attempts of this handler on this row."""


def delay_after(policy: RetryPolicy, attempts_made: int) -> float:
    """The wait after the `attempts_made`-th failed attempt (1 for the first): `base * factor ** (n - 1)`, at most the cap."""
    if attempts_made < 1:
        raise ValueError("attempts_made counts the attempt that just failed, from 1")
    exponent = min(attempts_made - 1, 64)
    return float(min(policy.base_delay_s * policy.factor**exponent, policy.max_delay_s))


def decide(policy: RetryPolicy, attempts_made: int, *, permanent: bool = False, requested_delay_s: float | None = None) -> Retry | Dead:
    """What to do after a failed attempt: give up when the handler said the failure is permanent or the attempts are spent, else
    retry after the longer of the policy's delay and the handler's own request (itself capped)."""
    if permanent or attempts_made >= policy.max_attempts:
        return Dead()
    wait = delay_after(policy, attempts_made)
    if requested_delay_s is not None and requested_delay_s > 0:
        wait = max(wait, min(requested_delay_s, policy.max_delay_s))
    return Retry(wait)


@dataclass(frozen=True)
class OutboxSource:
    """A context's outbox table, as the relay reads it. The defaults are the platform's standard table (`outbox_ddl`); a table that
    predates it names its own columns. Names are checked because they are put into SQL: lower-case words and underscores only."""

    table: str
    id_column: str = "row_id"
    topic_column: str = "topic"
    payload_column: str = "payload"
    created_column: str | None = "created_at"
    done_column: str = "done_at"

    def __post_init__(self) -> None:
        if not (isinstance(self.table, str) and _TABLE.fullmatch(self.table)):
            raise ValueError("an outbox table is schema.table in lower case")
        columns = [self.id_column, self.topic_column, self.payload_column, self.done_column]
        if self.created_column is not None:
            columns.append(self.created_column)
        if not all(isinstance(column, str) and _IDENT.fullmatch(column) for column in columns):
            raise ValueError("an outbox column is a lower-case word")
        if len(set(columns)) != len(columns):
            raise ValueError("the outbox columns are different columns")

    @property
    def name(self) -> str:
        return self.table


def outbox_ddl(schema: str) -> str:
    """The standard outbox table for a context's schema: written in the transaction of the change it announces, relayed at least once,
    `done_at` set when every handler of the row's topic has delivered or been given up on. A context's migration includes this."""
    if not _IDENT.fullmatch(schema):
        raise ValueError("a schema is a lower-case word")
    return (
        f"CREATE TABLE {schema}.outbox (\n"
        "    row_id     bigserial   PRIMARY KEY,\n"
        "    topic      text        NOT NULL CHECK (topic ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)+$'),\n"
        "    payload    jsonb       NOT NULL CHECK (jsonb_typeof(payload) = 'object'),\n"
        "    created_at timestamptz NOT NULL DEFAULT now(),\n"
        "    done_at    timestamptz\n"
        ");\n"
        f"CREATE INDEX outbox_pending ON {schema}.outbox (row_id) WHERE done_at IS NULL;\n"
    )


def outbox_grants(schema: str) -> str:
    """What the relay needs on a context's standard outbox table, granted to the application's role, whose process it runs in (PLT-D24): the
    application writes a row and the relay closes it (`done_at`, the only column that changes); nothing is deleted. A context's migration
    includes this after `outbox_ddl`."""
    if not _IDENT.fullmatch(schema):
        raise ValueError("a schema is a lower-case word")
    return (
        f"GRANT SELECT, INSERT ON {schema}.outbox TO socratic_ai_tutor_app;\n"
        f"GRANT UPDATE (done_at) ON {schema}.outbox TO socratic_ai_tutor_app;\n"
        f"GRANT USAGE ON SEQUENCE {schema}.outbox_row_id_seq TO socratic_ai_tutor_app;\n"
    )
