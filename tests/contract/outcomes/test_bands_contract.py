"""The age bands the outcomes domain names are the ones `004-family`'s gate publishes (specs/008-outcomes contracts/ports.md section 3; OUT-D24, FR-OUT-18).

The outcomes domain imports only the standard library and the shared kernel (constitution, Dependency Rules), so it cannot read `family.contracts`;
it keeps its own copy of the three constants, and this test, which may import both, is what ties the copies to the gate's: a band renamed or added
there fails here, not in the pilot. The adapter that reads the gate (`ports.consent_from_token`) is checked in the same way: a token of each band
becomes the consent facts of that band, and a band the domain does not know stays unknown, which the register treats as needing an assent."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.family import contracts as family_contracts
from socratic_ai_tutor.outcomes.application import ports
from socratic_ai_tutor.outcomes.domain import protocol


def test_the_domain_names_the_bands_the_gate_publishes() -> None:
    assert protocol.BAND_ADULT == family_contracts.BAND_ADULT
    assert protocol.BAND_MINOR == family_contracts.BAND_MINOR
    assert protocol.BANDS == family_contracts.BANDS
    assert protocol.BAND_ADULT != protocol.BAND_MINOR and len(protocol.BANDS) == 2


@pytest.mark.parametrize("band", sorted(family_contracts.BANDS))
def test_a_gate_token_of_each_band_becomes_consent_facts_of_that_band(band: str) -> None:
    token = family_contracts.GateToken(True, frozenset({"outcomes_pilot"}), 3, learner_id="learner-synthetic-1", band=band)
    facts = ports.consent_from_token(token)
    assert facts.band == band and facts.adult == (band == protocol.BAND_ADULT)
    assert facts.granted and facts.epoch == 3 and facts.scopes == frozenset({"outcomes_pilot"})


def test_a_learner_without_a_gate_has_no_band_and_is_not_an_adult() -> None:
    facts = ports.consent_from_token(family_contracts.GateToken(False, frozenset(), 0))
    assert facts.band == "" and not facts.adult and not facts.granted
