"""The server of the parent portal's end-to-end test: the real portal (its API, its guards, its built screens) over the real family services
on the in-memory storage, with the development authenticator, a scripted tutoring service and a scripted progress report, on a free port.

Run by `test_portal.py` in a thread of the test process (so the test can read what the services saw); run by hand it serves the built portal
for you to try with synthetic data only:

    cd web && npm ci && npm run build && cd ..
    python -m tests.e2e.portal_server --static web/dist --port 8098      # then open http://127.0.0.1:8098/

Sign in as `alpha` or `beta` (two households with no child yet), or as `canary` (one child, whom the other two never see). The consent
screen accepts the signed-form references `form-synthetic-1` and `form-synthetic-2`. Every text is a draft and is marked as one: this is a `test` profile, which the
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

from socratic_ai_tutor.family.adapters.http_portal import PortalConfig, create_portal_app
from socratic_ai_tutor.family.adapters.http_portal_auth import FakeGuardianAuthenticator
from socratic_ai_tutor.family.adapters.http_portal_services import GuardianGateAccess, PortalServices
from socratic_ai_tutor.family.adapters.http_portal_texts import PortalTextCatalog
from socratic_ai_tutor.family.application.consent import ConsentPolicy, ConsentService
from socratic_ai_tutor.family.domain.child_gate import SetSafetyBlock
from socratic_ai_tutor.shared.childdata import GuardianContact, Interests, Nickname
from tests.fixtures.family.world import World
from tests.unit.family.portal_support import ScriptedLabels, ScriptedProgress, ScriptedTutoring, week_of_progress

CANARY_NICKNAME = "Qxc-synthetic"  # the child of the third household: a canary that the pages of `alpha` and `beta` must never show


@dataclass
class PortalServer:
    world: World
    auth: FakeGuardianAuthenticator
    tutoring: ScriptedTutoring
    progress: ScriptedProgress
    app: Starlette
    canary_child: str
    port: int = 0
    _server: uvicorn.Server | None = None
    _thread: threading.Thread | None = field(default=None, repr=False)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def state(self) -> dict:
        """What the services saw, as counts and statuses: nothing a child said and no nickname."""
        world = self.world
        with world.db.begin(role="socratic_ai_tutor_notifier") as tx:
            known = world.gate_rows.child_ids(tx)
            statuses = {child: world.gate_rows.consent_of(tx, child).value for child in known}  # type: ignore[union-attr]
        return {
            "lessons_started": len(self.tutoring.started),
            "lessons_closed": [reason for _child, _session, reason in self.tutoring.closed],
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
        config = uvicorn.Config(self.app, log_level="warning", lifespan="off", access_log=False)  # a path holds a child's id: no access log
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
    texts = PortalTextCatalog()
    consent = ConsentService(world.db, world.gates, world.consents, world.reconsent_rows, world.verifier, world.registry, texts,
                             world.clock, ConsentPolicy())
    auth = FakeGuardianAuthenticator(world.household, world.clock)
    tutoring = ScriptedTutoring(world)
    progress = ScriptedProgress()
    gates = GuardianGateAccess(world.db, world.gate_rows, world.gates, world.registry, world.clock)
    services = PortalServices(world.household, consent, world.safety_ack, gates, gates, tutoring, tutoring, progress, ScriptedLabels())
    portal = create_portal_app(services, auth, texts, PortalConfig(profile="test"), clock=world.clock, static_dir=static_dir)

    households = {}
    for persona in ("alpha", "beta", "canary"):
        created = world.household.create_household(GuardianContact(f"{persona}@synthetic.example"), "sms")
        auth.register(persona, created.guardians[0].guardian_id)
        households[persona] = created.guardians[0].guardian_id
    added = world.household.add_child(world.household.guardian_scope(households["canary"]), Nickname(CANARY_NICKNAME), 5,
                                      Interests(("vehicles",)))
    canary_child = added.child_id  # type: ignore[union-attr]

    holder: dict[str, PortalServer] = {}

    async def state(_request: Request) -> JSONResponse:
        return JSONResponse(holder["server"].state())

    async def set_progress(request: Request) -> JSONResponse:
        child_id = (await request.json())["child_id"]
        progress.set(child_id, **week_of_progress(child_id))
        return JSONResponse({"ok": True})

    async def block(request: Request) -> JSONResponse:
        body = await request.json()
        world.command(body["child_id"], SetSafetyBlock(body["cause"]))
        return JSONResponse({"ok": True})

    async def advance(request: Request) -> JSONResponse:
        world.clock.advance(float((await request.json())["seconds"]))  # type: ignore[attr-defined]
        return JSONResponse({"now": world.clock.now().isoformat()})

    async def tutoring_outage(request: Request) -> JSONResponse:
        tutoring.fail = bool((await request.json())["fail"])
        return JSONResponse({"fail": tutoring.fail})

    app = Starlette(routes=[
        Route("/_e2e/state", state),
        Route("/_e2e/progress", set_progress, methods=["POST"]),
        Route("/_e2e/safety-block", block, methods=["POST"]),
        Route("/_e2e/advance", advance, methods=["POST"]),
        Route("/_e2e/tutoring", tutoring_outage, methods=["POST"]),
        Mount("/", app=portal),
    ])
    server = PortalServer(world, auth, tutoring, progress, app, canary_child)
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
    print(f"parent portal on http://127.0.0.1:{arguments.port}/  (sign in as alpha, beta or canary; signed forms: form-synthetic-1, form-synthetic-2)")
    uvicorn.Server(config).run()


if __name__ == "__main__":
    main()
