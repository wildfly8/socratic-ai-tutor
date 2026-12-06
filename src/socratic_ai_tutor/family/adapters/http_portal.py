"""The portal's HTTP application: the API of `004-family` over its finished services (FAM-I1 to FAM-P2) for a minor's guardian, an
adult learner and a minor learner (FAM-D38), and the built web client (`web/portal.html`) when it is given the build's directory.

`create_portal_app` takes the services (`PortalServices`), the two authenticators (`Authenticators`: a guardian's and a learner's), the
catalog of legal texts and a `PortalConfig`, and returns a FastAPI application whose every response carries the headers of
`http_portal_security`, whose every state-changing request is guarded against cross-site forgery, and whose every route that is not
a sign-in or an enrolment works for the person that an authenticator names and for nobody else's rows (`http_portal_routes`).

The configuration is checked when the application is made (`configuration_problems`). A production profile is refused while any
legal text is still a draft (the consent texts and the AI notice await the owner, FAM-Q3 and FAM-Q18), while an authenticator is
the development fake (a real sign-in is a vendor and an owner decision, FAM-Q9), while the allowed origins are not named and secure,
and while an admitted jurisdiction names no legal review (FAM-D34). What is admitted is the deployment's configuration, closed by
default: nobody can enrol until it says otherwise. A profile that is not named, or not known, is production: unknown means strict.
A development or test profile is served, and says what it would be refused for in its log.

Run it behind TLS and without a server access log (a path holds a learner's id): `uvicorn --no-access-log`. What the application logs
is counts only: the method, the route's template, the status and the time.
"""

from __future__ import annotations

import logging
import os
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from socratic_ai_tutor.family.adapters.http_portal_auth import Authenticators
from socratic_ai_tutor.family.adapters.http_portal_models import BODY_FIELDS
from socratic_ai_tutor.family.adapters.http_portal_routes import build_api
from socratic_ai_tutor.family.adapters.http_portal_security import (
    MAX_BODY_BYTES,
    AccessLogMiddleware,
    BodyLimitMiddleware,
    GuardMiddleware,
    PortalError,
    PortalMetrics,
    SecurityHeadersMiddleware,
    error_body,
    error_response,
)
from socratic_ai_tutor.family.adapters.http_portal_services import PortalServices
from socratic_ai_tutor.family.adapters.http_portal_texts import PortalTextCatalog
from socratic_ai_tutor.family.application.consent import PILOT_SCOPES
from socratic_ai_tutor.family.application.enrolment import CLOSED, EnrolmentPolicy, EnrolmentService
from socratic_ai_tutor.family.domain.learner_gate import CORE
from socratic_ai_tutor.shared.clock import Clock, SystemClock

ENV_VAR = "SOCRATIC_AI_TUTOR_ENV"  # the name only: the platform's variable, read the way its startup check reads it
PROFILES = frozenset({"development", "test", "production"})
PORTAL_DOCUMENT = "portal.html"
ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"  # the build names its assets by their content


def profile_of(environ: Mapping[str, str]) -> str:
    """The profile the process says it runs in: `development` and `test` are what they say; anything else, or nothing, is production."""
    value = environ.get(ENV_VAR, "").strip().lower()
    return value if value in ("development", "test") else "production"


@dataclass(frozen=True)
class PortalConfig:
    profile: str = "production"  # a profile that is not development or test is production
    allowed_origins: frozenset[str] = frozenset()  # the origins that a state-changing request may come from; none: the request's own
    offered_scopes: frozenset[str] = PILOT_SCOPES  # what the consent screen offers (`ConsentPolicy.allowed_scopes`)
    enrolment: EnrolmentPolicy = CLOSED  # the bands and jurisdictions admitted: closed by default, the deployment's to open (FAM-D34)
    max_body_bytes: int = MAX_BODY_BYTES
    deletion_ttl_s: int = 10 * 60  # how long the step between asking for a deletion and confirming it lasts

    @property
    def is_production(self) -> bool:
        return self.profile not in ("development", "test")


class PortalConfigurationError(Exception):
    """A production profile was about to start with a setting that it must not have. `codes` name the settings, never their content."""

    def __init__(self, codes: tuple[str, ...]) -> None:
        super().__init__("the portal's configuration is refused: " + ", ".join(codes))
        self.codes = codes


def configuration_problems(config: PortalConfig, authenticators: Any, texts: PortalTextCatalog) -> tuple[str, ...]:
    """What a production profile would be refused for, as codes; the same list for any profile, so that a development server can say
    what is left to do. `authenticators` is the pair (`Authenticators`) or one authenticator: any that declares itself development-only
    is refused."""
    problems = [f"draft-text:{text_id}" for text_id in texts.draft_ids()]
    if getattr(authenticators, "development_only", False):
        problems.append("development-authenticator")
    if not config.allowed_origins:
        problems.append("no-allowed-origins")
    problems += [f"insecure-origin:{origin}" for origin in sorted(config.allowed_origins) if not origin.startswith("https://")]
    problems += [f"enrolment:{problem}" for problem in config.enrolment.problems()]
    return tuple(problems)


