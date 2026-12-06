"""A lease over a connection that records what it is asked (specs/009-platform PLT-D40 (3), T133; PLT-P2 S6, A12).

One checkpointer operation of the library is one lease: a connection from the source, a transaction around the operation whose first statement
sets the learner's scope for that transaction only, the connection handed to the caller, the transaction's end (commit, or rollback when the
operation raised), and the connection's return, or its closing when its transaction did not end. The fake connection here keeps what
PostgreSQL keeps: the setting made with `set_config(..., true)` is visible only inside the transaction that made it. The real driver and the real
library are `tests/integration/platform/test_checkpoint_lease_pg.py`.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

import pytest

from socratic_ai_tutor.platform.application.scope import RlsNotEnforced
from socratic_ai_tutor.platform.application.thread_lease import LeaseStartupFailed, PooledThreadLeases
from socratic_ai_tutor.platform.domain.thread_schema import APPLICATION_ROLE, ROLE_FACTS_SQL, SCOPE_SQL
from socratic_ai_tutor.shared.ids import GuardianId, LearnerId
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError

pytestmark = pytest.mark.invariant("PLT-P2", "unit")  # S6 and A12: the lease, the thread schema, the lint and the scan of `setup()` are evidence of the invariant

A, B = LearnerScope(LearnerId("learner-a")), LearnerScope(LearnerId("learner-b"))
GOOD_FACTS = {"rolsuper": False, "rolbypassrls": False, "application_role": True, "search_path": "tutoring_cp"}


class Boom(Exception):
    pass


class FakeCursor:
    def __init__(self, row: Mapping[str, object] | None) -> None:
        self._row = row

    def fetchone(self) -> Mapping[str, object] | None:
        return self._row


class FakeTransaction:
    def __init__(self, connection: FakeConnection) -> None:
        self._connection = connection

    def __enter__(self) -> FakeTransaction:
        c = self._connection
        c.log.append((c.name, "begin"))
        c.in_transaction = True
        return self

    def __exit__(self, kind: object, error: object, trace: object) -> None:
        c = self._connection
        c.local = None  # a setting made for the transaction ends with it
        if c.commit_fails and kind is None:
            c.log.append((c.name, "commit-failed"))
            c.broken = True  # the transaction is left open: the connection is in an unknown state
            raise Boom("commit")
        c.in_transaction = False
        c.log.append((c.name, "commit" if kind is None else "rollback"))


class FakeConnection:
    def __init__(self, name: str, log: list[tuple[Any, ...]], facts: Mapping[str, object] | None = None) -> None:
        self.name, self.log, self.facts = name, log, facts
        self.closed = False
        self.in_transaction = False
        self.broken = False
        self.local: str | None = None  # the learner of the transaction's scope
        self.commit_fails = False
        self.fail_on: str | None = None

    def transaction(self) -> FakeTransaction:
        return FakeTransaction(self)

    def execute(self, query: str, params: Sequence[object] | None = None) -> FakeCursor:
        self.log.append((self.name, "execute", query, tuple(params or ())))
        if self.fail_on is not None and self.fail_on in query:
            raise Boom("statement")
        if query == SCOPE_SQL:
            assert params is not None and self.in_transaction, "the scope is set inside the transaction"
            self.local = str(params[1])
        return FakeCursor(self.facts if query == ROLE_FACTS_SQL else None)

    def close(self) -> None:
        self.closed = True
        self.log.append((self.name, "close"))

    def visible_scope(self) -> str | None:
        """The learner a statement run now on this connection would be scoped to: the open transaction's, and none outside one."""
        return self.local if self.in_transaction else None

    def idle(self) -> bool:
        return not self.closed and not self.in_transaction and not self.broken


