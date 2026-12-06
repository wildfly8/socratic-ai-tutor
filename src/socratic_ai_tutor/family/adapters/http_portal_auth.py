"""Who is signed in: the ports of the portal's authentication, and the fakes that stand in for them (specs/004-family FAM-D20, FAM-D35).

A real identity check, and the sign-in that goes with it, is a vendor and an owner decision (FAM-Q9, FAM-Q3): the portal takes a
`GuardianAuthenticator` and a `LearnerAuthenticator` (bundled as `Authenticators`), which turn the session cookie of a request into the
scope that every service is called under (a `GuardianScope`, a `LearnerScope`), and never reads who the person is from a request's body.
The fakes are the stand-ins for tests and for development: each signs a session with a key drawn from the operating system when the
object is made, so no key is in the repository and a session of one run means nothing to the next, and each signs in a person who names a
development persona that the development server registered. A fake declares itself `development_only`, and a production profile refuses to
start with one (`http_portal.configuration_problems`).

A learner, adult or minor, signs in through the `LearnerAuthenticator`. The scope it issues is made afresh from the account as it is now,
so that a learner who no longer exists is no learner (FR-FAM-12). An adult opens an account and gets a session through `enrol`; a minor
gets theirs through an **invitation** that a guardian of theirs makes (`invite`) and the minor redeems (`redeem`): the link of a minor's
account to its guardian's (the real method is open, FAM-Q9). The authenticated session is also the evidence of an adult's own consent
(FAM-D5): `session_ref` names it and a `SelfConsentVerifier` over the same sessions says whether it is live (`FakeSelfConsentVerifier`).

A session cookie is `payload.signature` (both base64url): the payload names the person, the session and its end of life, the signature is
an HMAC-SHA-256 over the payload. A tampered cookie, one signed by another key, an expired one and one that was signed out are all the
same answer: nobody.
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

from socratic_ai_tutor.family.application.ports import NotVerified, SelfConsentRequest, Verified
from socratic_ai_tutor.family.contracts import ScopeIssuer
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import GuardianId, LearnerId, is_valid_id
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError

SESSION_TTL_S = 8 * 3600
INVITATION_TTL_S = 15 * 60  # how long a guardian's invitation for a minor's own sign-in lasts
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

    def enrol(self, guardian_id: str) -> SessionGrant | None:
        """The session of a guardian who has just signed up (a real method takes the proof of the person who signed up, FAM-Q9)."""

    def verify(self, token: str | None) -> GuardianScope | None:
        """The guardian's scope for a session cookie, issued afresh from the household as it is now; None for no guardian."""

    def sign_out(self, token: str | None) -> None: ...


@dataclass(frozen=True)
class Invitation:
    """What a guardian hands to a minor so that the minor can sign in on their own screen (FAM-D38): a code that works once, for a
    short time, for that learner only."""

    code: str
    expires_in_s: int


class LearnerAuthenticator(Protocol):
    """Authentication of a learner, an adult or a minor: a port, so that the method is the owner's decision (FAM-Q9). The scope it
    issues is the learner's own and is made afresh from the account as it is now (FR-FAM-12)."""

    development_only: bool

    def options(self) -> SignInOptions: ...

    def sign_in(self, proof: str) -> SessionGrant | None:
        """A learner who has an account signs in; None when the proof is not recognised (no word about why)."""

    def enrol(self, learner_id: str) -> SessionGrant | None:
        """The session of an adult who has just opened an account (a real method takes the proof of the person who opened it, FAM-Q9)."""

    def invite(self, scope: GuardianScope, learner_id: str) -> Invitation | None:
        """An invitation for a minor that the guardian covers; None for a learner the guardian does not cover or that does not exist."""

    def redeem(self, code: str) -> SessionGrant | None:
        """A minor's first session, with a code that a guardian of theirs made: once, before it expires; None otherwise."""

    def verify(self, token: str | None) -> LearnerScope | None:
        """The learner's scope for a session cookie; None for no learner, and for a learner this context no longer knows."""

    def session_ref(self, token: str | None) -> str | None:
        """The reference of a live session: what an adult's own consent is recorded against (FAM-D5)."""

    def sign_out(self, token: str | None) -> None: ...


