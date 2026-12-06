"""The server of the parent portal's end-to-end test: the real portal (its API, its guards, its built screens) over the real family services
on the in-memory storage, with the development authenticator, a scripted tutoring service and a scripted progress report, on a free port.

Run by `test_portal.py` in a thread of the test process (so the test can read what the services saw); run by hand it serves the built portal
for you to try with synthetic data only:

    cd web && npm ci && npm run build && cd ..
    python -m tests.e2e.portal_server --static web/dist --port 8098      # then open http://127.0.0.1:8098/

Sign in as a guardian as `alpha` or `beta` (two households with no learner yet), or as `canary` (one learner, whom the other two never see);
or create an account (the deployment admits adults and minors in `US` and `GB`). A guardian's consent screen accepts the signed-form references
`form-synthetic-1` and `form-synthetic-2`; an adult's own consent needs no reference. Every text is a draft and is marked as one: this is a `test` profile, which the
portal's production check would refuse. Nothing here contacts anyone, and the clock stands still unless a test moves it.

Test-only routes live under `/_e2e/`, outside the portal application, which stays exactly what the portal serves.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import socket
import threading
from dataclasses import dataclass, field
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from socratic_ai_tutor.family.adapters.http_portal import PortalConfig
from socratic_ai_tutor.family.domain.household import Jurisdiction, TimeZone
from socratic_ai_tutor.family.domain.learner_gate import SetSafetyBlock
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from tests.fixtures.family.world import World
from tests.unit.family.portal_support import OPEN, PortalRig, ScriptedProgress, ScriptedTutoring, make_rig, week_of_progress

CANARY_NICKNAME = "Qxc-synthetic"  # the learner of the third household: a canary that the pages of `alpha` and `beta` must never show


@dataclass
class PortalServer:
    world: World
    rig: PortalRig
    tutoring: ScriptedTutoring
    progress: ScriptedProgress
    app: Starlette
    canary_learner: str
    port: int = 0
    _server: uvicorn.Server | None = None
    _thread: threading.Thread | None = field(default=None, repr=False)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def state(self) -> dict:
        """What the services saw, as counts and statuses: nothing a learner said and no nickname."""
        world = self.world
        with world.db.begin(role="socratic_ai_tutor_notifier") as tx:
            known = world.gate_rows.learner_ids(tx)
            statuses = {learner: world.gate_rows.consent_of(tx, learner).value for learner in known}  # type: ignore[union-attr]
        return {
            "lessons_started": len(self.tutoring.started),
            "lessons_closed": [reason for _learner, _session, reason in self.tutoring.closed],
            "consent": statuses,
            "reports_read": self.progress.calls,
            "verifications": len(world.verifier.requests),
            "outbox": [row.topic for row in world.outbox.pending()],
        }

    # --- running ---------------------------------------------------------------------------------------------------------

    def start(self) -> PortalServer:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        config = uvicorn.Config(self.app, log_level="warning", lifespan="off", access_log=False)  # a path holds a learner's id: no access log
        self._server = uvicorn.Server(config)
        server = self._server
        self._thread = threading.Thread(target=lambda: asyncio.run(server.serve(sockets=[sock])), daemon=True)
        self._thread.start()
        deadline = 100
        while not server.started and deadline > 0:
            threading.Event().wait(0.05)
            deadline -= 1
        if not server.started:
            raise RuntimeError("the portal's end-to-end server did not start")
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=15)

    def __enter__(self) -> PortalServer:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def build(static_dir: Path | None) -> PortalServer:
    world = World()
    rig = make_rig(world, config=PortalConfig(profile="test", enrolment=OPEN), static_dir=static_dir,
                   logger=logging.getLogger("socratic_ai_tutor.family.portal"))
    households = {}
    for persona in ("alpha", "beta", "canary"):
        created = world.household.create_household(GuardianContact(f"{persona}@synthetic.example"), "sms")
        rig.guardian_auth.register(persona, created.guardians[0].guardian_id)
        households[persona] = created.guardians[0].guardian_id
    added = world.household.add_learner(world.household.guardian_scope(households["canary"]), Nickname(CANARY_NICKNAME), Jurisdiction("US"),
                                      TimeZone("UTC"))
    canary_learner = added.learner_id  # type: ignore[union-attr]
    tutoring, progress = rig.tutoring, rig.progress

    holder: dict[str, PortalServer] = {}

    async def state(_request: Request) -> JSONResponse:
        return JSONResponse(holder["server"].state())

    async def set_progress(request: Request) -> JSONResponse:
        learner_id = (await request.json())["learner_id"]
        progress.set(learner_id, **week_of_progress())
        return JSONResponse({"ok": True})

    async def block(request: Request) -> JSONResponse:
        body = await request.json()
        world.command(body["learner_id"], SetSafetyBlock(body["cause"]))
        return JSONResponse({"ok": True})

    async def advance(request: Request) -> JSONResponse:
        world.clock.advance(float((await request.json())["seconds"]))  # type: ignore[attr-defined]
        return JSONResponse({"now": world.clock.now().isoformat()})

    async def lesson_start(request: Request) -> JSONResponse:
        session = tutoring.start((await request.json())["learner_id"])
        return JSONResponse({"session": session if isinstance(session, str) else None})

    async def tutoring_outage(request: Request) -> JSONResponse:
        tutoring.fail = bool((await request.json())["fail"])
        return JSONResponse({"fail": tutoring.fail})

    app = Starlette(routes=[
        Route("/_e2e/state", state),
        Route("/_e2e/progress", set_progress, methods=["POST"]),
        Route("/_e2e/safety-block", block, methods=["POST"]),
        Route("/_e2e/advance", advance, methods=["POST"]),
        Route("/_e2e/tutoring", tutoring_outage, methods=["POST"]),
        Route("/_e2e/lesson-start", lesson_start, methods=["POST"]),
        Mount("/", app=rig.app),
    ])
    server = PortalServer(world, rig, tutoring, progress, app, canary_learner)
    holder["server"] = server
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the built parent portal with synthetic data, for trying it by hand")
    parser.add_argument("--static", type=Path, default=Path("web/dist"), help="the built site (npm run build in web/)")
    parser.add_argument("--port", type=int, default=8098)
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")  # the portal's own lines are counts only
    server = build(arguments.static)
    config = uvicorn.Config(server.app, host="127.0.0.1", port=arguments.port, log_level="warning", lifespan="off", access_log=False)
    print(f"parent portal on http://127.0.0.1:{arguments.port}/  (guardians alpha, beta, canary; signed forms: form-synthetic-1, form-synthetic-2; or create an account)")
    uvicorn.Server(config).run()


if __name__ == "__main__":
    main()
