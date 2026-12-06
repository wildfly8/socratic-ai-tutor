"""The outbox relay's rules without I/O: backoff, giving up, the outbox table's description (specs/009-platform FR-PLT-10)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.platform.adapters.pg_migrations import discover
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxRow, RetryLater
from socratic_ai_tutor.platform.domain.outbox import (
    Dead,
    OutboxSource,
    Retry,
    RetryPolicy,
    decide,
    delay_after,
    failure_code,
    is_code,
    outbox_ddl,
    outbox_grants,
)

POLICY = RetryPolicy()


@pytest.mark.parametrize(("attempts", "delay"), [(1, 2.0), (2, 4.0), (3, 8.0), (4, 16.0), (5, 32.0), (9, 512.0), (10, 900.0), (11, 900.0), (500, 900.0)])
def test_the_wait_doubles_after_each_failure_up_to_the_cap(attempts: int, delay: float) -> None:
    assert delay_after(POLICY, attempts) == delay


def test_a_policy_sets_its_own_curve() -> None:
    policy = RetryPolicy(max_attempts=4, base_delay_s=0.5, factor=3.0, max_delay_s=10.0)
    assert [delay_after(policy, n) for n in (1, 2, 3, 4)] == [0.5, 1.5, 4.5, 10.0]
    assert delay_after(RetryPolicy(factor=1.0), 7) == 2.0  # a factor of 1 is a fixed wait


@pytest.mark.parametrize("attempts", [0, -1])
def test_attempts_count_from_one(attempts: int) -> None:
    with pytest.raises(ValueError, match="^attempts_made counts the attempt that just failed, from 1$"):
        delay_after(POLICY, attempts)


@pytest.mark.parametrize(
    "kwargs",
    [{"max_attempts": 0}, {"max_attempts": 1.5}, {"max_attempts": True}, {"base_delay_s": 0}, {"base_delay_s": -1.0}, {"factor": 0.5},
     {"base_delay_s": 10.0, "max_delay_s": 5.0}],
)
def test_a_policy_that_makes_no_sense_is_refused(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        RetryPolicy(**kwargs)  # type: ignore[arg-type]


@pytest.mark.invariant("PLT-P1", "unit")
def test_a_failed_attempt_is_retried_until_the_attempts_are_spent_and_then_given_up_on() -> None:
    assert decide(POLICY, 1) == Retry(2.0) and decide(POLICY, 7) == Retry(128.0)
    assert decide(POLICY, 8) == Dead() and decide(POLICY, 9) == Dead()
    assert decide(RetryPolicy(max_attempts=1), 1) == Dead()
    assert decide(RetryPolicy(max_attempts=2), 1) == Retry(2.0) and decide(RetryPolicy(max_attempts=2), 2) == Dead()


def test_a_permanent_failure_is_given_up_on_at_once() -> None:
    assert decide(POLICY, 1, permanent=True) == Dead()


def test_a_handler_may_ask_for_a_longer_wait_but_not_a_shorter_one_and_not_beyond_the_cap() -> None:
    assert decide(POLICY, 1, requested_delay_s=60.0) == Retry(60.0)
    assert decide(POLICY, 1, requested_delay_s=0.5) == Retry(2.0)
    assert decide(POLICY, 1, requested_delay_s=100000.0) == Retry(900.0)
    assert decide(POLICY, 3, requested_delay_s=1.0) == Retry(8.0) and decide(POLICY, 1, requested_delay_s=-5.0) == Retry(2.0)
    assert decide(POLICY, 1, requested_delay_s=0) == Retry(2.0) and decide(POLICY, 1, requested_delay_s=None) == Retry(2.0)


@pytest.mark.parametrize("good", ["timeout", "error:valueerror", "malformed_payload", "a", "x" * 64, "a.b:c-d_e9"])
def test_a_failure_code_is_a_short_lower_case_token(good: str) -> None:
    assert is_code(good)
    assert RetryLater(good).code == good and GiveUp(good).code == good


@pytest.mark.parametrize("bad", ["", "Timeout", "two words", "x" * 65, "1abc", "ünï", "a/b", None, 5])
def test_anything_else_is_not_a_code_and_the_handlers_signals_refuse_it(bad: object) -> None:
    assert not is_code(bad)
    with pytest.raises(ValueError, match="^a failure code is a short lower-case token$"):
        RetryLater(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a failure code is a short lower-case token$"):
        GiveUp(bad)  # type: ignore[arg-type]


def test_a_signal_remembers_its_delay_and_does_not_show_a_payload() -> None:
    assert RetryLater("busy", delay_s=5.0).delay_s == 5.0 and RetryLater("busy").delay_s is None
    row = OutboxRow("tutoring.outbox", "7", "tutoring.evidence", {"text": "xylophone canary"})
    assert "xylophone" not in repr(row) and row.attempt == 1 and row.created_at is None


def test_an_outbox_source_defaults_to_the_standard_table_and_names_its_table() -> None:
    source = OutboxSource("family.outbox")
    assert (source.id_column, source.topic_column, source.payload_column, source.created_column, source.done_column) == (
        "row_id", "topic", "payload", "created_at", "done_at")
    assert source.name == "family.outbox"
    legacy = OutboxSource("tutoring.outbox", id_column="event_id", done_column="published_at", created_column=None)
    assert legacy.created_column is None and legacy.id_column == "event_id"


@pytest.mark.parametrize(
    "kwargs",
    [{"table": "outbox"}, {"table": "Family.outbox"}, {"table": "family.outbox; drop table x"}, {"table": "a.b.c"}, {"table": "family.outbox", "id_column": "id;"},
     {"table": "family.outbox", "topic_column": "Topic"}, {"table": "family.outbox", "done_column": "topic"}, {"table": "family.outbox", "created_column": "row_id"},
     {"table": "family.outbox", "payload_column": ""}, {"table": 5}],
)
def test_a_table_or_column_that_could_be_sql_is_refused(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        OutboxSource(**kwargs)  # type: ignore[arg-type]


def test_the_standard_outbox_table_is_written_for_a_schema() -> None:
    ddl = outbox_ddl("tutoring")
    assert "CREATE TABLE tutoring.outbox (" in ddl and "WHERE done_at IS NULL" in ddl and "jsonb_typeof(payload) = 'object'" in ddl
    for bad in ("Tutoring", "a.b", "x; drop", "", "1abc"):
        with pytest.raises(ValueError, match="^a schema is a lower-case word$"):
            outbox_ddl(bad)


def test_the_standard_outbox_grants_let_the_application_write_a_row_and_close_it_and_nothing_else() -> None:
    assert outbox_grants("tutoring") == (
        "GRANT SELECT, INSERT ON tutoring.outbox TO socratic_ai_tutor_app;\n"
        "GRANT UPDATE (done_at) ON tutoring.outbox TO socratic_ai_tutor_app;\n"
        "GRANT USAGE ON SEQUENCE tutoring.outbox_row_id_seq TO socratic_ai_tutor_app;\n"
    )
    for bad in ("Tutoring", "a.b", "x; drop", "", "1abc"):
        with pytest.raises(ValueError, match="^a schema is a lower-case word$"):
            outbox_grants(bad)


def test_every_outbox_that_a_contexts_migration_makes_carries_the_standard_grants() -> None:
    """The relay runs as the application's role (PLT-D24): an outbox that a migration creates without these three grants fails at the first
    relay pass of a deployment, which no test run as the schema owner would show. `004-family` and `001-tutoring` made theirs by hand."""
    import re

    made: dict[str, str] = {}
    for migration in discover()[0]:
        for match in re.finditer(r"CREATE TABLE (?:IF NOT EXISTS )?([a-z_]+)\.outbox\b", migration.sql):
            made[match.group(1)] = migration.sql
    assert {"family", "tutoring"} <= set(made)  # the contexts that announce events have one
    for schema, sql in made.items():
        lines = [line.strip() for line in sql.splitlines()]
        for grant in outbox_grants(schema).splitlines():
            assert grant in lines, f"{schema}.outbox lacks: {grant}"


def test_a_failure_is_known_by_the_name_of_its_type_and_never_by_what_it_said() -> None:
    assert failure_code(ValueError("a learner's words")) == "error:valueerror"
    assert failure_code(ConnectionError()) == "error:connectionerror" and failure_code(KeyboardInterrupt()) == "error:keyboardinterrupt"

    class Local(Exception):  # a nested class has its own name
        pass

    class Name_With_Underscores_And_Digits_2(Exception):
        pass

    assert failure_code(Local("x")) == "error:local" and failure_code(Name_With_Underscores_And_Digits_2()) == "error:name_with_underscores_and_digits_2"
    other = type("ошибка", (Exception,), {})  # a type named in another alphabet is no code
    assert failure_code(other("x")) == "error:other"
    long = type("E" * 80, (Exception,), {})  # nor is a name longer than a code may be
    assert failure_code(long()) == "error:other" and is_code(failure_code(long()))
    assert is_code(failure_code(Exception("x")))
