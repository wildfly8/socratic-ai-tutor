"""The fake authenticators: a session that means something to this run only, a scope that is issued afresh, an invitation that works once
for the minor of the guardian who made it, and the evidence of an adult's own consent (specs/004-family FAM-D5, FAM-D35, FAM-D38, FAM-Q3,
FAM-Q9). Synthetic learners only."""

from __future__ import annotations

import base64
import json
import secrets
from pathlib import Path

import pytest

from socratic_ai_tutor.family.adapters.http_portal_auth import (
    INVITATION_ALPHABET,
    INVITATION_LENGTH,
    Authenticators,
    FakeGuardianAuthenticator,
    FakeLearnerAuthenticator,
    FakeSelfConsentVerifier,
    SignInOptions,
)
from socratic_ai_tutor.family.application.ports import NotVerified, SelfConsentRequest, Verified
from socratic_ai_tutor.family.domain.household import Jurisdiction, TimeZone
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.learnerdata import Nickname
from socratic_ai_tutor.shared.scope import LearnerScope
from tests.fixtures.family.world import World
from tests.unit.family.portal_support import SKIP_IN_MUTATION_RUNS

pytestmark = SKIP_IN_MUTATION_RUNS


def setup() -> tuple[World, FakeGuardianAuthenticator, str]:
    world = World()
    scope, _ = world.family(learners=1)
    auth = FakeGuardianAuthenticator(world.household, world.clock, ttl_s=3600)
    auth.register("alpha", scope.guardian_id)
    return world, auth, scope.guardian_id


def session_of(auth: FakeGuardianAuthenticator | FakeLearnerAuthenticator, persona: str = "alpha") -> str:
    grant = auth.sign_in(persona)
    assert grant is not None
    return grant.token


def forged(token: str, **changes: object) -> str:
    """The cookie of `token` with its payload changed and its signature kept: what somebody who cannot sign would make."""
    body, signature = token.split(".")
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    payload.update(changes)
    changed = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()).rstrip(b"=").decode()
    return f"{changed}.{signature}"


MANGLES = [
    lambda token: token[:-2] + ("AA" if not token.endswith("AA") else "BB"),  # a signature that is wrong
    lambda token: token.split(".")[0] + "." + "A" * len(token.split(".")[1]),
    lambda token: token.split(".")[0],  # no signature
    lambda token: token + ".extra",
    lambda token: "." + token.split(".")[1],  # no payload
    lambda token: "",
    lambda token: "x" * 600,
    lambda token: "not-base64!.also-not!",
    lambda token: "éé." + token.split(".")[1],
]


# --- the guardian's -------------------------------------------------------------------------------------------------------------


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
    world.household.add_learner(world.household.guardian_scope(guardian_id), Nickname("kid-new"), Jurisdiction("US"), TimeZone("UTC"))
    after = auth.verify(token)
    assert before is not None and after is not None and len(after.learner_ids) == len(before.learner_ids) + 1


def test_a_persona_that_was_not_registered_does_not_sign_in() -> None:
    _, auth, _ = setup()
    for proof in ("", "unknown", "ALPHA", "alpha ", "alpha\x00"):
        assert auth.sign_in(proof) is None


def test_options_list_the_personas_and_say_that_this_is_development() -> None:
    world, auth, _ = setup()
    other, _ = world.family(learners=0)
    auth.register("beta", other.guardian_id)
    assert auth.options() == SignInOptions("development", ("alpha", "beta"))
    assert auth.development_only is True


def test_a_persona_is_a_short_label_for_a_valid_guardian_id() -> None:
    _, auth, guardian_id = setup()
    for persona, gid in (("", guardian_id), ("  ", guardian_id), ("x" * 41, guardian_id), ("ok", "not a valid id"), ("ok", "")):
        with pytest.raises(ValueError):
            auth.register(persona, gid)


@pytest.mark.parametrize("mangle", MANGLES)
def test_a_cookie_that_was_changed_is_no_guardian(mangle) -> None:
    _, auth, _ = setup()
    assert auth.verify(mangle(session_of(auth))) is None


