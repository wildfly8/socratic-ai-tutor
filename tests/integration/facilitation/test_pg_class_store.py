"""`PgClassStore` on a real PostgreSQL 16 against `004`'s real class gate (specs/011-facilitation FAC-D19, FAC-D21; invariants A1 to A3;
FAM-D29): decide in the transaction, a command applied once, a lost race read again, a write that names a child written under the gate's
share lock and refused when the guardian's revocation committed first, the outbox, the index and the rooms' timers written with the events,
and one class never seeing another's rows. Skipped where PostgreSQL 16 is not installed. Synthetic data only."""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any

import asyncpg
import pytest

from arkacademy.facilitation.adapters.pg_store import PgClassStore, timer_id
from arkacademy.facilitation.application import ids
from arkacademy.facilitation.application.committer import ClassCommitter
from arkacademy.facilitation.application.ports import GateRefused, VersionConflict
from arkacademy.facilitation.contracts import TOPIC_SESSION, decode_event
from arkacademy.facilitation.domain import (
    AcknowledgeTeacher,
    AdmitChild,
    ClassSession,
    CreditChild,
    EndClass,
    Known,
    ObserveSpeech,
    OpenClass,
    StartClass,
)
from arkacademy.facilitation.domain.values import AttributionSource, EndReason, SpeakerKind
from arkacademy.family.adapters.pg_family import PgStorage
from arkacademy.family.domain.child_gate import RevokeConsent
from arkacademy.platform.adapters.pg_class_timers import PgTimerStore
from arkacademy.platform.adapters.pg_migrations import PgMigrationStore, discover
from arkacademy.platform.application.migrator import migrate
from arkacademy.platform.domain.migrations import CONTEXT_ORDER
from arkacademy.shared.childdata import Nickname, RedactedText
from tests.fixtures.family.pg import APP, NOTIFIER, PURGE, dsn_of, login_role
from tests.fixtures.family.world import World as FamilyWorld
from tests.property.facilitation.factories import PLAN_REF, TEACHER, at, facets, make_plan

BOTH = frozenset({"core", "group_session"})
PLAN = make_plan()


class Rig:
    """The real family services and storage, the facilitation schema, and the store between them."""

    def __init__(self, database: Any) -> None:
        async def prepare() -> str:
            owner = await database.connect()
            try:
                found, problems = discover()
                assert problems == []
                kept = [f for f in found if f.context in ("platform", "family", "facilitation")]
                await migrate(kept, PgMigrationStore(owner), order=(*CONTEXT_ORDER, "facilitation"))
                return await login_role(owner, APP, PURGE, NOTIFIER)
            finally:
                await owner.close()

        self.login = asyncio.run(prepare())
        self.database = database
        self.storage = PgStorage(dsn_of(database, self.login), owner_dsn=database.dsn, pool_size=8)
        self.family = FamilyWorld(storage=self.storage)
        self.store = PgClassStore(dsn_of(database, self.login), self.family.gates.class_audio_gate(), PgTimerStore.arm_in)
        self.committer = ClassCommitter(self.store)

    def close(self) -> None:
        self.store.close()
        self.storage.close()

    def child(self, child_id: str, scopes: frozenset[str] = BOTH) -> str:
        return self.family.granted_child(child_id, scopes)

    def sql(self, statement: str, *args: Any) -> list[Any]:
        async def run() -> list[Any]:
            connection = await self.database.connect()
            try:
                return list(await connection.fetch(statement, *args))
            finally:
                await connection.close()

        return asyncio.run(run())


@pytest.fixture
def rig(pg_database: Any):
    r = Rig(pg_database)
    yield r
    r.close()


def open_class(r: Rig, class_id: str = "cl-1", children: tuple[str, ...] = ("c1", "c2")) -> str:
    assert not hasattr(r.committer.apply(class_id, OpenClass("open-" + class_id, 1, at(0), class_id, PLAN_REF, PLAN, (TEACHER,))), "code")
    r.committer.apply(class_id, AcknowledgeTeacher(ids.command_id(class_id, "ack", "0"), 1, at(0), TEACHER))
    for c in children:
        r.child(c)
        out = r.committer.apply(class_id, AdmitChild(ids.command_id(class_id, "admit", c), 1, at(0), c, "main", Nickname("Kid"), facets(), 1))
        assert not hasattr(out, "code"), out
    r.committer.apply(class_id, StartClass(ids.command_id(class_id, "start", "0"), 1, at(0)))
    return class_id


def state(r: Rig, class_id: str) -> ClassSession:
    s = r.store.load(class_id)
    assert s is not None
    return s


