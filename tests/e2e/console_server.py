"""The server of the teacher console's end-to-end test: the real console API (`platform.adapters.http_console`: its guards, its routes, its
scope check, its idempotency) over a scripted class, with the development operator authenticator, serving the built screen, on a free port.

The class is **scripted**, not decided: `ScriptedClass` is a small model of the rows of `011`'s `teacher-console-api.md` (what each command
does to the view, what `decide` would refuse, which codes come back), enough to drive the screen. The aggregate and its runner are `011`'s
application pass, which is not built; when it is, a test of the same shape runs the screen against it. Run by `test_console.py` in a thread of
the test process (so that the test can read what the server saw); run by hand it serves the built console for you to try, with synthetic
children only:

    cd web && npm ci && npm run build && cd ..
    python -m tests.e2e.console_server --static web/dist --port 8099     # then open http://127.0.0.1:8099/

`/` signs you in as the development operator `T-1` (a session cookie from the fake authenticator, which the console's production check
refuses) and opens the console. `T-1` runs `class-1` (running, in its activity, five synthetic children) and `class-2` (open, not started);
`T-2` runs `class-3`, which `T-1` can never see. While you try it, `/_e2e/` has the controls that a test uses to make things happen (an
alert, a child speaking, Lumi leaving the room, a dropped stream): `curl -X POST :8099/_e2e/inject -d '{"op":"alert","kind":"safety_hold",...}'`.

Every text on the screen is a draft and says so. Nothing here contacts anyone, nothing is stored, and no log line holds a name.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import logging
import mimetypes
import socket
import threading
import time
from collections import Counter
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from arkacademy.platform.adapters.fake_console import FakeOperatorAuthenticator
from arkacademy.platform.adapters.http_console import ConsoleConfig, create_console_app
from arkacademy.platform.adapters.http_console_security import SESSION_COOKIE, ConsoleMetrics, SecurityHeadersMiddleware
from arkacademy.platform.application.console import ConsoleCommand, ConsoleHost, ConsoleReply
from arkacademy.platform.domain.production import Environment
from arkacademy.shared.scope import ClassScope

CANARY = "Qxc-canary-words"  # a text that a view must never make the screen show: it rides in fields the contract does not have
CHILDREN = (("c1", "Ji-woo"), ("c2", "Min-seo"), ("c3", "Ha-eun"), ("c4", "Do-yun"), ("c5", "Seo-jun"))
PHASES = (("WarmUp", 300), ("Activity", 600), ("Review", 300), ("Close", 120))
CLOSE = object()
PAGES = frozenset({"/console.html"})  # the one page this server serves: the talk screen's and the portal's belong to their servers


def pacific_now() -> str:
    """A moment with its Pacific offset (the console shows it in Pacific time). The script's own clock stands still: 2026-12-02 10:41:00 PT."""
    return "2026-12-02T10:41:00-08:00"


@dataclass
class Child:
    id: str
    nickname: str
    present: bool = True
    eligible: bool = True
    released: bool = False


@dataclass
class Room:
    id: str
    kind: str
    mode: str = "Live"
    holder: str = "Free"
    holder_nickname: str | None = None
    since_s: int = 0
    lumi: str = "listening"
    members: list[str] = field(default_factory=list)
    ladder: dict[str, int] | None = None
    drift: list[str] = field(default_factory=list)