@dataclass(frozen=True)
class Authenticators:
    """The two that the portal is given: a guardian's and a learner's."""

    guardians: GuardianAuthenticator
    learners: LearnerAuthenticator

    @property
    def development_only(self) -> bool:
        return bool(self.guardians.development_only or self.learners.development_only)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class _Sessions:
    """The cookies of a fake: signed with a key of its own that is drawn when the object is made, ended by their time or by a sign-out.
    `kind` is part of what is signed, so that a cookie of one kind of person is nothing to the other."""

    def __init__(self, kind: str, subject_key: str, clock: Clock, ttl_s: int) -> None:
        if ttl_s <= 0:
            raise ValueError("a session lives for a positive time")
        self._kind, self._subject_key, self._clock, self._ttl_s = kind, subject_key, clock, ttl_s
        self._key = secrets.token_bytes(32)  # thrown away with the object: nothing to commit, nothing to leak
        self._issued: dict[str, tuple[str, int]] = {}  # session id -> (subject, end of life)
        self._signed_out: set[str] = set()
        self._lock = threading.Lock()

    def now(self) -> int:
        return int(self._clock.now().timestamp())

    def issue(self, subject: str) -> SessionGrant:
        session_id, expires = secrets.token_hex(8), self.now() + self._ttl_s
        payload = {self._subject_key: subject, "s": session_id, "e": expires}
        body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        with self._lock:
            self._issued[session_id] = (subject, expires)
        return SessionGrant(f"{body}.{_b64(self._sign(body))}", self._ttl_s)

    def read(self, token: object) -> tuple[str, str] | None:
        """The subject and the session id of a cookie that we signed, that has not ended and was not signed out."""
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
        subject, session_id, expires = payload.get(self._subject_key), payload.get("s"), payload.get("e")
        if not isinstance(subject, str) or not isinstance(session_id, str):
            return None
        if isinstance(expires, bool) or not isinstance(expires, int) or expires <= self.now():
            return None
        with self._lock:
            if session_id in self._signed_out:
                return None
        return subject, session_id

    def end(self, token: object) -> None:
        session = self.read(token)
        if session is not None:
            with self._lock:
                self._signed_out.add(session[1])

    def subject_of(self, session_id: str) -> str | None:
        """Whose session this reference names, when it was issued here, has not ended and was not signed out."""
        with self._lock:
            issued = self._issued.get(session_id)
            ended = session_id in self._signed_out
        if issued is None or ended or issued[1] <= self.now():
            return None
        return issued[0]

    def _sign(self, body: str) -> bytes:
        return hmac.new(self._key, f"{self._kind}|{body}".encode("ascii"), hashlib.sha256).digest()


def _persona_ok(persona: str, subject_id: str) -> bool:
    return bool(persona.strip()) and len(persona) <= 40 and is_valid_id(subject_id)


class FakeGuardianAuthenticator:
    """Development and tests: a persona (a label the development server registered for a synthetic guardian) is the proof."""

    development_only: ClassVar[bool] = True

    def __init__(self, issuer: ScopeIssuer, clock: Clock, *, ttl_s: int = SESSION_TTL_S) -> None:
        self._issuer = issuer
        self._sessions = _Sessions("guardian", "g", clock, ttl_s)
        self._personas: dict[str, str] = {}
        self._lock = threading.Lock()

    def register(self, persona: str, guardian_id: str) -> None:
        """Names a synthetic guardian that a development sign-in may use."""
        if not _persona_ok(persona, guardian_id):
            raise ValueError("a persona is a short label for a guardian id")
        with self._lock:
            self._personas[persona] = guardian_id

    def options(self) -> SignInOptions:
        with self._lock:
            return SignInOptions("development", tuple(sorted(self._personas)))

    def sign_in(self, proof: str) -> SessionGrant | None:
        with self._lock:
            guardian_id = self._personas.get(proof)
        return None if guardian_id is None else self._sessions.issue(guardian_id)

    def enrol(self, guardian_id: str) -> SessionGrant | None:
        return self._sessions.issue(guardian_id) if is_valid_id(guardian_id) and self._scope_of(guardian_id) is not None else None

    def verify(self, token: str | None) -> GuardianScope | None:
        session = self._sessions.read(token)
        return None if session is None else self._scope_of(session[0])

    def _scope_of(self, guardian_id: str) -> GuardianScope | None:
        try:
            return self._issuer.guardian_scope(GuardianId(guardian_id))
        except (ScopeError, ValueError):
            return None  # a guardian this context no longer knows is no guardian

    def sign_out(self, token: str | None) -> None:
        self._sessions.end(token)


INVITATION_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0, O, 1, I or L: a code is read aloud and typed on another screen
INVITATION_LENGTH = 8