def test_the_stream_is_stored_through_the_codec_and_a_replayed_command_adopts_the_first_events(rig: Rig) -> None:
    cid = open_class(rig)
    assert state(rig, cid).status.value == "Running"
    rows = rig.sql("SELECT version, type_ref, cmd_id, cmd_seq, payload FROM facilitation.events WHERE class_id = $1 ORDER BY version", cid)
    assert [r["version"] for r in rows] == list(range(1, len(rows) + 1)) and rows[0]["type_ref"] == "ClassOpened@v1"
    assert all(decode_event(r["type_ref"], r["cmd_id"], at(0), json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"])
               for r in rows)
    first = rig.committer.apply(cid, EndClass("end-x", 1, at(5), EndReason.TEACHER_ENDED))
    again = rig.committer.apply(cid, EndClass("end-x", 1, at(6), EndReason.TEACHER_ENDED))
    assert not first.adopted and again.adopted and again.events == first.events  # type: ignore[union-attr]
    assert len(rig.sql("SELECT 1 FROM facilitation.events WHERE class_id = $1 AND cmd_id = 'end-x'", cid)) == len(first.events)  # type: ignore[union-attr]
    assert [s.event_id for s in rig.store.stored(cid)] == [f"{cid}:{i}" for i in range(len(rows) + len(first.events))]  # type: ignore[union-attr]


def test_the_index_the_outbox_and_the_room_timers_are_written_with_the_events(rig: Rig) -> None:
    cid = open_class(rig)
    index = rig.sql("SELECT status, plan_id FROM facilitation.class_index WHERE class_id = $1", cid)
    assert [(i["status"], i["plan_id"]) for i in index] == [("Running", PLAN_REF.plan_id)]
    outbox = rig.sql("SELECT topic, payload FROM facilitation.outbox ORDER BY row_id")
    sessions = [o for o in outbox if o["topic"] == TOPIC_SESSION]
    assert len(sessions) == len(rig.store.stored(cid))
    assert all("Kid" not in json.dumps(o["payload"]) for o in sessions)  # the nickname never leaves (FAC-D27)
    s = state(rig, cid)
    due = s.rooms["main"].deadline
    if due is not None:
        timers = rig.sql("SELECT timer_id, kind FROM public.class_timers WHERE class_id = $1", cid)
        assert timer_id("main", due) in {t["timer_id"] for t in timers}


def test_a_stale_expected_version_is_a_conflict_and_nothing_is_written(rig: Rig) -> None:
    cid = open_class(rig)
    before = len(rig.store.stored(cid))
    with pytest.raises(VersionConflict):
        rig.store.execute(cid, EndClass("end-y", 1, at(5), EndReason.TEACHER_ENDED), expected_version=1)
    assert len(rig.store.stored(cid)) == before


def test_two_writers_racing_one_command_apply_it_once(rig: Rig) -> None:
    cid = open_class(rig)
    results: list[Any] = []

    def go() -> None:
        results.append(rig.store.execute(cid, EndClass("end-race", 1, at(5), EndReason.TEACHER_ENDED)))

    threads = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(1 for r in results if not r.adopted) == 1 and sum(1 for r in results if r.adopted) == 3
    assert len(rig.sql("SELECT 1 FROM facilitation.events WHERE class_id = $1 AND type_ref = 'ClassEnded@v1'", cid)) == 1


def _credit(r: Rig, cid: str, child: str, n: int) -> list[Any]:
    """Observe the child's utterance, then credit it (two commands, as the runner makes them); returns the credit's outcome."""
    obs = ObserveSpeech(f"obs-{n}", 1, at(1), "main", f"u-{n}", Known(child, AttributionSource.TRACK, 0.95), SpeakerKind.CHILD, 800,
                        RedactedText("apple"), False)
    assert not hasattr(r.committer.apply(cid, obs), "code")
    return [r.committer.apply(cid, CreditChild(f"cr-{n}", 1, at(1), "main", child, f"u-{n}"))]


def test_a_write_that_names_a_child_is_refused_when_the_revocation_committed_first_and_other_children_go_on(rig: Rig) -> None:
    cid = open_class(rig)
    (out,) = _credit(rig, cid, "c1", 1)
    assert any(type(e).__name__ == "ChildCredited" for e in out.events), out  # type: ignore[union-attr]
    rig.family.command("c1", RevokeConsent())  # the guardian withdraws: the gate row changes first
    (refused,) = _credit(rig, cid, "c1", 2)
    assert getattr(refused, "code", "") == "gate_refused"
    assert len([e for e in rig.store.stored(cid) if type(e.event).__name__ == "ChildCredited"]) == 1  # nothing was written for the refused one
    (ok,) = _credit(rig, cid, "c2", 3)
    assert any(type(e).__name__ == "ChildCredited" for e in ok.events), ok  # the other child is unaffected (FAM-D29)


def test_the_store_raises_the_gate_refusal_itself_below_the_committer(rig: Rig) -> None:
    cid = open_class(rig)
    rig.family.command("c1", RevokeConsent())
    obs = ObserveSpeech("obs-9", 1, at(1), "main", "u-9", Known("c1", AttributionSource.TRACK, 0.95), SpeakerKind.CHILD, 800, RedactedText("apple"))
    rig.store.execute(cid, obs)
    with pytest.raises(GateRefused):
        rig.store.execute(cid, CreditChild("cr-9", 1, at(1), "main", "c1", "u-9"))


def test_a_class_sees_only_its_own_rows_under_the_application_login(rig: Rig) -> None:
    a, b = open_class(rig, "cl-a", ("c1",)), open_class(rig, "cl-b", ("c2",))

    async def seen() -> tuple[list[str], list[str]]:
        connection = await asyncpg.connect(host=rig.database.socket_dir, user=rig.login, database=rig.database.name)
        try:
            async with connection.transaction():
                await connection.execute(f"SET LOCAL ROLE {APP}")
                await connection.execute("SELECT set_config('app.class_id', $1, true)", a)
                mine = [r["class_id"] for r in await connection.fetch("SELECT DISTINCT class_id FROM facilitation.events")]
                idx = [r["class_id"] for r in await connection.fetch("SELECT class_id FROM facilitation.class_index")]
                return mine, idx
        finally:
            await connection.close()

    mine, idx = asyncio.run(seen())
    assert mine == [a] and idx == [a] and b not in mine
