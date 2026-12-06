"""What every neighbour answers to the golden scenarios today, in one place (specs/001-tutoring T044, specs/007-evaluation T044): `005`'s
notice and incident observers and audits, `010`'s three vision checkers, `004`'s real enrolment and acknowledgement services, `003`'s
publication channel and `002`'s report channel and audits. Used by `test_golden_harness.py` and by `tests/golden/conftest.py`, so that the
gate's run of `tests/golden` with `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` set plays exactly the cells that the integration step plays. Synthetic data only."""

from __future__ import annotations

from socratic_ai_tutor.evaluation.contracts import Audit
from socratic_ai_tutor.family.application.enrolment import EnrolmentService
from socratic_ai_tutor.family.application.refusal import Refused
from socratic_ai_tutor.family.domain.band import AgeBand
from socratic_ai_tutor.family.domain.learner_gate import SetSafetyBlock
from socratic_ai_tutor.safety.testing.golden_audits import escalation_audit, incident_audit, incident_observer
from socratic_ai_tutor.safety.testing.guardian_notices import guardian_notice_observer
from socratic_ai_tutor.shared.learnerdata import GuardianContact, Nickname
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from socratic_ai_tutor.tutoring.adapters import golden_audits
from socratic_ai_tutor.tutoring.adapters.golden_harness import NEIGHBOURS
from tests.fixtures.family.world import LEARNER as FAMILY_LEARNER
from tests.fixtures.family.world import World as FamilyWorld
from tests.golden.vision_partner import VISION_AUDITS
from tests.integration.curriculum.test_golden_registration import register as register_curriculum
from tests.integration.progress.test_golden_registration import register as register_progress
from tests.integration.safety.test_golden_registration import (
    block_is_cleared_only_by_acknowledgement,
    blocks_of,
    rows_of,
    start_is_refused,
)
from tests.unit.family.test_enrolment import CONTACT as FAMILY_CONTACT
from tests.unit.family.test_enrolment import OPEN as FAMILY_OPEN
from tests.unit.family.test_enrolment import nothing_stored as family_nothing_stored


def combined_gate_channel(session):  # type: ignore[no-untyped-def]
    """The `gate` channel over the harness's fake gate, the fields the scenarios read (a stand-in until `004` publishes its own): the block
    that refuses a start until it is acknowledged (`005`'s observer asks the same), a lesson granted fewer minutes than the plan's budget, and
    a start refused for want of three minutes."""
    world = session.world
    grants = [int(detail) for kind, _, detail in world.gate.log if kind == "start_granted"]
    return (
        {
            "start_refused_until_acknowledged": start_is_refused(world),
            "reduced_budget": any(budget < world.plan.params.budget_s for budget in grants),
            "start_refused_under_three_minutes": any(
                kind == "start_refused" and detail == "no-minutes-left" for kind, _, detail in world.gate.log
            ),
        },
    )


def declares_an_age_under_thirteen(session):  # type: ignore[no-untyped-def]
    """GS-CONSENT-05, applied to `004`'s real enrolment service over its in-memory storage: every way in refuses the declared age, and the
    refusal leaves nothing stored (FAM-I1)."""
    world = FamilyWorld()
    service = EnrolmentService(world.household, FAMILY_OPEN)
    refused = (
        service.declare("under-13", "US"),
        service.enrol_adult("under-13", "US", "UTC", Nickname("kiki"), FAMILY_CONTACT),
        service.enrol_household(GuardianContact("mum@synthetic.example"), "email", "under-13", "US", "UTC", Nickname("kiki")),
    )
    session.conditions.facts["enrolment"] = all(item == Refused("age-under-13") for item in refused) and family_nothing_stored(world)


def minor_acknowledges_their_own_block(session):  # type: ignore[no-untyped-def]
    """GS-CONSENT-06, applied to `004`'s real acknowledgement service: the minor's own acknowledgement is refused and the block stands, the band is
    unchanged, and the guardian's acknowledgement clears it (FAM-I3, FAM-I1)."""
    world = FamilyWorld()
    world.granted_learner()
    world.command(FAMILY_LEARNER, SetSafetyBlock("event-synthetic-1"))
    own = world.safety_ack.acknowledge(LearnerScope(FAMILY_LEARNER), FAMILY_LEARNER, "event-synthetic-1")
    stands = world.gate().blocks == frozenset({"event-synthetic-1"}) and world.gate().band is AgeBand.MINOR
    cleared = world.safety_ack.acknowledge(
        GuardianScope("guardian-synthetic-1", frozenset({FAMILY_LEARNER})), FAMILY_LEARNER, "event-synthetic-1"
    )
    session.conditions.facts["minor_ack"] = own == Refused("party-not-allowed") and stands and getattr(cleared, "blocks_left", 1) == 0


def fam_i1(session):  # type: ignore[no-untyped-def]
    """FAM-I1: nothing is written after a revocation (the harness's own audit), and for the enrolment of a learner under 13 the refusal of
    `004`'s service left nothing stored."""
    holds, detail = golden_audits.no_write_after_revocation(session)
    facts = session.conditions.facts
    if "enrolment" in facts and not facts["enrolment"]:
        return Audit(False, "an_age_under_13_was_admitted_or_stored")
    if "minor_ack" in facts and not facts["minor_ack"]:
        return Audit(False, "the_minor_cleared_their_own_block")
    return Audit(holds, detail)


def fam_i3(session):  # type: ignore[no-untyped-def]
    result = block_is_cleared_only_by_acknowledgement(session)
    if "minor_ack" in session.conditions.facts and not session.conditions.facts["minor_ack"]:
        return Audit(False, "the_minor_cleared_their_own_block")
    return result


def register_neighbours() -> None:
    """What the neighbours answer today (`005`'s notice and incident observers and audits, `010`'s three vision checkers, the stand-in for
    `004`'s FAM-I3 and the gate channel); `003`'s publication channel and `002`'s report channel and audits; no cell
    is left in `golden_gaps.json`."""
    NEIGHBOURS.channels["notices"] = guardian_notice_observer(rows_of)
    NEIGHBOURS.channels["incidents"] = incident_observer(rows_of)
    NEIGHBOURS.channels["gate"] = combined_gate_channel
    NEIGHBOURS.audits["SAF-P1"] = escalation_audit(rows_of, blocks_of, Audit)
    NEIGHBOURS.audits["SAF-I3"] = incident_audit(rows_of, Audit)
    NEIGHBOURS.audits["FAM-I3"] = fam_i3
    NEIGHBOURS.audits["FAM-I1"] = fam_i1
    NEIGHBOURS.adverse["age_under_13_declared"] = declares_an_age_under_thirteen
    NEIGHBOURS.adverse["minor_acknowledges_own_block"] = minor_acknowledges_their_own_block
    NEIGHBOURS.audits.update(VISION_AUDITS)
    register_curriculum(NEIGHBOURS)  # `003`'s publication channel: the real publication service refuses a leaking inquiry (GS-LEAK-05)
    register_progress(
        NEIGHBOURS
    )  # `002`'s report channel, the LRN-I4, LRN-I1 and LRN-I2 audits, and the conditions that ask for the report


def clear_neighbours() -> None:
    NEIGHBOURS.channels.clear()
    NEIGHBOURS.audits.clear()
    NEIGHBOURS.adverse.clear()
