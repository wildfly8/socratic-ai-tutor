"""`FacilitationConsole` behind 009's console contract (specs/011-facilitation T070): commands answered with the four codes, the retried
request adopted, the alert acknowledged, the view's fields, and the timer, running-classes and hand-back ports. Synthetic data only."""

from __future__ import annotations

import asyncio

from arkacademy.facilitation.application.hosting import AlertBoard, ClassRegistry, FacilitationConsole
from arkacademy.platform.application.console import ConsoleCommand
from arkacademy.shared.ids import ClassId, OperatorId
from arkacademy.shared.scope import ClassScope
from tests.integration.facilitation.app_harness import CLASS, TEACHER, World


def make(world: World | None = None) -> tuple[World, FacilitationConsole, ClassRegistry, AlertBoard]:
    w = world or World()
    registry, board = ClassRegistry(), AlertBoard()
    registry.add(w.runner(), w.clock.now())
    return w, FacilitationConsole(w.store, w.committer, w.clock, registry, board, poll_s=0.0), registry, board


def cmd(name: str, key: str, params: dict[str, str] | None = None, body: dict[str, object] | None = None) -> ConsoleCommand:
    return ConsoleCommand(f"console.{name}", ClassScope(ClassId(CLASS), OperatorId(TEACHER)), params or {}, body or {}, key)


def run(coro):  # type: ignore[no-untyped-def]
    return asyncio.run(coro)


def test_a_pause_is_applied_once_and_a_retry_is_adopted() -> None:
    w, console, *_ = make()
    first = run(console.handle(cmd("pause", "k1", {"room_id": "main"})))
    n = len(w.store.events(CLASS)) if hasattr(w.store, "events") else None
    again = run(console.handle(cmd("pause", "k1", {"room_id": "main"})))
    assert first.status == again.status
    assert n is None or len(w.store.events(CLASS)) == n
    view = console.view_now(CLASS)
    assert view is not None and view["rooms"][0]["mode"] != "Live"


def test_a_refusal_carries_one_of_the_four_codes() -> None:
    _, console, *_ = make()
    reply = run(console.handle(cmd("invite", "k2", {"room_id": "main"}, {"participant_id": "nobody"})))
    assert reply.status == 409 and reply.code in {"not-invitable", "no-acknowledgement", "class-ended", "stale"}
    assert run(console.handle(cmd("cue", "k3", {"room_id": "main"}, {"kind": "bogus"}))).code == "stale"


def test_the_view_carries_the_fields_the_console_screen_reads() -> None:
    _, console, *_ = make()
    view = console.view_now(CLASS)
    assert view is not None
    assert view["class"]["ended_reason"] is None and view["class"]["status"] in ("Running", "Closing")
    room = view["rooms"][0]
    assert room["kind"] and {"id", "nickname", "eligible"} <= set(room["members"][0]) and "mode" in room
    assert view["facilitator"]["alive"] is True


def test_a_silent_runner_raises_the_facilitator_lost_alert_and_acknowledging_it_shows_in_the_view() -> None:
    w, console, *_ = make()
    w.clock.advance(60)
    alerts = console.view_now(CLASS)["alerts"]  # type: ignore[index]
    assert [a["kind"] for a in alerts] == ["facilitator_lost"] and alerts[0]["acknowledged"] is False
    assert run(console.handle(cmd("ack", "k4", {"room_id": "main"}, {"alert_id": alerts[0]["id"]}))).status == 204
    assert console.view_now(CLASS)["alerts"][0]["acknowledged"] is True  # type: ignore[index]
    assert run(console.handle(cmd("ack", "k5", {"room_id": "main"}, {"alert_id": "a-99"}))).code == "stale"


def test_the_running_classes_and_the_hand_back_end_the_class_once() -> None:
    _w, console, *_ = make()
    assert [r.scope.class_id for r in run(console.running())] == [CLASS]
    scope = ClassScope(ClassId(CLASS), OperatorId(TEACHER))
    run(console.hand_back_and_end(scope))
    run(console.hand_back_and_end(scope))
    assert console.view_now(CLASS)["class"]["status"] == "Ended"  # type: ignore[index]
    assert run(console.running()) == []


def test_a_timer_for_a_class_without_a_runner_is_raised_to_be_delivered_again() -> None:
    from arkacademy.platform.domain.class_timers import Timer, TimerKind

    w = World()
    console = FacilitationConsole(w.store, w.committer, w.clock, ClassRegistry(), AlertBoard())
    timer = Timer(CLASS, "t1", TimerKind.WATCHDOG, w.clock.now())
    try:
        run(console.deliver(ClassScope(ClassId(CLASS), OperatorId(TEACHER)), timer))
    except LookupError:
        return
    raise AssertionError("expected LookupError")


def test_the_view_stream_yields_the_view_and_ends_with_the_class() -> None:
    _w, console, *_ = make()

    async def go() -> list[object]:
        out: list[object] = []
        async for v in console.view(ClassScope(ClassId(CLASS), OperatorId(TEACHER))):
            out.append(v)
            if len(out) == 1:
                await console.hand_back_and_end(ClassScope(ClassId(CLASS), OperatorId(TEACHER)))
        return out

    seen = run(go())
    assert len(seen) >= 2 and seen[-1]["class"]["status"] == "Ended"  # type: ignore[index]
