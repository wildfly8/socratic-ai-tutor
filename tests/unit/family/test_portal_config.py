"""The portal's configuration check: a production profile is refused while a text is a draft, while the authenticator is the development
fake, and while the allowed origins are not named and secure; a profile that is not named is production (specs/004-family FAM-D22, FAM-Q3,
FAM-Q6, FAM-Q9). Wiring that is wrong is refused in every profile."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import ClassVar

import pytest

from socratic_ai_tutor.family.adapters.http_portal import (
    ENV_VAR,
    PROFILES,
    PortalConfig,
    PortalConfigurationError,
    configuration_problems,
    create_portal_app,
    profile_of,
)
from socratic_ai_tutor.family.adapters.http_portal_auth import Authenticators, FakeGuardianAuthenticator, FakeLearnerAuthenticator
from socratic_ai_tutor.family.adapters.http_portal_texts import TEXT_CATALOG, PortalTextCatalog
from socratic_ai_tutor.family.application.enrolment import Admission, EnrolmentPolicy
from tests.unit.family.portal_support import BOTH, OPEN, ORIGIN, SKIP_IN_MUTATION_RUNS, Guardian, make_rig

pytestmark = SKIP_IN_MUTATION_RUNS

HTTPS = frozenset({ORIGIN})


class VendorGuardians(FakeGuardianAuthenticator):
    """What a real authenticator declares about itself: it is not for development only. (Its checks are the fake's: this is a test
    of the configuration, not of a vendor.)"""

    development_only: ClassVar[bool] = False


class VendorLearners(FakeLearnerAuthenticator):
    development_only: ClassVar[bool] = False


REAL = (VendorGuardians, VendorLearners)


def approved(catalog: dict | None = None, *, except_for: tuple[str, ...] = ()) -> PortalTextCatalog:
    return PortalTextCatalog({key: text if key in except_for else replace(text, draft=False) for key, text in (catalog or TEXT_CATALOG).items()})


def production(**overrides: object) -> dict:
    """A production setup in which nothing is wrong, and what to change in it."""
    setup = {"texts": approved(), "config": PortalConfig(profile="production", allowed_origins=HTTPS), "auth_classes": REAL}
    setup.update(overrides)
    return setup


# --- the profile ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("value", "profile"), [
    ("development", "development"), ("test", "test"), (" Development ", "development"), ("TEST", "test"),
    ("production", "production"), ("prod", "production"), ("staging", "production"), ("", "production"), ("dev", "production"),
    ("development\x00", "production"), ("test,production", "production"), ("0", "production"), ("false", "production"),
])
def test_a_profile_is_development_or_test_when_it_says_so_and_production_whatever_else_it_says(value: str, profile: str) -> None:
    assert profile_of({ENV_VAR: value}) == profile


def test_no_profile_at_all_is_production() -> None:
    assert profile_of({}) == "production" and profile_of({"OTHER": "development"}) == "production"
    assert ENV_VAR == "SOCRATIC_AI_TUTOR_ENV" and {"development", "test", "production"} == PROFILES


def test_a_config_that_is_given_no_profile_is_production_and_names_no_origin() -> None:
    config = PortalConfig()
    assert config.profile == "production" and config.is_production and config.allowed_origins == frozenset()
    for name in ("production", "staging", "", "prod", "anything"):
        assert PortalConfig(profile=name).is_production
    for name in ("development", "test"):
        assert not PortalConfig(profile=name).is_production


# --- what a production profile is refused for -----------------------------------------------------------------------------------------


def test_the_problems_name_the_settings_and_the_texts_and_never_a_word_of_them() -> None:
    problems = configuration_problems(PortalConfig(profile="production"), FakeGuardianAuthenticator.__new__(FakeGuardianAuthenticator),
                                      PortalTextCatalog())
    assert problems == (*[f"draft-text:{key}" for key in sorted(TEXT_CATALOG)], "development-authenticator", "no-allowed-origins")
    assert all(problem.isascii() for problem in problems)


def test_nothing_is_wrong_with_a_setup_that_has_approved_texts_a_real_authenticator_and_named_secure_origins() -> None:
    rig = make_rig(**production())
    assert configuration_problems(rig.config, rig.authenticators, rig.texts) == ()


def test_a_production_profile_is_refused_while_the_texts_are_drafts_and_the_refusal_names_them() -> None:
    with pytest.raises(PortalConfigurationError) as refused:
        make_rig(**production(texts=PortalTextCatalog()))
    assert refused.value.codes == tuple(f"draft-text:{key}" for key in sorted(TEXT_CATALOG))
    assert str(refused.value) == "the portal's configuration is refused: " + ", ".join(refused.value.codes)


@pytest.mark.parametrize("text_id", sorted(TEXT_CATALOG))
def test_one_draft_among_approved_texts_is_enough_to_refuse_a_production_profile(text_id: str) -> None:
    with pytest.raises(PortalConfigurationError) as refused:
        make_rig(**production(texts=approved(except_for=(text_id,))))
    assert refused.value.codes == (f"draft-text:{text_id}",)


@pytest.mark.parametrize("classes", [(FakeGuardianAuthenticator, VendorLearners), (VendorGuardians, FakeLearnerAuthenticator),
                                     (FakeGuardianAuthenticator, FakeLearnerAuthenticator)])
def test_a_production_profile_is_refused_with_a_development_authenticator_of_either_kind(classes: tuple[type, type]) -> None:
    with pytest.raises(PortalConfigurationError) as refused:
        make_rig(**production(auth_classes=classes))
    assert refused.value.codes == ("development-authenticator",)


def test_a_bundle_is_development_only_when_either_of_its_two_is_and_a_lone_authenticator_says_for_itself() -> None:
    world = make_rig().world
    fake_g, fake_l = FakeGuardianAuthenticator(world.household, world.clock), FakeLearnerAuthenticator(world.household, world.clock)
    real_g, real_l = VendorGuardians(world.household, world.clock), VendorLearners(world.household, world.clock)
    config, texts = PortalConfig(profile="production", allowed_origins=HTTPS), approved()
    assert configuration_problems(config, Authenticators(real_g, real_l), texts) == ()
    assert configuration_problems(config, Authenticators(real_g, fake_l), texts) == ("development-authenticator",)
    assert configuration_problems(config, real_g, texts) == () and configuration_problems(config, fake_g, texts) == ("development-authenticator",)


# --- the enrolment policy: closed by default, and a review for every admitted jurisdiction ---------------------------------------------


def test_a_deployment_that_admits_nothing_is_not_refused_for_it_and_enrols_nobody() -> None:
    assert PortalConfig().enrolment.is_closed
    rig = make_rig(**production())
    assert configuration_problems(rig.config, rig.authenticators, rig.texts) == ()  # closed is the safe default, not a defect


def test_a_production_profile_is_refused_an_admitted_jurisdiction_that_names_no_legal_review() -> None:
    policy = EnrolmentPolicy(BOTH, (Admission("US", "review-synthetic-1"), Admission("GB"), Admission("DE", " ")))
    config = PortalConfig(profile="production", allowed_origins=HTTPS, enrolment=policy)
    with pytest.raises(PortalConfigurationError) as refused:
        make_rig(**production(config=config))
    assert refused.value.codes == ("enrolment:jurisdiction-without-review:GB", "enrolment:jurisdiction-without-review:DE")
    reviewed = EnrolmentPolicy(BOTH, (Admission("US", "review-synthetic-1"), Admission("GB", "review-synthetic-2")))
    assert make_rig(**production(config=PortalConfig(profile="production", allowed_origins=HTTPS, enrolment=reviewed))).config.enrolment is reviewed


def test_a_production_profile_is_refused_without_named_origins() -> None:
    with pytest.raises(PortalConfigurationError) as refused:
        make_rig(**production(config=PortalConfig(profile="production")))
    assert refused.value.codes == ("no-allowed-origins",)


@pytest.mark.parametrize("origin", ["http://portal.example.test", "*", "portal.example.test", "ftp://x.test", "http://localhost:8000"])
def test_a_production_profile_is_refused_an_origin_that_is_not_https(origin: str) -> None:
    config = PortalConfig(profile="production", allowed_origins=frozenset({ORIGIN, origin}))
    with pytest.raises(PortalConfigurationError) as refused:
        make_rig(**production(config=config))
    assert refused.value.codes == (f"insecure-origin:{origin}",)


@pytest.mark.parametrize("profile", ["production", "staging", "", "Production", "prod", "unknown"])
def test_a_profile_that_is_not_development_or_test_is_held_to_the_production_checks(profile: str) -> None:
    with pytest.raises(PortalConfigurationError):
        make_rig(config=PortalConfig(profile=profile, allowed_origins=HTTPS))  # the fake and the drafts: both refused


def test_a_production_setup_with_nothing_wrong_starts_and_serves() -> None:
    rig = make_rig(**production())
    g = Guardian(rig.app, "alpha", rig.world.family()[0])
    rig.guardian_auth.register("alpha", g.scope.guardian_id)
    assert g.sign_in().get("/api/me").status_code == 200
    assert g.get("/api/texts").json()["draft"] is False and g.get("/api/me").json()["options"]["ai_notice_version"].startswith("ai-notice-") \
        and "draft" not in g.get("/api/me").json()["options"]["ai_notice_version"]


@pytest.mark.parametrize("profile", ["development", "test"])
def test_a_development_or_test_profile_starts_with_drafts_the_fake_and_no_origins_and_says_how_many_things_it_would_be_refused_for(profile: str) -> None:
    rig = make_rig(config=PortalConfig(profile=profile))
    warnings = [r for r in rig.records if r.levelno == logging.WARNING]
    assert [w.getMessage() for w in warnings] == [f"portal.profile profile={profile} would_be_refused_in_production={len(TEXT_CATALOG) + 2}"]
    assert not any("ai_notice" in w.getMessage() or "draft-text" in w.getMessage() for w in warnings)  # a count, not the list


def test_a_development_profile_with_nothing_to_be_refused_for_says_nothing() -> None:
    rig = make_rig(**production(config=PortalConfig(profile="development", allowed_origins=HTTPS)))
    assert [r for r in rig.records if r.levelno >= logging.WARNING] == []


# --- wiring that is wrong in every profile -----------------------------------------------------------------------------------------------


def test_the_consent_flow_must_use_the_catalog_that_the_portal_shows() -> None:
    from socratic_ai_tutor.family.adapters.http_portal_services import GateAccess, PortalServices
    from socratic_ai_tutor.family.application.consent import ConsentPolicy, ConsentService
    from tests.fixtures.family.world import World

    world = World()
    other = ConsentService(world.db, world.gates, world.consents, world.reconsent_rows, world.verifier, world.registry, world.notices,
                           world.clock, ConsentPolicy())  # an AI notice of another version than the catalog's
    gates = GateAccess(world.db, world.gate_rows, world.gates, world.registry, world.clock)
    services = PortalServices(world.household, other, world.safety_ack, gates, gates, None, None, None)  # type: ignore[arg-type]
    authenticators = Authenticators(FakeGuardianAuthenticator(world.household, world.clock), FakeLearnerAuthenticator(world.household, world.clock))
    for profile in ("test", "production"):
        with pytest.raises(PortalConfigurationError) as refused:
            create_portal_app(services, authenticators, PortalTextCatalog(), PortalConfig(profile=profile, allowed_origins=HTTPS),
                              clock=world.clock)
        assert refused.value.codes == ("notice-version-mismatch",)


@pytest.mark.parametrize(("scopes", "code"), [
    (frozenset({"core", "audio", "research", "vision"}), "scope-not-supported:vision"),  # the portal has no words for the camera: its gate is the owner's
    (frozenset({"core", "everything"}), "scope-not-supported:everything"),
    (frozenset({"audio", "research"}), "core-scope-not-offered"),
    (frozenset(), "core-scope-not-offered"),
])
def test_a_consent_screen_offers_core_and_only_the_scopes_it_can_word(scopes: frozenset[str], code: str) -> None:
    for profile in ("test", "development"):
        with pytest.raises(PortalConfigurationError) as refused:
            make_rig(config=PortalConfig(profile=profile, allowed_origins=HTTPS, offered_scopes=scopes))
        assert code in refused.value.codes


def test_the_built_site_must_be_there_to_be_served(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="^static_dir does not hold the built portal \\(portal.html\\)$"):
        make_rig(static_dir=tmp_path)
    (tmp_path / "index.html").write_text("the talk screen", encoding="utf-8")  # the other page is not this site
    with pytest.raises(ValueError):
        make_rig(static_dir=tmp_path)
    (tmp_path / "portal.html").write_text("<!doctype html>", encoding="utf-8")
    assert make_rig(static_dir=tmp_path).guardian("alpha", sign_in=False).get("/").status_code == 200


def test_the_configured_numbers_are_the_numbers_used() -> None:
    config = PortalConfig(profile="test", allowed_origins=HTTPS, enrolment=OPEN, deletion_ttl_s=60, max_body_bytes=200)
    rig = make_rig(config=config)
    g = rig.guardian("alpha", learners=1)
    cid = g.learner_ids[0]
    deletion = g.post(f"/api/learners/{cid}/deletion").json()["deletion"]
    assert deletion["expires_in_s"] == 60
    big = g.post("/api/learners", json={"nickname": "a" * 300, "age_band": "minor", "jurisdiction": "US"})
    assert big.status_code == 413
    rig.world.clock.advance(61)
    g.sign_in()
    assert g.post(f"/api/learners/{cid}/deletion/confirm", json={"challenge": deletion["challenge"], "typed": "learner0"}).json()["detail"] == (
        "confirmation_expired")


def test_the_offered_scopes_are_the_ones_the_consent_screen_shows() -> None:
    rig = make_rig(config=PortalConfig(profile="test", allowed_origins=HTTPS, offered_scopes=frozenset({"core", "audio"})))
    g = rig.guardian("alpha", learners=1)
    assert g.get("/api/me").json()["options"]["scopes"] == ["audio", "core"]
    assert {s for p in g.get(f"/api/learners/{g.learner_ids[0]}/consent").json()["offer"]["processors"] for s in p["scopes"]} <= {"core", "audio"}