def test_a_payload_changed_to_another_guardian_keeps_a_signature_that_no_longer_fits() -> None:
    world, auth, _ = setup()
    other, _ = world.family(learners=1)
    assert auth.verify(forged(session_of(auth), g=other.guardian_id)) is None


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
        with pytest.raises(ValueError):
            FakeLearnerAuthenticator(world.household, world.clock, ttl_s=ttl)
    with pytest.raises(ValueError):
        FakeLearnerAuthenticator(world.household, world.clock, invitation_ttl_s=0)


def test_no_key_is_in_the_source() -> None:
    source = Path(FakeGuardianAuthenticator.__init__.__code__.co_filename).read_text(encoding="utf-8")
    assert "token_bytes(32)" in source  # drawn from the operating system when the object is made
    assert not any(len(piece) >= 32 and piece.isalnum() and not piece.isalpha() for piece in source.replace('"', " ").replace("'", " ").split())


# --- the learner's --------------------------------------------------------------------------------------------------------------


def learners() -> tuple[World, FakeLearnerAuthenticator, ManualClock]:
    world = World()
    clock = world.clock
    return world, FakeLearnerAuthenticator(world.household, clock, ttl_s=3600, invitation_ttl_s=600), clock


def test_an_adult_signs_in_with_a_persona_and_the_session_names_the_adults_own_scope() -> None:
    world, auth, _ = learners()
    adult = world.adult()
    auth.register("adult-persona", adult.learner_id)
    grant = auth.sign_in("adult-persona")
    assert grant is not None and grant.max_age_s == 3600
    scope = auth.verify(grant.token)
    assert scope == adult == world.household.learner_scope(adult.learner_id)
    assert auth.options() == SignInOptions("development", ("adult-persona",)) and auth.development_only is True


def test_a_persona_that_is_not_registered_or_names_nobody_does_not_sign_a_learner_in() -> None:
    _, auth, _ = learners()
    auth.register("ghost", "learner-that-never-was")
    for proof in ("", "unknown", "ghost", "GHOST", "ghost\x00"):
        assert auth.sign_in(proof) is None


def test_a_persona_is_a_short_label_for_a_valid_learner_id() -> None:
    world, auth, _ = learners()
    adult = world.adult()
    for persona, lid in (("", adult.learner_id), ("  ", adult.learner_id), ("x" * 41, adult.learner_id), ("ok", "not a valid id"), ("ok", "")):
        with pytest.raises(ValueError):
            auth.register(persona, lid)


@pytest.mark.parametrize("mangle", MANGLES)
def test_a_cookie_that_was_changed_is_no_learner(mangle) -> None:
    world, auth, _ = learners()
    adult = world.adult()
    auth.register("adult-persona", adult.learner_id)
    assert auth.verify(mangle(session_of(auth, "adult-persona"))) is None


def test_a_payload_changed_to_another_learner_keeps_a_signature_that_no_longer_fits() -> None:
    world, auth, _ = learners()
    adult, other = world.adult(), world.adult()
    auth.register("adult-persona", adult.learner_id)
    assert auth.verify(forged(session_of(auth, "adult-persona"), l=other.learner_id)) is None


@pytest.mark.parametrize("token", [None, 5, b"abc", ["a"]])
def test_no_cookie_and_cookies_of_the_wrong_kind_are_no_learner(token) -> None:
    _, auth, _ = learners()
    assert auth.verify(token) is None and auth.session_ref(token) is None
    auth.sign_out(token)


def test_a_learner_session_of_another_run_means_nothing_to_this_one() -> None:
    world, auth, _ = learners()
    adult = world.adult()
    other_run = FakeLearnerAuthenticator(world.household, world.clock)
    auth.register("p", adult.learner_id)
    other_run.register("p", adult.learner_id)
    assert auth.verify(session_of(other_run, "p")) is None and other_run.verify(session_of(other_run, "p")) is not None


def test_a_learners_cookie_is_no_guardians_and_a_guardians_is_no_learners_even_where_the_key_were_the_same(monkeypatch) -> None:
    monkeypatch.setattr(secrets, "token_bytes", lambda n: b"k" * n)  # both fakes draw the same key
    world = World()
    scope, learners = world.family(learners=1)
    adult = world.adult()
    guardians = FakeGuardianAuthenticator(world.household, world.clock)
    learner_side = FakeLearnerAuthenticator(world.household, world.clock)
    guardians.register("g", scope.guardian_id)
    learner_side.register("l", adult.learner_id)
    guardian_cookie, learner_cookie = session_of(guardians, "g"), session_of(learner_side, "l")
    assert guardians.verify(guardian_cookie) is not None and learner_side.verify(learner_cookie) is not None
    assert guardians.verify(learner_cookie) is None and learner_side.verify(guardian_cookie) is None
    # nor does a payload that names the other kind of person, whoever signed it
    assert learner_side.verify(forged(guardian_cookie, l=learners[0])) is None


