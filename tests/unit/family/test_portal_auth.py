"""The fake guardian authenticator: a session that means something to this run only, and a scope that is issued afresh (specs/004-family FAM-Q3)."""

from __future__ import annotations

import base64
import json

import pytest

from socratic_ai_tutor.family.adapters.http_portal_auth import FakeGuardianAuthenticator, SignInOptions
from socratic_ai_tutor.shared.childdata import Interests, Nickname
from socratic_ai_tutor.shared.clock import ManualClock
from tests.fixtures.family.world import World
from tests.unit.family.portal_support import SKIP_IN_MUTATION_RUNS

pytestmark = SKIP_IN_MUTATION_RUNS


def setup() -> tuple[World, FakeGuardianAuthenticator, str]:
    world = World()
    scope, _ = world.family(children=1)
    auth = FakeGuardianAuthenticator(world.household, world.clock, ttl_s=3600)
    auth.register("alpha", scope.guardian_id)
    return world, auth, scope.guardian_id


def session_of(auth: FakeGuardianAuthenticator, persona: str = "alpha") -> str:
    grant = auth.sign_in(persona)
    assert grant is not None
    return grant.token


def test_a_registered_persona_signs_in_and_the_session_names_that_guardians_scope() -> None:
    world, auth, guardian_id = setup()
    grant = auth.sign_in("alpha")
    assert grant is not None and grant.max_age_s == 3600
    scope = auth.verify(grant.token)
    assert scope is not None and scope.guardian_id == guardian_id and scope == world.household.guardian_scope(guardian_id)


def test_the_scope_is_issued_afresh_from_the_household_at_every_verification() -> None:
    world, auth, guardian_id = setup()
    token = session_of(auth)
    before = auth.verify(token)
    world.household.add_child(world.household.guardian_scope(guardian_id), Nickname("kid-new"), 4, Interests(()))
    after = auth.verify(token)
    assert before is not None and after is not None and len(after.child_ids) == len(before.child_ids) + 1


def test_a_persona_that_was_not_registered_does_not_sign_in() -> None:
    _, auth, _ = setup()
    for proof in ("", "unknown", "ALPHA", "alpha ", "alpha\x00"):
        assert auth.sign_in(proof) is None


def test_options_list_the_personas_and_say_that_this_is_development() -> None:
    world, auth, _ = setup()
    other, _ = world.family(children=0)
    auth.register("beta", other.guardian_id)
    assert auth.options() == SignInOptions("development", ("alpha", "beta"))
    assert auth.development_only is True


def test_a_persona_is_a_short_label_for_a_valid_guardian_id() -> None:
    _, auth, guardian_id = setup()
    for persona, gid in (("", guardian_id), ("  ", guardian_id), ("x" * 41, guardian_id), ("ok", "not a valid id"), ("ok", "")):
        with pytest.raises(ValueError):
            auth.register(persona, gid)


@pytest.mark.parametrize("mangle", [
    lambda token: token[:-2] + ("AA" if not token.endswith("AA") else "BB"),  # a signature that is wrong
    lambda token: token.split(".")[0] + "." + "A" * len(token.split(".")[1]),
    lambda token: token.split(".")[0],  # no signature
    lambda token: token + ".extra",
    lambda token: "." + token.split(".")[1],  # no payload
    lambda token: "",
    lambda token: "x" * 600,
    lambda token: "not-base64!.also-not!",
    lambda token: "éé." + token.split(".")[1],
])
def test_a_cookie_that_was_changed_is_no_guardian(mangle) -> None:
    _, auth, _ = setup()
    assert auth.verify(mangle(session_of(auth))) is None


def test_a_payload_changed_to_another_guardian_keeps_a_signature_that_no_longer_fits() -> None:
    world, auth, _ = setup()
    other, _ = world.family(children=1)
    token = session_of(auth)
    body, signature = token.split(".")
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    payload["g"] = other.guardian_id
    forged = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()).rstrip(b"=").decode()
    assert auth.verify(f"{forged}.{signature}") is None


def test_a_session_of_another_run_means_nothing_to_this_one() -> None:
    world, auth, guardian_id = setup()
    other_run = FakeGuardianAuthenticator(world.household, world.clock, ttl_s=3600)  # a new key, as a new process would draw
    other_run.register("alpha", guardian_id)
    assert auth.verify(session_of(other_run)) is None and other_run.verify(session_of(other_run)) is not None


@pytest.mark.parametrize("token", [None, 5, b"abc", ["a"]])
def test_no_cookie_and_cookies_of_the_wrong_kind_are_no_guardian(token) -> None:
    _, auth, _ = setup()
    assert auth.verify(token) is None
    auth.sign_out(token)  # and signing out of them is a no-op, not an error


def test_a_session_ends_when_its_time_does() -> None:
    world = World()
    scope, _ = world.family()
    clock = ManualClock()
    auth = FakeGuardianAuthenticator(world.household, clock, ttl_s=100)
    auth.register("alpha", scope.guardian_id)
    token = session_of(auth)
    clock.advance(99)
    assert auth.verify(token) is not None
    clock.advance(1)
    assert auth.verify(token) is None


def test_signing_out_ends_that_session_and_only_that_one() -> None:
    _, auth, _ = setup()
    first, second = session_of(auth), session_of(auth)
    assert first != second
    auth.sign_out(first)
    assert auth.verify(first) is None and auth.verify(second) is not None


def test_a_guardian_the_context_no_longer_knows_is_no_guardian() -> None:
    _, auth, _ = setup()
    auth.register("ghost", "guardian-that-never-was")
    assert auth.verify(session_of(auth, "ghost")) is None


def test_a_session_lives_for_a_positive_time_only() -> None:
    world = World()
    for ttl in (0, -1):
        with pytest.raises(ValueError):
            FakeGuardianAuthenticator(world.household, world.clock, ttl_s=ttl)


def test_no_key_is_in_the_source() -> None:
    from pathlib import Path

    source = Path(FakeGuardianAuthenticator.__init__.__code__.co_filename).read_text(encoding="utf-8")
    assert "token_bytes(32)" in source  # drawn from the operating system when the object is made
    assert not any(len(piece) >= 32 and piece.isalnum() and not piece.isalpha() for piece in source.replace('"', " ").replace("'", " ").split())