class FakeSource:
    """A pool of the given connections: `borrow` lends one and takes it back (a closed one is discarded and replaced by a fresh one)."""

    def __init__(self, connections: Sequence[FakeConnection], log: list[tuple[Any, ...]]) -> None:
        self.free = list(connections)
        self.log = log
        self.closed = False
        self.made = len(connections)

    @contextmanager
    def borrow(self) -> Iterator[FakeConnection]:
        connection = self.free.pop(0)
        self.log.append((connection.name, "borrow"))
        try:
            yield connection
        finally:
            if connection.closed:
                self.log.append((connection.name, "discard"))
                self.made += 1
                self.free.append(FakeConnection(f"c{self.made}", self.log, connection.facts))
            else:
                self.log.append((connection.name, "release"))
                self.free.append(connection)

    def close(self) -> None:
        self.closed = True


def build(count: int = 1, facts: Mapping[str, object] | None = None) -> tuple[PooledThreadLeases[FakeConnection], FakeSource, list[tuple[Any, ...]]]:
    log: list[tuple[Any, ...]] = []
    source = FakeSource([FakeConnection(f"c{n}", log, facts) for n in range(1, count + 1)], log)
    return PooledThreadLeases(source, schema="tutoring_cp", is_idle=FakeConnection.idle), source, log


def test_a_lease_borrows_a_connection_opens_a_transaction_sets_the_learners_scope_first_and_ends_the_transaction() -> None:
    leases, _, log = build()
    with leases.lease(A) as connection:
        log.append(("body",))
        assert connection.visible_scope() == "learner-a"
    assert log == [
        ("c1", "borrow"),
        ("c1", "begin"),
        ("c1", "execute", "SELECT set_config(%s, %s, true)", ("app.learner_id", "learner-a")),
        ("body",),
        ("c1", "commit"),
        ("c1", "release"),
    ]


def test_the_connection_handed_over_is_the_sources_own_so_that_the_library_can_test_it_with_isinstance() -> None:
    leases, source, _ = build()
    first = source.free[0]
    with leases.lease(A) as connection:
        assert connection is first


def test_the_scope_is_the_leases_learner_whoever_the_caller_is_and_it_is_the_learners_setting() -> None:
    leases, _, log = build()
    with leases.lease(B):
        pass
    assert [entry[3] for entry in log if entry[1:2] == ("execute",)] == [("app.learner_id", "learner-b")]


def test_nothing_is_visible_outside_a_lease_and_a_connection_that_serves_two_learners_in_turn_carries_nothing_of_the_first() -> None:
    leases, source, _ = build()
    connection = source.free[0]
    assert connection.visible_scope() is None
    with leases.lease(A) as inside:
        assert inside.visible_scope() == "learner-a"
    assert connection.visible_scope() is None and connection.local is None
    with leases.lease(B) as inside:
        assert inside is connection and inside.visible_scope() == "learner-b"
    assert connection.visible_scope() is None and connection.local is None


def test_a_lease_for_a_guardian_or_anything_but_a_learner_is_refused_before_a_connection_is_borrowed() -> None:
    leases, source, log = build()
    for scope in (GuardianScope(GuardianId("guardian-a"), frozenset({LearnerId("learner-a")})), "learner-a", None):
        with pytest.raises(ScopeError, match="^a lease is held under a LearnerScope$"), leases.lease(scope):  # type: ignore[arg-type]
            pass
    assert log == [] and len(source.free) == 1


def test_an_operation_that_raises_is_rolled_back_the_error_reaches_the_caller_and_the_connection_goes_back_with_no_scope() -> None:
    leases, source, log = build()
    connection = source.free[0]
    with pytest.raises(Boom, match="operation"), leases.lease(A):
        raise Boom("operation")
    assert log[-2:] == [("c1", "rollback"), ("c1", "release")]
    assert connection.visible_scope() is None and not connection.closed and source.free == [connection]


def test_a_failure_of_the_scope_statement_itself_rolls_back_and_the_body_never_runs() -> None:
    leases, source, log = build()
    source.free[0].fail_on = "set_config"
    with pytest.raises(Boom, match="statement"), leases.lease(A):
        log.append(("body",))
    assert ("body",) not in log and ("c1", "rollback") in log and log[-1] == ("c1", "release")