def test_a_session_ends_when_its_time_does_and_signing_out_ends_that_session_only() -> None:
    world, auth, clock = learners()
    adult = world.adult()
    auth.register("p", adult.learner_id)
    first, second = session_of(auth, "p"), session_of(auth, "p")
    auth.sign_out(first)
    assert auth.verify(first) is None and auth.verify(second) is not None
    clock.advance(3599)
    assert auth.verify(second) is not None
    clock.advance(1)
    assert auth.verify(second) is None


def test_the_scope_is_issued_afresh_and_a_learner_that_no_longer_exists_has_no_scope() -> None:
    world, auth, _ = learners()
    adult = world.adult()
    auth.register("p", adult.learner_id)
    token = session_of(auth, "p")
    assert auth.verify(token) == adult
    with world.db.begin(0, scope=LearnerScope(adult.learner_id)) as tx:  # the learner's deletion
        assert world.households.remove_learner(tx, adult.learner_id)
    assert auth.verify(token) is None and auth.sign_in("p") is None and auth.enrol(adult.learner_id) is None


def test_an_adult_who_has_just_opened_an_account_is_signed_in_and_nobody_else_is() -> None:
    world, auth, _ = learners()
    adult = world.adult()
    grant = auth.enrol(adult.learner_id)
    assert grant is not None and auth.verify(grant.token) == adult
    for learner_id in ("", "not a valid id", "learner-that-never-was", None, 5):
        assert auth.enrol(learner_id) is None  # type: ignore[arg-type]


def test_the_session_reference_names_a_live_session_and_nothing_else() -> None:
    world, auth, clock = learners()
    adult = world.adult()
    first, second = auth.enrol(adult.learner_id), auth.enrol(adult.learner_id)
    assert first is not None and second is not None
    ref = auth.session_ref(first.token)
    assert ref is not None and ref != auth.session_ref(second.token) and auth.live_learner(ref) == adult.learner_id
    auth.sign_out(first.token)
    assert auth.session_ref(first.token) is None and auth.live_learner(ref) is None
    assert auth.live_learner("never-issued") is None
    clock.advance(3600)
    assert auth.session_ref(second.token) is None


# --- the invitation of a minor --------------------------------------------------------------------------------------------------


def test_a_guardian_invites_a_minor_of_their_household_and_the_minor_signs_in_with_the_code_once() -> None:
    world, auth, _ = learners()
    scope, (learner,) = world.family(learners=1)
    invitation = auth.invite(scope, learner)
    assert invitation is not None and invitation.expires_in_s == 600
    assert len(invitation.code) == INVITATION_LENGTH and set(invitation.code) <= set(INVITATION_ALPHABET)
    grant = auth.redeem(invitation.code)
    assert grant is not None and auth.verify(grant.token) == world.household.learner_scope(learner)
    assert auth.redeem(invitation.code) is None  # once


def test_a_code_is_read_as_a_person_types_it() -> None:
    world, auth, _ = learners()
    scope, (learner,) = world.family(learners=1)
    invitation = auth.invite(scope, learner)
    assert invitation is not None
    assert auth.redeem(f"  {invitation.code.lower()} \n") is not None


def test_a_guardian_invites_nobody_outside_their_household_and_no_adult() -> None:
    world, auth, _ = learners()
    mine, (learner,) = world.family(learners=1)
    other, (strangers_learner,) = world.family(learners=1)
    adult = world.adult()
    assert auth.invite(mine, strangers_learner) is None and auth.invite(mine, adult.learner_id) is None
    assert auth.invite(mine, "learner-that-never-was") is None and auth.invite(mine, "") is None
    assert auth.invite(other, learner) is None


def test_a_forged_scope_that_names_a_learner_that_does_not_exist_invites_nobody() -> None:
    world, auth, _ = learners()
    scope, _ = world.family(learners=1)
    forged_scope = type(scope)(scope.guardian_id, scope.learner_ids | {"learner-that-never-was"})
    assert auth.invite(forged_scope, "learner-that-never-was") is None