class FakeLearnerAuthenticator:
    """Development and tests: a persona (a label the development server registered for a synthetic learner) is the proof of a learner
    who has an account; an adult who has just opened one is signed in by `enrol`; a minor is signed in with the invitation of a guardian
    of theirs. Invitations are kept in memory and are gone with the object."""

    development_only: ClassVar[bool] = True

    def __init__(self, issuer: ScopeIssuer, clock: Clock, *, ttl_s: int = SESSION_TTL_S, invitation_ttl_s: int = INVITATION_TTL_S) -> None:
        if invitation_ttl_s <= 0:
            raise ValueError("an invitation lives for a positive time")
        self._issuer = issuer
        self._clock = clock
        self._sessions = _Sessions("learner", "l", clock, ttl_s)
        self._invitation_ttl_s = invitation_ttl_s
        self._personas: dict[str, str] = {}
        self._invitations: dict[str, tuple[str, int]] = {}  # code -> (learner id, end of life)
        self._lock = threading.Lock()

    def register(self, persona: str, learner_id: str) -> None:
        """Names a synthetic learner that a development sign-in may use."""
        if not _persona_ok(persona, learner_id):
            raise ValueError("a persona is a short label for a learner id")
        with self._lock:
            self._personas[persona] = learner_id

    def options(self) -> SignInOptions:
        with self._lock:
            return SignInOptions("development", tuple(sorted(self._personas)))

    def sign_in(self, proof: str) -> SessionGrant | None:
        with self._lock:
            learner_id = self._personas.get(proof)
        return None if learner_id is None or not self._known(learner_id) else self._sessions.issue(learner_id)

    def enrol(self, learner_id: str) -> SessionGrant | None:
        return self._sessions.issue(learner_id) if is_valid_id(learner_id) and self._known(learner_id) else None

    def invite(self, scope: GuardianScope, learner_id: str) -> Invitation | None:
        if learner_id not in scope.learner_ids or not self._known(learner_id):
            return None  # a guardian invites the learners of their own household and no one else
        code = "".join(secrets.choice(INVITATION_ALPHABET) for _ in range(INVITATION_LENGTH))
        with self._lock:
            self._invitations = {c: v for c, v in self._invitations.items() if v[0] != learner_id}  # the latest invitation is the only one
            self._invitations[code] = (learner_id, int(self._clock.now().timestamp()) + self._invitation_ttl_s)
        return Invitation(code, self._invitation_ttl_s)

    def redeem(self, code: str) -> SessionGrant | None:
        if not isinstance(code, str) or len(code) > 2 * INVITATION_LENGTH:
            return None
        with self._lock:
            found = self._invitations.pop(code.strip().upper(), None)  # once: a code that was tried is gone, right or not
        if found is None or found[1] <= int(self._clock.now().timestamp()) or not self._known(found[0]):
            return None
        return self._sessions.issue(found[0])

    def verify(self, token: str | None) -> LearnerScope | None:
        session = self._sessions.read(token)
        if session is None:
            return None
        try:
            return self._issuer.learner_scope(LearnerId(session[0]))
        except (ScopeError, ValueError):
            return None  # a learner this context no longer knows is no learner

    def session_ref(self, token: str | None) -> str | None:
        session = self._sessions.read(token)
        return None if session is None else session[1]

    def sign_out(self, token: str | None) -> None:
        self._sessions.end(token)

    def live_learner(self, session_ref: str) -> str | None:
        """Whose session `session_ref` names, while it is live (what `FakeSelfConsentVerifier` asks)."""
        return self._sessions.subject_of(session_ref)

    def _known(self, learner_id: str) -> bool:
        try:
            self._issuer.learner_scope(LearnerId(learner_id))
        except (ScopeError, ValueError):
            return False
        return True


class FakeSelfConsentVerifier:
    """The evidence of an adult's own consent in development and tests (FAM-D5): the live, authenticated session of that learner. It
    asks the fake authenticator that issued the session and is no evidence of anything else."""

    def __init__(self, learners: FakeLearnerAuthenticator) -> None:
        self._learners = learners

    def verify(self, request: SelfConsentRequest) -> Verified | NotVerified:
        who = self._learners.live_learner(request.session_ref)
        if who is None:
            return NotVerified("session-not-live")
        if who != request.learner_id:
            return NotVerified("session-not-the-learners")
        return Verified(f"vpc-self-{request.session_ref}", "authenticated-session")