def test_a_connection_whose_transaction_did_not_end_is_closed_and_replaced_never_handed_on() -> None:
    leases, source, log = build()
    broken = source.free[0]
    broken.commit_fails = True
    with pytest.raises(Boom, match="commit"), leases.lease(A):
        pass
    assert broken.closed and ("c1", "close") in log and log[-1] == ("c1", "discard")
    assert [c.name for c in source.free] == ["c2"] and not source.free[0].closed  # the pool made a fresh one
    with leases.lease(B) as fresh:
        assert fresh.name == "c2" and fresh.visible_scope() == "learner-b"


def test_a_connection_that_ends_idle_is_not_closed() -> None:
    leases, _, log = build()
    with leases.lease(A):
        pass
    assert ("c1", "close") not in log


def test_the_caller_that_leaves_the_transaction_open_in_its_own_way_gets_the_connection_closed() -> None:
    leases, _, log = build()
    with leases.lease(A) as connection:
        connection.in_transaction = True  # the body broke the transaction's bracket: whatever it left, the connection is not reused
        connection.broken = True
    assert ("c1", "close") in log


def test_two_leases_at_once_borrow_two_connections_each_with_its_own_learner() -> None:
    leases, _, _ = build(count=2)
    with leases.lease(A) as first, leases.lease(B) as second:
        assert first is not second and (first.visible_scope(), second.visible_scope()) == ("learner-a", "learner-b")


def test_leases_in_turn_for_many_learners_never_show_a_learner_the_one_before() -> None:
    leases, _, log = build()
    seen = []
    for scope in (A, B, A, B, B):
        with leases.lease(scope) as connection:
            seen.append(connection.visible_scope())
    assert seen == ["learner-a", "learner-b", "learner-a", "learner-b", "learner-b"]
    assert [e[3] for e in log if e[1:2] == ("execute",)] == [("app.learner_id", s) for s in ("learner-a", "learner-b", "learner-a", "learner-b", "learner-b")]


# --- construction, the startup check and closing ----------------------------------------------------------------------------


def test_only_a_registered_thread_schema_can_be_leased() -> None:
    with pytest.raises(ValueError, match="^not a registered thread schema$"):
        PooledThreadLeases(FakeSource([], []), schema="public", is_idle=FakeConnection.idle)


def test_the_startup_check_passes_for_the_application_role_and_returns_the_connection() -> None:
    leases, source, log = build(facts=GOOD_FACTS)
    leases.check_startup()
    assert log == [("c1", "borrow"), ("c1", "execute", ROLE_FACTS_SQL, (APPLICATION_ROLE,)), ("c1", "release")]
    assert len(source.free) == 1


@pytest.mark.parametrize(
    ("overrides", "problems"),
    [
        ({"rolsuper": True}, ("superuser",)),
        ({"rolbypassrls": True}, ("bypass-rls",)),
        ({"application_role": False}, ("not-the-application-role",)),
        ({"search_path": "public"}, ("search-path",)),
        ({"rolsuper": True, "search_path": '"$user", public'}, ("superuser", "search-path")),
    ],
)
def test_the_startup_check_refuses_an_unsafe_connection_and_names_why(overrides: dict[str, object], problems: tuple[str, ...]) -> None:
    leases, source, _ = build(facts={**GOOD_FACTS, **overrides})
    with pytest.raises(LeaseStartupFailed) as raised:
        leases.check_startup()
    assert raised.value.problems == problems and isinstance(raised.value, RlsNotEnforced)
    assert str(raised.value) == "the scoped connection is not safe to use: " + ", ".join(problems)
    assert len(source.free) == 1  # the connection went back


def test_the_startup_check_refuses_a_role_that_the_catalog_does_not_know() -> None:
    leases, _, _ = build(facts=None)
    with pytest.raises(LeaseStartupFailed) as raised:
        leases.check_startup()
    assert raised.value.problems == ("role-unknown",)


def test_closing_closes_the_source() -> None:
    leases, source, _ = build()
    leases.close()
    assert source.closed