@dataclass
class ScriptedClass:
    """One class as the console sees it. Commands change it as `011`'s table says; `inject` changes it as the world would."""

    class_id: str
    status: str = "Running"
    cursor: int = 1
    phase_elapsed: int = 410
    total_remaining: int = 1480
    ended_reason: str | None = None
    teachers: list[dict[str, Any]] = field(default_factory=lambda: [{"id": "T-1", "console_connected": True}])
    children: dict[str, Child] = field(default_factory=dict)
    rooms: dict[str, Room] = field(default_factory=dict)
    alerts: list[dict[str, Any]] = field(default_factory=list)
    facilitator: dict[str, Any] = field(default_factory=lambda: {"alive": True, "heartbeat_age_s": 2})
    last_ack: dict[str, float] = field(default_factory=dict)  # a room's last acknowledgement (monotonic seconds)
    leak: bool = False

    # --- the view -----------------------------------------------------------------------------------------------------------

    def member(self, child: Child) -> dict[str, Any]:
        row: dict[str, Any] = {"id": child.id, "nickname": child.nickname, "present": child.present, "eligible": child.eligible, "released": child.released}
        if self.leak:  # what the contract does not have: the screen must not show it
            row.update({"transcript": CANARY, "guardian_email": f"{CANARY}@synthetic.example", "minutes_today": 17, "progress": {"words": 41}})
        return row

    def view(self, parts: tuple[str, ...] = ("class", "teachers", "rooms", "alerts", "facilitator")) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if "class" in parts:
            kind, budget = PHASES[min(self.cursor, len(PHASES) - 1)]
            out["class"] = {
                "status": self.status,
                "phase": None if self.status == "Open" else {"index": self.cursor, "kind": kind, "elapsed_s": self.phase_elapsed, "budget_s": budget},
                "remaining_s": self.total_remaining,
            }
            if self.ended_reason is not None:
                out["class"]["ended_reason"] = self.ended_reason
        if "teachers" in parts:
            out["teachers"] = copy.deepcopy(self.teachers)
        if "rooms" in parts:
            out["rooms"] = [self._room(room) for room in self.rooms.values()]
        if "alerts" in parts:
            out["alerts"] = copy.deepcopy(self.alerts)
        if "facilitator" in parts:
            out["facilitator"] = dict(self.facilitator)
        return out

    def _room(self, room: Room) -> dict[str, Any]:
        return {
            "id": room.id, "kind": room.kind, "mode": room.mode,
            "floor": {"holder": room.holder, "nickname": room.holder_nickname, "since_s": room.since_s},
            "lumi": {"state": room.lumi},
            "members": [self.member(self.children[c]) for c in room.members if c in self.children],
            "ladder": room.ladder, "drift": list(room.drift),
        }

    # --- the commands (teacher-console-api.md) -----------------------------------------------------------------------------

    def apply(self, name: str, params: Mapping[str, str], body: Mapping[str, object], now: float, ack_timeout_s: float) -> tuple[ConsoleReply, tuple[str, ...]]:
        """The reply to a command and the parts of the view that it changed. A refusal is `409` with a code of `011`'s closed list."""
        everything = ("class", "teachers", "rooms", "alerts", "facilitator")
        refuse = lambda code, status=409: (ConsoleReply(status, code=code), ())  # noqa: E731
        ok = lambda *parts: (ConsoleReply(204), parts)  # noqa: E731
        if self.status == "Ended" and name != "console.ack":
            return refuse("class-ended")
        room = self.rooms.get(params.get("room_id", ""))
        if name in ("console.takeover", "console.release", "console.invite", "console.ack") and room is None:
            return refuse("not_found", 404)
        if name == "console.start":
            if self.status != "Open" or not all(t["console_connected"] for t in self.teachers):
                return refuse("stale")
            self.status, self.cursor, self.phase_elapsed = "Running", 0, 0
            self.total_remaining = sum(b for _, b in PHASES)
            return ok("class")
        if name == "console.pause":
            for r in self.rooms.values():
                if r.mode == "Live":
                    r.mode, r.holder, r.holder_nickname, r.lumi = "Paused", "Free", None, "held"
            return ok("rooms")
        if name == "console.resume":
            for r in self.rooms.values():
                if r.mode in ("Paused", "HandedBack", "SafetyHold"):
                    r.mode, r.lumi, r.ladder, r.drift = "Live", "listening", None, []
            return ok("rooms")
        if name == "console.skip":
            if self.status != "Running" or self.cursor >= len(PHASES) - 1:
                return refuse("stale")
            self.cursor, self.phase_elapsed = self.cursor + 1, 0
            return ok("class")
        if name == "console.takeover":
            assert room is not None
            room.mode, room.holder, room.holder_nickname, room.lumi, room.since_s = "TakenOver", "Teacher", None, "held", 0
            return ok("rooms")
        if name == "console.release":
            assert room is not None
            if room.mode != "TakenOver":
                return refuse("stale")
            room.mode, room.holder, room.lumi, room.since_s = "Live", "Free", "listening", 0
            return ok("rooms")
        if name == "console.invite":
            assert room is not None
            child = self.children.get(str(body.get("participant_id", "")))
            if room.mode != "Live" or child is None or not (child.present and child.eligible and not child.released) or child.id not in room.members:
                return refuse("not-invitable")
            room.holder, room.holder_nickname, room.since_s, room.lumi = "Child", child.nickname, 0, "listening"
            return ok("rooms")
        if name == "console.remove_child":
            child = self.children.pop(params.get("participant_id", ""), None)
            if child is None:
                return refuse("not_found", 404)
            for r in self.rooms.values():
                r.members = [c for c in r.members if c != child.id]
            return ok("rooms")
        if name == "console.cue":
            for r in self.rooms.values():
                if r.mode == "Live" and "TeacherCue" not in r.drift:
                    r.drift.append("TeacherCue")
                    r.ladder = {"rung": 1, "rungs": 4}
            return ok("rooms")
        if name == "console.open_breakout":
            if now - self.last_ack.get("main", float("-inf")) > ack_timeout_s:
                return refuse("no-acknowledgement")
            members = body.get("members")
            main = self.rooms["main"]
            if not isinstance(members, list) or not members or any(m not in main.members for m in members):
                return refuse("not-invitable")
            number = sum(1 for r in self.rooms.values() if r.kind == "breakout") + 1
            self.rooms[f"b{number}"] = Room(f"b{number}", "breakout", members=[str(m) for m in members])
            main.members = [c for c in main.members if c not in members]
            self.last_ack[f"b{number}"] = now
            return ok("rooms")
        if name == "console.ack":
            assert room is not None
            alert_id = body.get("alert_id")
            if isinstance(alert_id, str):
                for alert in self.alerts:
                    if alert["id"] == alert_id:
                        alert["acknowledged"] = True
                return ok("alerts")
            self.last_ack[room.id] = now
            return ok()
        if name == "console.end":
            self.status, self.ended_reason = "Ended", "TeacherEnded"
            return ok(*everything)
        return refuse("stale")


