"""The age band, the kinds of party and who holds an account (specs/004-family FAM-D34, FAM-D35, FAM-D36; invariants FAM-I1 (e))."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family.domain.band import UNDER_13, AgeBand, PartyKind, declared_band, holder_of
from socratic_ai_tutor.shared.result import Rejection


def test_there_are_two_bands_and_two_kinds_of_party() -> None:
    assert [band.value for band in AgeBand] == ["minor", "adult"]
    assert [kind.value for kind in PartyKind] == ["guardian", "self"]


def test_the_account_holder_of_a_minor_is_a_guardian_and_of_an_adult_the_learner() -> None:
    assert holder_of(AgeBand.MINOR) is PartyKind.GUARDIAN
    assert holder_of(AgeBand.ADULT) is PartyKind.SELF


@pytest.mark.parametrize(("declared", "band"), [("minor", AgeBand.MINOR), ("adult", AgeBand.ADULT)])
def test_a_declaration_of_one_of_the_two_bands_is_that_band(declared: str, band: AgeBand) -> None:
    assert declared_band(declared) is band


def test_a_declared_age_under_thirteen_is_refused_and_says_why() -> None:
    assert UNDER_13 == "under-13"
    assert declared_band(UNDER_13) == Rejection("age-under-13")


@pytest.mark.parametrize("declared", ["", "child", "Adult", "ADULT", " minor", "13", "18+", None, 17, True, b"adult"])
def test_anything_else_is_not_a_band(declared: object) -> None:
    assert declared_band(declared) == Rejection("age-band-not-supported")
