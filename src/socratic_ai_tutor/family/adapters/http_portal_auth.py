"""Who is the guardian: the port of the parent portal's authentication, and the fake that stands in for it (specs/004-family FAM-Q3).

A real guardian identity check, and the sign-in that goes with it, is a vendor and an owner decision (FAM-Q3, FAM-D5): the portal
takes a `GuardianAuthenticator`, which turns the session cookie of a request into the `GuardianScope` that every service is called
under, and never reads who the guardian is from a request's body. `FakeGuardianAuthenticator` is the stand-in for tests and for
development: it signs a session with a key drawn from the operating system when the object is made, so no key is in the repository
and a session of one run means nothing to the next, and it signs in a guardian who names a development persona that the
development server registered. It declares itself `development_only`, and a production profile refuses to start with it
(`http_portal.configuration_problems`).

A session cookie is `payload.signature` (both base64url): the payload names the guardian, the session and its end of life, the
signature is an HMAC-SHA-256 over the payload. A tampered cookie, one signed by another key, an expired one and one that was signed
out are all the same answer: no guardian.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import threading
from dataclasses import dataclass
from typing import ClassVar, Protocol

from socratic_ai_tutor.family.contracts import ScopeIssuer
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import GuardianId, is_valid_id
from socratic_ai_tutor.shared.scope import GuardianScope, ScopeError

SESSION_TTL_S = 8 * 3600
MAX_COOKIE_CHARS = 512  # a longer value is not one of ours: it is not parsed


@dataclass(frozen=True)
class SignInOptions:
    """What the sign-in screen offers: `kind` is `development` for the fake, a vendor's name for a real one; `choices` are the
    development personas that the fake knows (labels, never ids)."""

    kind: str
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class SessionGrant:
    token: str  # the value of the session cookie
    max_age_s: int


class GuardianAuthenticator(Protocol):
    """Authentication of a guardian: a port, so that the vendor is the owner's decision (FAM-Q3)."""

    development_only: bool  # a fake declares it, and a production profile refuses it

    def options(self) -> SignInOptions: ...

    def sign_in(self, proof: str) -> SessionGrant | None:
        """Exchange a proof of identity for a session; None when the proof is not recognised (no word about why)."""

    def verify(self, token: str | None) -> GuardianScope | None:
        """The guardian's scope for a session cookie, issued afresh from the household as it is now; None for no guardian."""

    def sign_out(self, token: str | None) -> None: ...


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class FakeGuardianAuthenticator:
    """Development and tests: a persona (a label the development server registered for a synthetic guardian) is the proof."""

    development_only: ClassVar[bool] = True

    def __init__(self, issuer: ScopeIssuer, clock: Clock, *, ttl_s: int = SESSION_TTL_S) -> None:
        if ttl_s <= 0:
            raise ValueError("a session lives for a positive time")
        self._issuer = issuer
        self._clock = clock
        self._ttl_s = ttl_s
        self._key = secrets.token_bytes(32)  # thrown away with the object: nothing to commit, nothing to leak
        self._personas: dict[str, str] = {}
        self._signed_out: set[str] = set()
        self._lock = threading.Lock()

    def register(self, persona: str, guardian_id: str) -> None:
        """Names a synthetic guardian that a development sign-in may use."""
        if not persona.strip() or len(persona) > 40 or not is_valid_id(guardian_id):
            raise ValueError("a persona is a short label for a guardian id")
        with self._lock:
            self._personas[persona] = guardian_id

    def options(self) -> SignInOptions:
        with self._lock:
            return SignInOptions("development", tuple(sorted(self._personas)))

    def sign_in(self, proof: str) -> SessionGrant | None:
        with self._lock:
            guardian_id = self._personas.get(proof)
        if guardian_id is None:
            return None
        payload = {"g": guardian_id, "s": secrets.token_hex(8), "e": int(self._clock.now().timestamp()) + self._ttl_s}
        body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        return SessionGrant(f"{body}.{_b64(self._sign(body))}", self._ttl_s)

    def verify(self, token: str | None) -> GuardianScope | None:
        session = self._session(token)
        if session is None:
            return None
        try:
            return self._issuer.guardian_scope(GuardianId(session[0]))
        except (ScopeError, ValueError):
            return None  # a guardian this context no longer knows is no guardian

    def sign_out(self, token: str | None) -> None:
        session = self._session(token)
        if session is not None:
            with self._lock:
                self._signed_out.add(session[1])

    # --- the cookie ----------------------------------------------------------------------------------------------------

    def _sign(self, body: str) -> bytes:
        return hmac.new(self._key, body.encode("ascii"), hashlib.sha256).digest()

    def _session(self, token: str | None) -> tuple[str, str] | None:
        """The guardian id and the session id of a cookie that we signed, that has not ended and was not signed out."""
        if not isinstance(token, str) or not token or len(token) > MAX_COOKIE_CHARS or token.count(".") != 1:
            return None
        body, signature = token.split(".")
        try:
            given = _unb64(signature)
            payload = json.loads(_unb64(body))
        except (binascii.Error, ValueError, UnicodeDecodeError):
            return None
        if not hmac.compare_digest(given, self._sign(body)):
            return None
        if not isinstance(payload, dict):
            return None
        guardian_id, session_id, expires = payload.get("g"), payload.get("s"), payload.get("e")
        if not isinstance(guardian_id, str) or not isinstance(session_id, str):
            return None
        if isinstance(expires, bool) or not isinstance(expires, int) or expires <= int(self._clock.now().timestamp()):
            return None
        with self._lock:
            if session_id in self._signed_out:
                return None
        return guardian_id, session_id