def wiring_problems(services: PortalServices, texts: PortalTextCatalog, config: PortalConfig) -> tuple[str, ...]:
    """What is wrong whatever the profile: the consent flow must show the AI notice of the catalog that the portal serves (or a guardian
    would be asked to read one text and consent to another's version), and the consent screen offers `core` and only the scopes that it has
    words for (`vision` is the owner's to open, AGENTS.md, and the portal never mentions the camera)."""
    problems: list[str] = []
    if services.consent.offer(frozenset()).ai_notice_version != texts.current_version():
        problems.append("notice-version-mismatch")
    problems += [f"scope-not-supported:{scope}" for scope in sorted(config.offered_scopes - PILOT_SCOPES)]
    if CORE not in config.offered_scopes:
        problems.append("core-scope-not-offered")
    return tuple(problems)


class _PortalFiles(StaticFiles):
    """The built portal: its one document, its hashed assets and its icon. It never serves another page of the build (the talk
    screen's `index.html` belongs to the voice gateway), lists no directory and follows no link out of it."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        if path in (".", "", PORTAL_DOCUMENT):
            path = PORTAL_DOCUMENT
        elif path.endswith(".html"):
            return JSONResponse(error_body("not_found"), status_code=404)
        response = await super().get_response(path, scope)
        if path.startswith("assets/") and response.status_code == 200:
            response.headers["Cache-Control"] = ASSET_CACHE_CONTROL
        return response


def create_portal_app(
    services: PortalServices,
    authenticators: Authenticators,
    texts: PortalTextCatalog,
    config: PortalConfig,
    *,
    clock: Clock | None = None,
    static_dir: str | os.PathLike[str] | None = None,
    logger: logging.Logger | None = None,
) -> FastAPI:
    log = logger or logging.getLogger("socratic_ai_tutor.family.portal")
    wiring = wiring_problems(services, texts, config)
    if wiring:
        raise PortalConfigurationError(wiring)  # a defect in any profile, not a question of what a profile may serve
    problems = configuration_problems(config, authenticators, texts)
    if config.is_production and problems:
        raise PortalConfigurationError(problems)
    if problems:
        log.warning("portal.profile profile=%s would_be_refused_in_production=%d", config.profile, len(problems))

    clock = clock or SystemClock()
    csrf_key = secrets.token_bytes(32)  # thrown away with the process: a token of one run means nothing to the next
    metrics = PortalMetrics()
    app = FastAPI(title="Socratic AI Tutor portal", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.metrics = metrics

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(build_api(
        services=services, authenticators=authenticators, enrolment=EnrolmentService(services.household, config.enrolment), texts=texts,
        clock=clock, csrf_key=csrf_key, offered_scopes=config.offered_scopes, deletion_ttl_s=config.deletion_ttl_s, logger=log))

    # --- answers that never echo what was sent --------------------------------------------------------------------------------

    @app.exception_handler(PortalError)
    async def portal_error(_request: Request, error: PortalError) -> JSONResponse:
        return error_response(error)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError) -> JSONResponse:
        field = next((str(part) for entry in error.errors() for part in reversed(entry.get("loc", ())) if str(part) in BODY_FIELDS), None)
        return JSONResponse(error_body("invalid_request", None if field is None else f"{field}_invalid"), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, error: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(error.status_code, "refused")
        return JSONResponse(error_body(code), status_code=error.status_code, headers=getattr(error, "headers", None))

    @app.exception_handler(Exception)
    async def unhandled(_request: Request, error: Exception) -> JSONResponse:
        metrics.unhandled += 1
        log.error("portal.unhandled type=%s", type(error).__name__)  # the type and nothing else: a message can hold what was sent
        return JSONResponse(error_body("server_error"), status_code=500)

    # --- the guards, innermost first ------------------------------------------------------------------------------------------

    app.add_middleware(GuardMiddleware, csrf_key=csrf_key, allowed_origins=config.allowed_origins)
    app.add_middleware(BodyLimitMiddleware, max_bytes=config.max_body_bytes)
    app.add_middleware(AccessLogMiddleware, metrics=metrics, logger=log)
    app.add_middleware(SecurityHeadersMiddleware)

    if static_dir is not None:  # mounted last: the API and `/healthz` come first
        directory = Path(static_dir)
        if not (directory / PORTAL_DOCUMENT).is_file():
            raise ValueError("static_dir does not hold the built portal (portal.html)")
        app.mount("/", _PortalFiles(directory=directory), name="portal")
    return app