def test_an_invitation_ends_when_its_time_does() -> None:
    world, auth, clock = learners()
    scope, (learner,) = world.family(learners=1)
    invitation = auth.invite(scope, learner)
    assert invitation is not None
    clock.advance(599)
    again = auth.invite(scope, learner)  # a new one replaces the old
    assert again is not None
    clock.advance(600)
    assert auth.redeem(again.code) is None


def test_the_latest_invitation_for_a_minor_is_the_only_one_that_works() -> None:
    world, auth, _ = learners()
    scope, (learner,) = world.family(learners=1)
    first, second = auth.invite(scope, learner), auth.invite(scope, learner)
    assert first is not None and second is not None and first.code != second.code
    assert auth.redeem(first.code) is None and auth.redeem(second.code) is not None


def test_a_code_that_is_wrong_is_no_session_and_does_not_burn_the_right_one() -> None:
    world, auth, _ = learners()
    scope, (learner,) = world.family(learners=1)
    invitation = auth.invite(scope, learner)
    assert invitation is not None
    for code in ("", "AAAAAAAA", invitation.code[:-1], invitation.code + "A", "x" * 100, None, 5, b"abc"):
        assert auth.redeem(code) is None  # type: ignore[arg-type]
    assert auth.redeem(invitation.code) is not None


def test_a_code_for_a_minor_who_no_longer_exists_signs_nobody_in() -> None:
    world, auth, _ = learners()
    scope, (learner,) = world.family(learners=1)
    invitation = auth.invite(scope, learner)
    assert invitation is not None
    with world.db.begin(0, scope=LearnerScope(learner)) as tx:
        assert world.households.remove_learner(tx, learner)
    assert auth.redeem(invitation.code) is None


# --- the evidence of an adult's own consent -------------------------------------------------------------------------------------


def test_an_adults_live_session_is_the_evidence_of_their_own_consent() -> None:
    world, auth, _ = learners()
    adult = world.adult()
    grant = auth.enrol(adult.learner_id)
    assert grant is not None
    ref = auth.session_ref(grant.token)
    assert ref is not None
    outcome = FakeSelfConsentVerifier(auth).verify(SelfConsentRequest(adult.learner_id, ref, frozenset({"core"})))
    assert outcome == Verified(f"vpc-self-{ref}", "authenticated-session")


def test_the_evidence_is_refused_for_a_session_that_ended_that_is_another_learners_or_that_was_never_issued() -> None:
    world, auth, clock = learners()
    adult, other = world.adult(), world.adult()
    verifier = FakeSelfConsentVerifier(auth)
    mine, theirs = auth.enrol(adult.learner_id), auth.enrol(other.learner_id)
    assert mine is not None and theirs is not None
    mine_ref, theirs_ref = auth.session_ref(mine.token), auth.session_ref(theirs.token)
    assert mine_ref is not None and theirs_ref is not None
    asked = frozenset({"core"})
    assert verifier.verify(SelfConsentRequest(adult.learner_id, theirs_ref, asked)) == NotVerified("session-not-the-learners")
    assert verifier.verify(SelfConsentRequest(adult.learner_id, "never-issued", asked)) == NotVerified("session-not-live")
    auth.sign_out(mine.token)
    assert verifier.verify(SelfConsentRequest(adult.learner_id, mine_ref, asked)) == NotVerified("session-not-live")
    clock.advance(3600)
    assert verifier.verify(SelfConsentRequest(other.learner_id, theirs_ref, asked)) == NotVerified("session-not-live")


# --- the pair -------------------------------------------------------------------------------------------------------------------


class Real:
    development_only = False


def test_the_pair_is_development_only_when_either_of_them_is() -> None:
    world = World()
    fake_g, fake_l = FakeGuardianAuthenticator(world.household, world.clock), FakeLearnerAuthenticator(world.household, world.clock)
    assert Authenticators(fake_g, fake_l).development_only is True
    assert Authenticators(Real(), fake_l).development_only is True  # type: ignore[arg-type]
    assert Authenticators(fake_g, Real()).development_only is True  # type: ignore[arg-type]
    assert Authenticators(Real(), Real()).development_only is False  # type: ignore[arg-type]
