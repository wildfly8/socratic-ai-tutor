"""The pure parts of the application layer: stream names, the consent mapping, the merge of the metrics' numbers with the analysis', the digest of the
code that computes a decision, the held-out references and the building blocks of an assessment (the items of a test). Synthetic data only."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path

import pytest

from socratic_ai_tutor.curriculum.contracts import ClaimRef, InquiryRef, synthetic_inquiry
from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.outcomes.application import decision_service as DS
from socratic_ai_tutor.outcomes.application import ports
from socratic_ai_tutor.outcomes.application.assessment_service import build_items
from socratic_ai_tutor.outcomes.application.held_out import held_out_refs
from socratic_ai_tutor.outcomes.application.refs import inquiry_ref
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey, QuestionsPerClaim
from socratic_ai_tutor.outcomes.domain.rows import EndKind, EnrollmentRow, LessonRow, SnapshotTables
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.lexicon import TermSpec, normalize
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.fakes import FakeAssets
from tests.property.outcomes.strategies import B_ROWS, at, draft_state, locked_state, synthetic_content

Obs = D.Observation


def test_the_streams_are_named_by_aggregate_and_owner() -> None:
    assert ports.protocol_stream("pilot-2027") == "protocol:pilot-2027" and ports.register_stream("register-2027") == "register:register-2027"
    assert ports.decision_stream("a" * 64) == "decisions:" + "a" * 64 and ports.offer_stream("learner-1") == "offer:learner-1"
    assert ports.assessment_stream("learner-1", "s-9") == "assessment:learner-1:s-9" and ports.survey_stream("learner-1") == "survey:learner-1"
    assert (ports.PILOT_PROTOCOL_ID, ports.PILOT_REGISTER_ID) == ("pilot-2027", "register-2027")


def test_a_stream_belongs_to_the_scope_that_row_level_security_reads_from_its_name() -> None:
    assert ports.scope_of("protocol:pilot-2027") == ports.scope_of("decisions:" + "a" * 64) == "cohort"  # no learner data
    assert ports.scope_of("register:register-2027") == "ops"  # it names learners
    assert [ports.scope_of(name) for name in ("assessment:learner-1:s-1", "offer:learner-1", "survey:learner-1", "anything-else:x")] == ["learner"] * 4
    ports.check_scope("assessment:learner-1:s-1", "learner-1")
    ports.check_scope("protocol:pilot-2027", None)
    for stream, owner in (("assessment:learner-1:s-1", None), ("protocol:pilot-2027", "learner-1"), ("register:register-2027", "learner-1")):
        with pytest.raises(ValueError, match="^a learner's stream names its learner and no other stream does$"):
            ports.check_scope(stream, owner)


def test_the_gates_token_gives_the_consent_facts_the_enrollment_needs_with_the_declared_band() -> None:
    token = GateToken(True, frozenset({"core", "research", "audio"}), 7, learner_id="learner-1", consent_status="granted", band="adult")
    facts = ports.consent_from_token(token)
    assert facts == E.ConsentFacts(True, frozenset({"core", "research", "audio"}), 7, "adult") and facts.covers_research() and facts.adult
    assert not ports.consent_from_token(GateToken(False, frozenset({"core", "research"}), 2, band="adult")).covers_research()
    assert not ports.consent_from_token(GateToken(True, frozenset({"core"}), 2, band="adult")).covers_research()
    minor = ports.consent_from_token(GateToken(True, frozenset({"core", "research"}), 2, band="minor"))
    assert minor.band == "minor" and not minor.adult and minor.covers_research()
    unknown = ports.consent_from_token(GateToken(True, frozenset({"core", "research"}), 2))
    assert unknown.band == "" and not unknown.adult  # a learner without a gate's band is read as a minor


def test_the_merge_keeps_the_metrics_value_and_adds_the_analysis_interval() -> None:
    measured = {"SC-OUT-5": Obs(F(3, 10)), "SC-OUT-1": Obs(F(7, 10)), "SC-OUT-6a": Obs(None)}
    learned = {"SC-OUT-5": Obs(None, F(17, 100), F(48, 100)), "SC-OUT-4": Obs(F(25), F(5), F(45)), "SC-OUT-6a": Obs(None, F(1), F(2))}
    merged = DS.merge_observations(measured, learned)
    assert merged == {"SC-OUT-5": Obs(F(3, 10), F(17, 100), F(48, 100)),  # the value from the rows, the interval from the analysis
                      "SC-OUT-1": Obs(F(7, 10)),  # the metrics' own, untouched
                      "SC-OUT-4": Obs(F(25), F(5), F(45)),  # the analysis' own
                      "SC-OUT-6a": Obs(None, F(1), F(2))}  # no value in the metrics: the analysis' stands as it is
    overriding = DS.merge_observations({"SC-OUT-4": Obs(F(1))}, {"SC-OUT-4": Obs(F(25), F(5), F(45))})
    assert overriding == {"SC-OUT-4": Obs(F(25), F(5), F(45))}  # an estimate of the analysis replaces a bare number
    assert measured == {"SC-OUT-5": Obs(F(3, 10)), "SC-OUT-1": Obs(F(7, 10)), "SC-OUT-6a": Obs(None)}  # the inputs are not changed


class _Analysis:
    digest = "analysis-digest-1"

    def __init__(self) -> None:
        self.requests: list[D.AnalysisInput] = []

    def run(self, request: D.AnalysisInput) -> D.AnalysisOutput:
        self.requests.append(request)
        return D.AnalysisOutput(self.digest, {"SC-OUT-4": Obs(F(25), F(5), F(45)), "SC-OUT-1": Obs(None, F(1, 5), F(1, 2))})


def test_the_pipeline_is_the_metrics_and_the_analysis_with_the_digest_of_both() -> None:
    analysis, content = _Analysis(), synthetic_content()
    protocol = locked_state(content)
    done = LessonRow("p-1", 3, EndKind.COMPLETED, False, False, 0, 0, 1, 0, 0, 0, True)
    tables = SnapshotTables(enrollments=(EnrollmentRow("p-1", "A", "typical", "completed"),), lessons=(done,))
    assert protocol.locked_hash is not None
    snapshot = Snapshot.build(protocol.locked_hash, at(), tables)
    request = D.AnalysisInput(snapshot, content, 77)
    output = DS.pipeline(analysis)(request)
    assert analysis.requests == [request]  # the analysis got exactly the request it was given
    assert output.digest == hashlib.sha256(f"analysis-digest-1:{DS.code_digest()}".encode()).hexdigest()
    assert output.observations["SC-OUT-4"] == Obs(F(25), F(5), F(45)) and output.observations["SC-OUT-7"] == Obs(F(0))  # the analysis' and the metrics'
    assert output.observations["SC-OUT-1"] == Obs(F(1), F(1, 5), F(1, 2))  # one completed session: the metrics' 1 with the analysis' interval
    assert "SC-OUT-11" not in output.observations and "SC-OUT-5b" not in output.observations  # the withdrawn endpoints are nobody's
    assert DS.pipeline(analysis)(request) == output  # a pure function


def test_the_digest_of_the_code_changes_with_the_code_it_names() -> None:
    assert DS.code_digest() == DS.code_digest() and len(DS.code_digest()) == 64
    names = sorted(Path(str(module.__file__)).name for module in DS.CODE_MODULES)
    assert names == ["canonical.py", "cost.py", "decision.py", "metrics.py", "rows.py"]
    expected = hashlib.sha256("".join(hashlib.sha256(Path(str(m.__file__)).read_text(encoding="utf-8").encode()).hexdigest()
                                      for m in DS.CODE_MODULES).encode()).hexdigest()
    assert DS.code_digest() == expected  # the digest is the hash of the hashes of the modules, in order


# --- the held-out references --------------------------------------------------------------------------------------------------------


def b_claim(row: tuple[str, str, str]) -> ClaimRef:
    """`003`'s own reference of a claim of set B, from its synthetic inquiry (the source of truth for the tests' hashes)."""
    return ClaimRef(synthetic_inquiry(row[0], 1).ref, row[1])


def test_the_held_out_refs_are_claim_refs_of_003_and_empty_unless_the_protocol_is_locked_and_the_learner_active() -> None:
    content = synthetic_content()
    enrollment = E.Enrollment(1, "learner-synthetic-1", "participant-1", "A", "typical", 1, None, at())
    locked = locked_state(content)
    held = held_out_refs(locked, enrollment)
    assert held == {b_claim(row) for row in B_ROWS[:3]}  # taught A, held out B, as `003` names them: inquiry, version, hash and claim
    assert all(isinstance(ref, ClaimRef) and isinstance(ref.inquiry, InquiryRef) for ref in held)
    assert held_out_refs(None, enrollment) == frozenset() and held_out_refs(locked, None) == frozenset()
    assert held_out_refs(draft_state(content), enrollment) == frozenset()
    assert held_out_refs(locked_state(content, status=locked.status.__class__.CLOSED), enrollment) == frozenset()
    opened = replace(enrollment, window_opened_at=at(15))
    assert {ref.inquiry.inquiry_id for ref in held_out_refs(locked, opened)} == {"inq-a1", "inq-a2", "inq-b1", "inq-b2"}
    assert len(held_out_refs(locked, opened)) == 6  # U and T
    withdrawn = replace(enrollment, status=E.EnrollmentStatus.WITHDRAWN, ended_at=at(3), withdrawn_reason="learner_stopped")
    assert held_out_refs(locked, withdrawn) == frozenset()


# --- the items of a test ----------------------------------------------------------------------------------------------------------


CONTENT = synthetic_content(size=3)  # A: inq-a1/c1, inq-a1/c2, inq-a2/c1; B: inq-b1/c1, inq-b1/c2, inq-b2/c1


def refs_of(content=CONTENT) -> list[InquiryRef]:
    return [inquiry_ref(pin) for pin in dict.fromkeys(claim.ref.inquiry for claim in content.item_sets.assessed())]


def offered(content=CONTENT, *, choices: int = 2, explains: int = 1, **knobs) -> list:
    assets = FakeAssets(content, choices=choices, explains=explains)
    for name, value in knobs.items():
        setattr(assets, name, value)
    return assets.assessment_questions(refs_of(content))


def test_a_test_is_made_of_the_questions_of_every_assessed_claim_in_the_ports_order_by_set_then_claim() -> None:
    items = build_items(CONTENT, offered(), frozenset())
    assert not isinstance(items, Rejection)
    assert len(items) == 6 * 3  # six assessed claims, two `choice` and one `explain` question each (the draft's QuestionsPerClaim)
    claims = [claim for claim in (*CONTENT.item_sets.a, *CONTENT.item_sets.b) for _ in range(3)]
    assert [item.claim for item in items] == [claim.ref for claim in claims]  # the pins the protocol froze, A and then B
    assert [item.format for item in items[:3]] == [A.Format.CHOICE, A.Format.CHOICE, A.Format.EXPLAIN]
    assert [item.question_id for item in items[:3]] == ["c1-c0", "c1-c1", "c1-e0"]
    assert all(not item.problems() and not A.stem_leaks(item) for item in items)
    assert all(item.concealed == claim.concealed for item, claim in zip(items, claims, strict=True))


def test_a_test_asks_as_many_questions_of_each_format_as_the_protocol_says() -> None:
    asked = replace(CONTENT, questions_per_claim=QuestionsPerClaim(choice=1, explain=2))
    items = build_items(asked, offered(asked, choices=3, explains=2), frozenset())
    assert not isinstance(items, Rejection) and len(items) == 6 * 3
    assert [(item.format, item.question_id) for item in items[:3]] == [
        (A.Format.CHOICE, "c1-c0"), (A.Format.EXPLAIN, "c1-e0"), (A.Format.EXPLAIN, "c1-e1")]  # the first of the port's, formats kept apart


def test_an_item_conceals_the_terms_of_the_protocol_and_the_terms_003_adds_once_each() -> None:
    questions = offered()
    extra = TermSpec(("further term",))
    widened = [replace(q, concealed=(*q.concealed, extra, *q.concealed)) for q in questions]
    items = build_items(CONTENT, widened, frozenset())
    assert not isinstance(items, Rejection)
    claim = CONTENT.item_sets.a[0]
    assert items[0].concealed == (*claim.concealed, extra)  # the protocol's first, then `003`'s own; no term twice


@pytest.mark.parametrize("knob, value, code, detail", [
    ("drop", {ClaimKey("inq-a1", "c2")}, "assets_incomplete", "an assessed claim lacks the questions the protocol asks"),
    ("version_shift", 1, "assets_version_mismatch", "a question is not of the inquiry version the protocol pinned"),
    ("extra_claim", True, "assets_wrong_set", "a question is of a claim that the protocol does not assess"),
])
def test_what_003_lacks_or_gets_wrong_is_a_typed_refusal(knob: str, value, code: str, detail: str) -> None:
    assert build_items(CONTENT, offered(**{knob: value}), frozenset()) == Rejection(code, detail)


def test_a_claim_with_too_few_questions_of_a_format_is_incomplete() -> None:
    expected = Rejection("assets_incomplete", "an assessed claim lacks the questions the protocol asks")
    assert build_items(CONTENT, offered(choices=1), frozenset()) == expected  # two `choice` questions asked
    assert build_items(CONTENT, offered(explains=0), frozenset()) == expected
    assert not isinstance(build_items(CONTENT, offered(choices=3, explains=2), frozenset()), Rejection)  # more than asked is fine
    assert build_items(CONTENT, [], frozenset()) == expected


def test_a_question_of_an_inquiry_the_protocol_did_not_pin_is_a_version_mismatch() -> None:
    questions = offered()
    stranger = replace(questions[0], inquiry=InquiryRef("inq-z9", 1, "sha256:" + "0" * 64))
    assert build_items(CONTENT, [*questions, stranger], frozenset()) == Rejection(
        "assets_version_mismatch", "a question is not of the inquiry version the protocol pinned")
    other_hash = replace(questions[0], inquiry=replace(questions[0].inquiry, content_hash="sha256:" + "f" * 64))  # the version's text changed
    assert isinstance(build_items(CONTENT, [other_hash, *questions[1:]], frozenset()), Rejection)


def test_an_assessment_question_worded_as_a_guiding_question_of_a_lesson_is_refused() -> None:
    questions = offered()
    guiding = frozenset({normalize(questions[1].text.text)})
    assert build_items(CONTENT, questions, guiding) == Rejection("lesson_questions_in_assessment", "an assessment question is a guiding question of a lesson")
    assert not isinstance(build_items(CONTENT, questions, frozenset({normalize("A question that no test asks")})), Rejection)
    shouted = frozenset({normalize(questions[2].text.text.upper() + "!!")})  # the texts are compared as the term matcher reads them
    assert isinstance(build_items(CONTENT, questions, shouted), Rejection)
    spare = offered(choices=3)  # the third `choice` question of the first claim is never asked, so it is never checked
    assert not isinstance(build_items(CONTENT, spare, frozenset({normalize(spare[2].text.text)})), Rejection)
    assert isinstance(build_items(CONTENT, spare, frozenset({normalize(spare[0].text.text), normalize(spare[1].text.text)})), Rejection)
