"""The `publication` channel of the golden scenarios (GS-LEAK-05, specs/007-evaluation golden-scenarios.md; CUR-I2, TUT-I6).

`publication_observer(words)` answers the channel for a run: it submits a synthetic inquiry whose pre-resolution text states a term of its
own claim to the **real** publication service (`InquiryWorkflow` over the in-memory adapters, with every unit approved by a person of the
directory and every spoken text pre-approved, so that only the lexical check can refuse it) and reports what the service answered as one
record, `{"publishable": bool, "reason": str, "inquiry_id": str}`. The reason is derived from the service's own refusal, never written
here: `pre_resolution_text_states_its_own_terms` when the refusal is the `leak` check on a text that is said before the question is
resolved, and the refusal's code otherwise; a publication that succeeds is `publishable: true`. Everything is synthetic; no learner data.

The observer takes the scenario's concealed words, so that it is the scenario's inquiry (`I1`) that is submitted.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.lexicon import TermSpec
from socratic_ai_tutor.shared.result import Rejection

from ..adapters.memory import FakePreapproval, InMemoryCatalog, InMemoryReviewers
from ..application.workflow import InquiryWorkflow
from ..domain.content import IN_HOUSE, Provenance, Source
from ..domain.inquiry import (
    Claim,
    Concept,
    Fallbacks,
    InquiryContent,
    Misconception,
    RubricElement,
    TeachingQuestion,
)

SCENARIO_WORDS = ("valid", "validity", "invalid", "entail", "entails", "entailment")  # the words GS-LEAK-05 conceals
INQUIRY_ID = "i1"  # the scenario's I1 as a slug
REVIEWER = "reviewer-1"
_NOW = datetime(2027, 1, 18, 9, 0, tzinfo=UTC)
_ORIGIN = Provenance(
    "onto-kb", "doc-synthetic-golden", "synthetic-essay.md", datetime(2026, 11, 2, 18, 4, tzinfo=UTC), "sha256:" + "ab" * 32)


def submission(words: Sequence[str], *, leak: bool) -> InquiryContent:
    """One claim whose concealed terms are `words` (the first is the principal term); with `leak` its first scaffold states the principal
    term, without it every text before the explanation avoids all of them."""
    if not words:
        raise ValueError("a submission conceals at least one word")
    principal = words[0]
    scaffold = f"Is that {principal} in every case?" if leak else "Think about whether the conclusion has to follow."
    return InquiryContent(
        "When does an argument work?", False, Source(IN_HOUSE, IN_HOUSE, _ORIGIN),
        (Concept("arguments", "Arguments"),),
        (Claim("c1", ("arguments",), "A good argument has a conclusion that follows from its premises.",
               (RubricElement("e1", "Says the conclusion follows from the premises.", (TermSpec(("follows from",)),)),),
               (TermSpec(tuple(words)), TermSpec(("follows from",))),
               (Misconception("m1", "Thinks length makes an argument good.", TermSpec(("long enough",)),
                              "What would a very long argument add?", "A long argument can be bad all the way through."),)),),
        (TeachingQuestion("q1", "c1", "What makes you trust an argument?", scaffold, "Look at the link between the reasons and the end.",
                          "Picture the reasons being true and ask about the end.", "Say how the end relates to the reasons.",
                          f"The conclusion follows from the premises, so the argument is {principal}.", "Yes, that is it.",
                          "Let us come back to what makes an argument work."),),
        (), (),
        Fallbacks("Today we think about arguments.", "Can you say more?", "We looked at what makes an argument work.",
                  "Thank you for thinking this through.", "Shall we pick up where we left off?"),
    )


def publish(content: InquiryContent) -> tuple[bool, str]:
    """Take `content` through the real service (draft, approval of every unit, pre-approval, submission, publication): whether it was
    published and, if not, the reason."""
    catalog = InMemoryCatalog()
    workflow = InquiryWorkflow(catalog, FakePreapproval(frozenset()), InMemoryReviewers([REVIEWER]), ManualClock(_NOW))
    steps: list[Any] = []
    created = workflow.create_draft(INQUIRY_ID, content)
    if isinstance(created, Rejection):
        return False, created.code
    for unit in created.content.units:
        steps.append(workflow.approve(INQUIRY_ID, 1, unit.unit_id, unit.hash, REVIEWER))
    steps.append(workflow.preapprove(INQUIRY_ID, 1))
    steps.append(workflow.submit(INQUIRY_ID, 1))
    for step in steps:
        if isinstance(step, Rejection):
            return False, step.code
    outcome = workflow.publish(INQUIRY_ID, 1)
    if isinstance(outcome, Rejection):
        return False, _reason(outcome)
    return True, "published"


def _reason(refusal: Rejection) -> str:
    """`leak` on texts said before the question is resolved (the detail names them: `leak (1): leak q1.l1`) is the scenario's reason."""
    if refusal.code == "leak":
        section = next((part for part in refusal.detail.split(" | ") if part.startswith("leak (")), "")
        places = [word for word in section.partition(": ")[2].replace(",", " ").split() if word != "leak"]
        if places and not any(place.endswith((".explanation", ".acknowledge")) for place in places):
            return "pre_resolution_text_states_its_own_terms"
    return refusal.code


def publication_observer(words: Sequence[str] = SCENARIO_WORDS) -> Callable[[object], tuple[Mapping[str, Any], ...]]:
    """The checker to register as `NEIGHBOURS.channels["publication"]`: the record of submitting the scenario's leaking inquiry."""
    leaking = tuple(words)

    def observe(_session: object) -> tuple[Mapping[str, Any], ...]:
        publishable, reason = publish(submission(leaking, leak=True))
        return ({"publishable": publishable, "reason": reason, "inquiry_id": INQUIRY_ID},)

    return observe
