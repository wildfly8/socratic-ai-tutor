"""The age band, the kinds of party that act on a learner's gate, and who holds an account (specs/004-family FAM-D34,
FAM-D35, FAM-D36; invariants FAM-I1 (e), A4).

A learner declares one of two bands at enrolment, never a birth date: `minor` (13 to 17) or `adult` (18 and over). A declared age
under 13 is a refusal and creates nothing (FAM-D34), so it is not a band. The band is declared and never verified (A4) and it
is fixed on an account (FAM-D36). The party that acts on a gate is a `guardian` (a guardian of this learner) or the learner
`self`; the account holder, the party whose consent the law needs, is a guardian for a minor and the learner for an adult.
Pure: the standard library and `shared.result`.
"""

from __future__ import annotations

from enum import Enum

from socratic_ai_tutor.shared.result import Rejection

UNDER_13 = "under-13"  # what a person who is younger than the product's range declares: nothing is created for them


class AgeBand(Enum):
    MINOR = "minor"  # declared 13 to 17: a guardian is the account holder
    ADULT = "adult"  # declared 18 and over: the learner is the account holder


class PartyKind(Enum):
    GUARDIAN = "guardian"  # a guardian scope that covers this learner
    SELF = "self"  # the learner's own scope


def holder_of(band: AgeBand) -> PartyKind:
    """`holder(minor) = guardian` and `holder(adult) = self`."""
    return PartyKind.GUARDIAN if band is AgeBand.MINOR else PartyKind.SELF


def declared_band(declared: object) -> AgeBand | Rejection:
    """What an enrolment's declaration of age means: one of the two bands, the refusal of an age under 13, or no band."""
    if declared == UNDER_13:
        return Rejection("age-under-13")
    for band in AgeBand:
        if declared == band.value:
            return band
    return Rejection("age-band-not-supported")