class ScriptedConsoleBackend:
    """`ConsoleBackend` over `ScriptedClass`es: the commands (idempotent by (class, key), as `011`'s are), the stream, and what a test did to both."""

    def __init__(self, classes: Mapping[str, ScriptedClass], ack_timeout_s: float = 30.0) -> None:
        self.classes = dict(classes)
        self.ack_timeout_s = ack_timeout_s
        self.commands: Counter[str] = Counter()  # by name: nothing a child is called appears here
        self.keys: list[str] = []
        self.applied: list[str] = []  # the commands that changed something, in order, by name
        self._first: dict[tuple[str, str], ConsoleReply] = {}
        self._queues: dict[str, list[asyncio.Queue[Any]]] = {}
        self.streams_opened = 0
        self.streams_closed = 0
        self.garbage = 0

    # --- ConsoleBackend ------------------------------------------------------------------------------------------------------

    async def handle(self, command: ConsoleCommand) -> ConsoleReply:
        if not isinstance(command.scope, ClassScope):  # `open_class`: this server has the classes it was given
            return ConsoleReply(200, {"class_id": next(iter(self.classes))})
        class_id = command.scope.class_id
        known = self._first.get((class_id, command.idempotency_key))
        if known is not None:
            return known  # a command with a known key returns the first reply: nothing is applied twice
        self.commands[command.name] += 1
        self.keys.append(command.idempotency_key)
        scripted = self.classes.get(class_id)
        if scripted is None:
            return ConsoleReply(404, code="not_found")
        reply, parts = scripted.apply(command.name, command.params, command.body, time.monotonic(), self.ack_timeout_s)
        if parts:
            self.applied.append(command.name)
            self.publish(class_id, parts)
        self._first[(class_id, command.idempotency_key)] = reply
        return reply

    async def view(self, scope: ClassScope) -> AsyncIterator[Mapping[str, object]]:
        class_id = scope.class_id
        queue: asyncio.Queue[Any] = asyncio.Queue()
        self._queues.setdefault(class_id, []).append(queue)
        self.streams_opened += 1
        try:
            yield self.classes[class_id].view()
            while True:
                message = await queue.get()
                if message is CLOSE:
                    return
                yield message
        finally:
            self._queues[class_id].remove(queue)
            self.streams_closed += 1

    # --- what a test does ----------------------------------------------------------------------------------------------------

    def publish(self, class_id: str, parts: tuple[str, ...] | None = None) -> None:
        scripted = self.classes[class_id]
        for queue in self._queues.get(class_id, []):
            queue.put_nowait(scripted.view(parts) if parts else scripted.view())

    def send_raw(self, class_id: str, message: object) -> None:
        for queue in self._queues.get(class_id, []):
            queue.put_nowait(message)

    def drop_streams(self, class_id: str) -> None:
        for queue in self._queues.get(class_id, []):
            queue.put_nowait(CLOSE)

    def inject(self, class_id: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """Something happens in the class that no teacher did. Every op is one line of what the world could do."""
        scripted = self.classes[class_id]
        op = body["op"]
        parts: tuple[str, ...] = ("rooms",)
        room = scripted.rooms.get(str(body.get("room", "main")))
        if op == "alert":
            scripted.alerts.append({"id": body["id"], "kind": body["kind"], "room": body.get("room"), "at": pacific_now(), "acknowledged": False,
                                    "nickname": body.get("nickname")})
            parts = ("alerts",)
            if body["kind"] == "safety_hold" and room is not None:
                room.mode, room.lumi, room.holder, room.holder_nickname = "SafetyHold", "held", "Free", None
                parts = ("alerts", "rooms")
            if body["kind"] == "handed_back" and room is not None:
                room.mode, room.lumi, room.ladder = "HandedBack", "handed_back", {"rung": 4, "rungs": 4}
                parts = ("alerts", "rooms")
        elif op == "floor" and room is not None:
            room.holder, room.holder_nickname, room.since_s = body["holder"], body.get("nickname"), int(body.get("since_s", 0))
            room.lumi = "speaking" if body["holder"] == "Lumi" else room.lumi
        elif op == "lumi" and room is not None:
            room.lumi = body["state"]
        elif op == "drift" and room is not None:
            room.drift, room.ladder = list(body.get("kinds", [])), body.get("ladder")
        elif op == "child":
            child = scripted.children[body["id"]]
            for key in ("present", "eligible", "released"):
                if key in body:
                    setattr(child, key, bool(body[key]))
        elif op == "facilitator":
            scripted.facilitator = {"alive": bool(body["alive"]), "heartbeat_age_s": int(body.get("age", 0))}
            parts = ("facilitator",)
        elif op == "advance":
            seconds = int(body["seconds"])
            scripted.phase_elapsed += seconds
            scripted.total_remaining = max(0, scripted.total_remaining - seconds)
            parts = ("class",)
        elif op == "teacher":
            scripted.teachers = [{"id": t["id"], "console_connected": bool(body["connected"])} for t in scripted.teachers]
            parts = ("teachers",)
        elif op == "garbage":
            self.garbage += 1
            self.send_raw(class_id, {"rooms": "not a list"})
            return {"ok": True}
        elif op == "drop":
            self.drop_streams(class_id)
            return {"ok": True}
        elif op == "expire_ack":
            scripted.last_ack.clear()
            return {"ok": True}
        elif op == "ack_lost" and room is not None and room.kind == "breakout":
            main = scripted.rooms["main"]
            main.members.extend(room.members)
            del scripted.rooms[room.id]
            scripted.alerts.append({"id": body["id"], "kind": "breakout_ack_lost", "room": room.id, "at": pacific_now(), "acknowledged": False, "nickname": None})
            parts = ("rooms", "alerts")
        elif op == "leak":
            scripted.leak = bool(body.get("on", True))
        else:
            raise ValueError("an op the script knows")
        self.publish(class_id, parts)
        return {"ok": True}

    def reset(self) -> None:
        """Every class as it was at the start, and nothing remembered: each flow of a test begins here. Open streams are closed (they reconnect)."""
        for class_id in list(self._queues):
            self.drop_streams(class_id)
        self.classes.update({"class-1": make_class("class-1"), "class-2": make_class("class-2", "Open"), "class-3": make_class("class-3")})
        self.commands.clear()
        self.keys.clear()
        self.applied.clear()
        self._first.clear()
        self.garbage = 0  # the stream counters are kept: they are read as differences

    def state(self) -> dict[str, Any]:
        """What the server saw, as names and counts: no nickname, no id of a child."""
        return {"commands": dict(self.commands), "applied": list(self.applied), "keys": list(self.keys), "streams_opened": self.streams_opened,
                "streams_closed": self.streams_closed, "streams_open": self.streams_opened - self.streams_closed}


def make_class(class_id: str, status: str = "Running") -> ScriptedClass:
    scripted = ScriptedClass(class_id, status=status)
    for child_id, nickname in CHILDREN:
        scripted.children[child_id] = Child(child_id, nickname)
    scripted.children["c5"].eligible = False  # in the room, but Lumi may not call on this child
    scripted.rooms["main"] = Room("main", "main", members=[c for c, _ in CHILDREN], holder="Child", holder_nickname="Ji-woo", since_s=3)
    if status == "Open":
        scripted.cursor, scripted.phase_elapsed, scripted.total_remaining = 0, 0, sum(b for _, b in PHASES)
        scripted.rooms["main"].holder, scripted.rooms["main"].holder_nickname, scripted.rooms["main"].lumi = "Free", None, "idle"
    return scripted


@dataclass
class ConsoleServer:
    backend: ScriptedConsoleBackend
    auth: FakeOperatorAuthenticator
    metrics: ConsoleMetrics
    app: Any
    token: str
    port: int = 0
    _server: uvicorn.Server | None = None
    _thread: threading.Thread | None = field(default=None, repr=False)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> ConsoleServer:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        config = uvicorn.Config(self.app, log_level="warning", lifespan="off", access_log=False)  # a path holds a class id: no access log
        self._server = uvicorn.Server(config)
        server = self._server
        self._thread = threading.Thread(target=lambda: asyncio.run(server.serve(sockets=[sock])), daemon=True)
        self._thread.start()
        deadline = 100
        while not server.started and deadline > 0:
            threading.Event().wait(0.05)
            deadline -= 1
        if not server.started:
            raise RuntimeError("the console's end-to-end server did not start")
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=15)

    def __enter__(self) -> ConsoleServer:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def build(static_dir: Path | None, *, ack_timeout_s: float = 30.0, keepalive_s: float = 15.0, logger: logging.Logger | None = None) -> ConsoleServer:
    classes = {"class-1": make_class("class-1"), "class-2": make_class("class-2", "Open"), "class-3": make_class("class-3")}
    backend = ScriptedConsoleBackend(classes, ack_timeout_s)
    auth = FakeOperatorAuthenticator()
    token = auth.issue("T-1", ["class-1", "class-2"])
    other = auth.issue("T-2", ["class-3"])
    metrics = ConsoleMetrics()
    console = create_console_app(ConsoleHost(auth, backend), ConsoleConfig(Environment.TEST, keepalive_s=keepalive_s), metrics=metrics, logger=logger)
    holder: dict[str, ConsoleServer] = {}

    async def login(request: Request) -> Response:
        who = request.query_params.get("as", "T-1")
        session = {"T-1": token, "T-2": other}.get(who)
        if session is None:
            return JSONResponse({"error": "not_found"}, status_code=404)
        target = request.query_params.get("to", "/console.html")
        response = RedirectResponse(target if target.startswith("/") and not target.startswith("//") else "/console.html", status_code=303)
        response.set_cookie(SESSION_COOKIE, session, secure=True, httponly=True, samesite="strict", path="/")
        return response

    async def logout(_request: Request) -> Response:
        auth.revoke(token)
        return JSONResponse({"ok": True})

    async def state(_request: Request) -> Response:
        return JSONResponse(holder["server"].backend.state())

    async def reset(_request: Request) -> Response:
        backend.reset()
        return JSONResponse({"ok": True})

    async def inject(request: Request) -> Response:
        body = await request.json()
        return JSONResponse(backend.inject(str(body.get("class", "class-1")), body))

    async def snapshot(request: Request) -> Response:
        return JSONResponse(classes[request.path_params["class_id"]].view())

    e2e = Starlette(routes=[
        Route("/_e2e/login", login),
        Route("/_e2e/logout", logout, methods=["POST"]),
        Route("/_e2e/reset", reset, methods=["POST"]),
        Route("/_e2e/state", state),
        Route("/_e2e/inject", inject, methods=["POST"]),
        Route("/_e2e/view/{class_id}", snapshot),
    ])
    dist = static_dir.resolve() if static_dir is not None else None

    async def static(scope: Scope, receive: Receive, send: Send) -> None:
        path = scope["path"]
        if path == "/":
            await RedirectResponse("/_e2e/login", status_code=303)(scope, receive, send)
            return
        found = None
        if dist is not None and scope["method"] in ("GET", "HEAD"):
            candidate = (dist / path.lstrip("/")).resolve()
            allowed = path in PAGES or path == "/favicon.svg" or path.startswith("/assets/")
            if allowed and candidate.is_file() and dist in candidate.parents:
                found = candidate
        if found is None:
            await JSONResponse({"error": "not_found"}, status_code=404)(scope, receive, send)
            return
        kind = mimetypes.guess_type(found.name)[0] or "application/octet-stream"
        await Response(found.read_bytes(), media_type=kind)(scope, receive, send)

    async def router(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        path = scope["path"]
        if path.startswith("/api/") or path == "/healthz":
            await console(scope, receive, send)
        elif path.startswith("/_e2e/"):
            await e2e(scope, receive, send)
        else:
            await static(scope, receive, send)

    server = ConsoleServer(backend, auth, metrics, SecurityHeadersMiddleware(router), token)
    holder["server"] = server
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the built teacher console with a scripted class and synthetic children, for trying it by hand")
    parser.add_argument("--static", type=Path, default=Path("web/dist"), help="the built site (npm run build in web/)")
    parser.add_argument("--port", type=int, default=8099)
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")  # the console's own lines are counts only
    server = build(arguments.static)
    config = uvicorn.Config(server.app, host="127.0.0.1", port=arguments.port, log_level="warning", lifespan="off", access_log=False)
    print(f"teacher console on http://127.0.0.1:{arguments.port}/  (signs you in as the development operator T-1: class-1 is running, class-2 is open)")
    uvicorn.Server(config).run()


if __name__ == "__main__":
    main()
