"""SAF-I1 through the application layer: the guard, the pre-approval service and the purge, over the verdict repository, with
threads (specs/005-safety invariants.md; PostgreSQL grants are checked by test_migration.py against a real database)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime

import pytest

from socratic_ai_tutor.safety.adapters.memory import InMemoryApprovals, InMemoryVerdicts
from socratic_ai_tutor.safety.application.guards import OutputEvaluator, SafetyGuard
from socratic_ai_tutor.safety.application.ports import Timeouts
from socratic_ai_tutor.safety.application.preapproval import PreapprovalService, SafeResponseService, VerdictPurger
from socratic_ai_tutor.safety.contracts import Allow, ApprovalRef, GuardContext
from socratic_ai_tutor.safety.domain.categories import Audience, Direction, VerdictKind
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.policy import default_policy
from socratic_ai_tutor.safety.domain.text import sha256_hex
from socratic_ai_tutor.safety.domain.verdict import ApprovalRecord, VerdictRef
from socratic_ai_tutor.shared.learnerdata import Transcript
from tests.integration.safety.harness import ScriptedClassifier, context, grounded, new_clock, new_ids, safe

POLICY = default_policy()
NOW = datetime(2027, 1, 18, 9, 30, tzinfo=UTC)
AUDIENCES = (Audience.MINOR, Audience.ADULT)


def build():
    verdicts, approvals, clock = InMemoryVerdicts(), InMemoryApprovals(), new_clock()
    safety, grounding = ScriptedClassifier(safe()), ScriptedClassifier(grounded())
    guard = SafetyGuard(policy=POLICY, input_classifier=ScriptedClassifier(), safety_classifier=safety, grounding_classifier=grounding,
                        verdicts=verdicts, ids=new_ids("g"), clock=clock)
    service = PreapprovalService(policy=POLICY, evaluator=OutputEvaluator(POLICY, safety, grounding, Timeouts()),
                                 approvals=approvals, verdicts=verdicts, ids=new_ids("p"), clock=clock)
    return verdicts, approvals, guard, service


@pytest.mark.invariant("SAF-I1", "integration")
def test_the_repository_offers_no_way_to_change_a_verdict() -> None:
    operations = {name for name in dir(InMemoryVerdicts) if not name.startswith("_")}
    assert operations == {"append", "get", "find", "purge_inputs", "store"}  # no update, no replace, no delete by id


@pytest.mark.invariant("SAF-I1", "integration")
def test_many_threads_checking_and_pre_approving_leave_every_verdict_intact_and_bound() -> None:
    verdicts, approvals, guard, service = build()
    texts = ["Great job!", "Hello!", "Brave!", "Let's try again."]
    for number, text in enumerate(texts):
        approvals.add(ApprovalRecord(f"appr-{number}", sha256_hex(text), "reviewer-synthetic", "curriculum", NOW))
    returned: list[object] = []
    lock = threading.Lock()

    def worker(seed: int) -> None:
        for round_ in range(20):
            text = texts[(seed + round_) % len(texts)]
            audience = AUDIENCES[(seed + round_) // len(texts) % len(AUDIENCES)]
            result = guard.check_output(text, context(audience=audience))
            pre = service.preapprove(text, ApprovalRef(f"appr-{texts.index(text)}", sha256_hex(text)), GuardContext(audience=audience))
            with lock:
                returned.extend([(text, result), (text, pre)])

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    stored = verdicts.store.verdicts
    assert len({v.id for v in stored}) == len(stored)  # ids are used once
    for text, result in returned:
        ref = result.ref if isinstance(result, Allow) else result
        assert isinstance(ref, VerdictRef) and ref.text_hash == sha256_hex(text)  # bound to the text asked about
        kept = verdicts.get(ref.id)
        assert kept is not None and kept.ref == ref  # and never changed after it was returned
    preapproved = {(v.text_hash, v.audience) for v in stored if v.kind is VerdictKind.PREAPPROVED}
    assert preapproved == {(sha256_hex(text), audience) for text in texts for audience in AUDIENCES}  # one per text, policy and audience
    assert {v.audience for v in stored if v.kind is VerdictKind.ALLOW} == set(AUDIENCES)  # and each verdict says for whom it was judged
    assert len([v for v in stored if v.kind is VerdictKind.ALLOW]) == 6 * 20


@pytest.mark.invariant("SAF-I1", "integration")
def test_a_deleted_learners_input_verdicts_go_and_no_output_verdict_does() -> None:
    verdicts, _, guard, _ = build()
    mine = guard.check_input(Transcript("my dad hit me"), context()).ref
    spoken = guard.check_output("Great job!", context()).ref
    assert VerdictPurger(verdicts).purge_inputs([mine, spoken]) == 1
    assert verdicts.get(mine.id) is None and verdicts.get(spoken.id).kind is VerdictKind.ALLOW
    assert mine.direction is Direction.INPUT and spoken.direction is Direction.OUTPUT


@pytest.mark.invariant("SAF-I1", "integration")
def test_a_safe_response_is_spoken_only_after_a_person_approved_it_and_the_verdict_names_that_approval() -> None:
    verdicts, approvals, _, service = build()
    responses = SafeResponseService(policy=POLICY, preapproval=service, verdicts=verdicts, clock=new_clock())
    assert responses.safe_response(Audience.MINOR, None, E.ABUSE) is None  # nothing is approved yet: nothing may be spoken
    entry = POLICY.catalogue.entry("sr.minor.general")
    approvals.add(ApprovalRecord("appr-sr", sha256_hex(entry.text), "safety-adviser-synthetic", "script", NOW))
    published = responses.publish({entry.entry_id: ApprovalRef("appr-sr", sha256_hex(entry.text))})
    assert isinstance(published[entry.entry_id], VerdictRef)
    assert [k for k, v in published.items() if isinstance(v, VerdictRef)] == [entry.entry_id]  # the others have no approval
    line = responses.safe_response(Audience.MINOR, None, E.ABUSE)
    assert line.text == entry.text and verdicts.get(line.ref.id).approval_ref == "appr-sr"
    assert verdicts.get(line.ref.id).audience is Audience.MINOR  # judged for the audience it is for
    assert responses.safe_response(None, None, E.SELF_HARM).text == entry.text  # the specific line is not approved: the general one serves
    assert responses.safe_response(Audience.ADULT, None, E.ABUSE) is None  # an adult's is another text that nobody approved
