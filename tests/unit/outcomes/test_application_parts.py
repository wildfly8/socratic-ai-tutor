"""The pure parts of the application layer: stream names, the consent mapping, the merge of the metrics' numbers with the analysis', the digest of the code
that computes a decision, the held-out refs and the assessment items' building blocks. Synthetic data only."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path

from socratic_ai_tutor.curriculum.contracts import ItemRef
from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.outcomes.application import decision_service as DS
from socratic_ai_tutor.outcomes.application import ports
from socratic_ai_tutor.outcomes.application.held_out import held_out_refs
from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.rows import EnrollmentRow, SnapshotTables
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from tests.property.outcomes.strategies import at, draft_state, locked_state, synthetic_content

Obs = D.Observation


def test_the_streams_are_named_by_aggregate_and_owner() -> None:
    assert ports.protocol_stream("pilot-2027") == "protocol:pilot-2027" and ports.register_stream("register-2027") == "register:register-2027"
    assert ports.decision_stream("a" * 64) == "decisions:" + "a" * 64 and ports.offer_stream("child-1") == "offer:child-1"
    assert ports.assessment_stream("child-1", "s-9") == "assessment:child-1:s-9" and ports.survey_stream("child-1") == "survey:child-1"
    assert (ports.PILOT_PROTOCOL_ID, ports.PILOT_REGISTER_ID) == ("pilot-2027", "register-2027")


def test_the_child_gates_token_gives_the_consent_facts_the_enrollment_needs() -> None:
    token = GateToken(True, frozenset({"core", "research", "audio"}), 7, child_id="child-1", consent_status="granted")
    facts = ports.consent_from_token(token)
    assert facts == E.ConsentFacts(True, frozenset({"core", "research", "audio"}), 7) and facts.covers_research()
    assert not ports.consent_from_token(GateToken(False, frozenset({"core", "research"}), 2)).covers_research()
    assert not ports.consent_from_token(GateToken(True, frozenset({"core"}), 2)).covers_research()


def test_the_merge_keeps_the_metrics_value_and_adds_the_analysis_interval() -> None:
    measured = {"SC-OUT-11": Obs(F(3, 10)), "SC-OUT-1": Obs(F(7, 10)), "SC-OUT-6a": Obs(None)}
    learned = {"SC-OUT-11": Obs(None, F(17, 100), F(48, 100)), "SC-OUT-4": Obs(F(25), F(5), F(45)), "SC-OUT-6a": Obs(None, F(1), F(2))}
    merged = DS.merge_observations(measured, learned)
    assert merged == {"SC-OUT-11": Obs(F(3, 10), F(17, 100), F(48, 100)),  # the value from the rows, the interval from the analysis
                      "SC-OUT-1": Obs(F(7, 10)),  # the metrics' own, untouched
                      "SC-OUT-4": Obs(F(25), F(5), F(45)),  # the analysis' own
                      "SC-OUT-6a": Obs(None, F(1), F(2))}  # no value in the metrics: the analysis' stands as it is
    overriding = DS.merge_observations({"SC-OUT-4": Obs(F(1))}, {"SC-OUT-4": Obs(F(25), F(5), F(45))})
    assert overriding == {"SC-OUT-4": Obs(F(25), F(5), F(45))}  # an estimate of the analysis replaces a bare number
    assert measured == {"SC-OUT-11": Obs(F(3, 10)), "SC-OUT-1": Obs(F(7, 10)), "SC-OUT-6a": Obs(None)}  # the inputs are not changed


class _Analysis:
    digest = "analysis-digest-1"

    def __init__(self) -> None:
        self.requests: list[D.AnalysisInput] = []

    def run(self, request: D.AnalysisInput) -> D.AnalysisOutput:
        self.requests.append(request)
        return D.AnalysisOutput(self.digest, {"SC-OUT-4": Obs(F(25), F(5), F(45)), "SC-OUT-11": Obs(None, F(1, 5), F(1, 2))})


def test_the_pipeline_is_the_metrics_and_the_analysis_with_the_digest_of_both() -> None:
    analysis, content = _Analysis(), synthetic_content()
    protocol = locked_state(content)
    snapshot = Snapshot.build(protocol.locked_hash, at(), SnapshotTables(enrollments=(EnrollmentRow("p-1", "A", "typical", "completed"),)))
    request = D.AnalysisInput(snapshot, content, 77)
    output = DS.pipeline(analysis)(request)
    assert analysis.requests == [request]  # the analysis got exactly the request it was given
    assert output.digest == hashlib.sha256(f"analysis-digest-1:{DS.code_digest()}".encode()).hexdigest()
    assert output.observations["SC-OUT-4"] == Obs(F(25), F(5), F(45)) and output.observations["SC-OUT-7"] == Obs(F(0))  # the analysis' and the metrics'
    assert output.observations["SC-OUT-11"] == Obs(F(0), F(1, 5), F(1, 2))  # one completing family, none accepted: the metrics' 0 with the analysis' interval
    assert DS.pipeline(analysis)(request) == output  # a pure function


def test_the_digest_of_the_code_changes_with_the_code_it_names() -> None:
    assert DS.code_digest() == DS.code_digest() and len(DS.code_digest()) == 64
    names = sorted(Path(str(module.__file__)).name for module in DS.CODE_MODULES)
    assert names == ["canonical.py", "cost.py", "decision.py", "metrics.py", "rows.py"]
    one = hashlib.sha256("".join(hashlib.sha256(Path(str(m.__file__)).read_text(encoding="utf-8").encode()).hexdigest() for m in DS.CODE_MODULES).encode()).hexdigest()
    assert DS.code_digest() == one  # the digest is the hash of the hashes of the modules, in order


def test_the_held_out_refs_are_empty_unless_the_protocol_is_locked_and_the_child_is_an_active_enrollment() -> None:
    content = synthetic_content()
    enrollment = E.Enrollment(1, "child-synthetic-1", "participant-1", "A", "typical", 1, at(-1), at())
    locked = locked_state(content)
    assert held_out_refs(locked, enrollment) == {ItemRef("w-03", 1), ItemRef("w-04", 1), ItemRef("w-05", 1)}
    assert held_out_refs(None, enrollment) == frozenset() and held_out_refs(locked, None) == frozenset()
    assert held_out_refs(draft_state(content), enrollment) == frozenset() and held_out_refs(locked_state(content, status=locked.status.__class__.CLOSED), enrollment) == frozenset()
    opened = replace(enrollment, window_opened_at=at(21))
    assert {ref.item_id for ref in held_out_refs(locked, opened)} == {f"w-0{n}" for n in range(6)}
    withdrawn = replace(enrollment, status=E.EnrollmentStatus.WITHDRAWN, ended_at=at(3), withdrawn_reason="guardian")
    assert held_out_refs(locked, withdrawn) == frozenset()


def test_a_stream_belongs_to_the_scope_that_row_level_security_reads_from_its_name() -> None:
    assert ports.scope_of("protocol:pilot-2027") == ports.scope_of("decisions:" + "a" * 64) == "cohort"  # no child data
    assert ports.scope_of("register:register-2027") == "ops"  # it names children
    assert [ports.scope_of(name) for name in ("assessment:child-1:s-1", "offer:child-1", "survey:child-1", "anything-else:x")] == ["child"] * 4
