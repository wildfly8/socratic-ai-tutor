"""What `family.contracts` publishes for the redefinition of 2026-12-03 (specs/004-family T127, FAM-D9, FAM-D15, FAM-D34 to FAM-D37;
contracts/gate-port.md): the learner's band on the grant and the token, `party-not-allowed`, the learner's profile, the notice
contacts, the acknowledgement's party and the purpose `safety-notice`. The neighbours (`001`, `002`, `005`) code against these names."""

from __future__ import annotations

import dataclasses
import typing
from datetime import date

import pytest

from socratic_ai_tutor.family import contracts
from socratic_ai_tutor.family.contracts import (
    BAND_ADULT,
    BAND_MINOR,
    BANDS,
    PARTY_GUARDIAN,
    PARTY_KINDS,
    PARTY_SELF,
    PURPOSE_SCOPES,
    REFUSAL_CODES,
    SAFETY_NOTICE,
    GateGrant,
    GateRefusal,
    GateToken,
    GuardianContactRecord,
    GuardianContacts,
    LearnerProfile,
    LearnerProfiles,
    NoticeContacts,
    NoticeRecipient,
    SafetyAcknowledgement,
    scope_for,
)
from socratic_ai_tutor.shared.learnerdata import GuardianContact, LearnerDataError, Nickname


def token(**changes) -> GateToken:
    return GateToken(**{**dict(consent_granted=True, scopes=frozenset({"core"}), consent_epoch=1), **changes})


# --- the band ---------------------------------------------------------------------------------------------------------------


def test_the_two_bands_are_strings_that_neighbours_can_record() -> None:
    assert (BAND_MINOR, BAND_ADULT) == ("minor", "adult")
    assert frozenset({"minor", "adult"}) == BANDS


def test_a_token_and_a_grant_carry_the_learners_band_and_none_when_it_is_not_known() -> None:
    assert token().band == "" and token(band=BAND_ADULT).band == "adult" and token(band=BAND_MINOR).band == "minor"
    grant = GateGrant("session-1", date(2027, 1, 18), 600, 1, token(band=BAND_MINOR), BAND_MINOR)
    assert grant.band == "minor"
    assert GateGrant("session-1", date(2027, 1, 18), 600, 1, token()).band == ""  # a neighbour's fake that builds the five fields still works


@pytest.mark.parametrize("band", ["Adult", "learner", "13", " minor", "minor ", "none"])
def test_a_band_that_is_neither_minor_nor_adult_nor_unknown_is_refused(band: str) -> None:
    with pytest.raises(ValueError, match="^a band is minor, adult or not known$"):
        token(band=band)
    with pytest.raises(ValueError, match="^a band is minor, adult or not known$"):
        GateGrant("session-1", date(2027, 1, 18), 600, 1, token(), band)


class OpenTx:
    """A transaction that has not ended: all a token needs of the one that read it."""

    tx_id = "tx-synthetic-1"
    is_open = True


def test_the_band_does_not_change_what_a_token_permits_or_refuses() -> None:
    tx = OpenTx()
    assert token(band=BAND_ADULT, tx=tx).refusal(tx=tx) is None and token(band=BAND_MINOR, tx=tx).refusal(tx=tx) is None
    assert token(band=BAND_ADULT) != token(band=BAND_MINOR)


def test_the_gate_refuses_a_party_that_is_not_the_account_holder_with_its_own_code() -> None:
    assert "party-not-allowed" in REFUSAL_CODES
    assert GateRefusal("party-not-allowed").code == "party-not-allowed"


# --- the purpose safety-notice (FAM-D15) --------------------------------------------------------------------------------------


def test_the_purpose_safety_notice_replaces_guardian_notice_and_needs_core() -> None:
    assert SAFETY_NOTICE == "safety-notice" and PURPOSE_SCOPES[SAFETY_NOTICE] == "core"
    assert scope_for("safety-notice") == "core" and scope_for("guardian-notice") is None  # the old purpose is refused: fail closed
    assert not hasattr(contracts, "GUARDIAN_NOTICE")


# --- the learner's profile (FAM-D1, FAM-D37) ----------------------------------------------------------------------------------


def test_a_learner_profile_holds_a_nickname_a_band_a_jurisdiction_and_a_zone_and_nothing_else() -> None:
    profile = LearnerProfile("learner-synthetic-1", Nickname("wren"), BAND_ADULT, "XA", "Europe/Berlin")
    assert [f.name for f in dataclasses.fields(LearnerProfile)] == ["learner_id", "nickname", "band", "jurisdiction", "time_zone"]
    assert profile.time_zone == "Europe/Berlin" and profile.jurisdiction == "XA"
    with pytest.raises(LearnerDataError):
        str(profile.nickname)
    assert "wren" not in repr(profile)
    with pytest.raises(dataclasses.FrozenInstanceError):
        profile.band = BAND_MINOR  # type: ignore[misc]


@pytest.mark.parametrize("band", ["", "Adult", "learner", "unknown"])
def test_a_learner_profile_has_one_of_the_two_bands(band: str) -> None:
    with pytest.raises(ValueError, match="^a band is minor or adult$"):
        LearnerProfile("learner-synthetic-1", Nickname("wren"), band, "XA", "UTC")


def test_learner_profiles_reads_a_profile_in_the_callers_transaction() -> None:
    assert typing.get_protocol_members(LearnerProfiles) == {"profile_of"}
    assert list(typing.get_type_hints(LearnerProfiles.profile_of)) == ["tx", "learner_id", "return"]


# --- the notice contacts (FAM-D1, FAM-Q17) ------------------------------------------------------------------------------------


def test_notice_contacts_replaces_guardian_contacts_and_keeps_the_old_names_working() -> None:
    assert typing.get_protocol_members(NoticeContacts) == {"contacts_for"}
    assert GuardianContacts is NoticeContacts and GuardianContactRecord is NoticeRecipient
    recipient = NoticeRecipient("guardian-synthetic-1", "sms", GuardianContact("+10000000000"))
    assert (recipient.guardian_id, recipient.channel) == ("guardian-synthetic-1", "sms")
    assert "+1000" not in repr(recipient)


# --- the acknowledgement's party (FAM-D7, FAM-D35) -----------------------------------------------------------------------------


def test_an_acknowledgement_names_who_acknowledged() -> None:
    assert (PARTY_GUARDIAN, PARTY_SELF) == ("guardian", "self") and frozenset({"guardian", "self"}) == PARTY_KINDS
    by_guardian = SafetyAcknowledgement("learner-1", "guardian-1", "event-1")
    assert (by_guardian.party_kind, by_guardian.party_id, by_guardian.guardian_id) == ("guardian", "guardian-1", "guardian-1")
    by_learner = SafetyAcknowledgement("learner-1", "learner-1", "event-1", PARTY_SELF)
    assert (by_learner.party_kind, by_learner.party_id, by_learner.guardian_id) == ("self", "learner-1", "")
    assert [f.name for f in dataclasses.fields(SafetyAcknowledgement)] == ["learner_id", "party_id", "cause_event_id", "party_kind"]


def test_a_third_kind_of_party_does_not_exist() -> None:
    with pytest.raises(ValueError, match="^a party is a guardian or the learner themselves$"):
        SafetyAcknowledgement("learner-1", "support-1", "event-1", "support")
