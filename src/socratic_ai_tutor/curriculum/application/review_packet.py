"""The review packet: what a reviewer reads before approving (specs/003-curriculum FR-CUR-17, CUR-D36, contracts/curriculum-api.md).

A plain-text document for one inquiry version. It lists the version's identity, its provenance, every problem that would block publication,
a warning for every form that one of its claims shares with a claim of another published inquiry (not a gate: `001` checks disjointness at
assembly), every unit with its content hash, authorship and approval, and, for each teaching question, the texts that must not give away the
claim beside the claim's statement and the terms they must not state, so that the reviewer can judge the paraphrase that the lexical check
cannot see (CUR-D28). The packet is the reviewer's own reading: it shows the content, so it is printed to the reviewer and never to a log.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from socratic_ai_tutor.shared.lexicon import TermSpec, states

from ..domain.content import Authorship, Usage
from ..domain.inquiry import FROZEN, InquiryVersion, Unit, publication_gaps

PRE_EXPLANATION_ROLES = ("question", "l1", "l2", "l3", "l4", "redirect")


def _forms(specs: Iterable[TermSpec]) -> str:
    return ", ".join(f'"{form}"' for spec in specs for form in spec.forms) or "(none)"


def shared_form_warnings(state: InquiryVersion, others: Iterable[InquiryVersion]) -> list[str]:
    """For each form of a concealed term of this version's claims that a concealed spec of a claim of another published inquiry states."""
    warnings: list[str] = []
    for other in others:
        if other.inquiry_id == state.inquiry_id or other.status not in FROZEN:
            continue
        for claim in state.content.claims:
            for other_claim in other.content.claims:
                for spec in claim.concealed:
                    shared = [form for form in spec.forms if any(states(form, theirs) for theirs in other_claim.concealed)]
                    where = f"claim {other_claim.claim_id} of {other.inquiry_id}"
                    warnings += [f'claim {claim.claim_id} states "{form}" which {where} conceals' for form in shared]
    return warnings


def _approvers(state: InquiryVersion, unit: Unit) -> list[str]:
    return sorted({approval.reviewer_id for approval in state.approvals if approval.unit_id == unit.unit_id and approval.hash == unit.hash})


def _unit_body(state: InquiryVersion, unit: Unit) -> list[str]:
    """The unit's content as the reviewer reads it."""
    content = state.content
    if unit.kind == "text":
        return [f"    {item.text}" for item in content.text_items if item.unit_id == unit.unit_id]
    if unit.kind == "concept":
        return [f"    {concept.label}" for concept in content.concepts if f"concept.{concept.concept_id}" == unit.unit_id]
    if unit.kind == "claim":
        claim = next(c for c in content.claims if f"claim.{c.claim_id}" == unit.unit_id)
        lines = [f"    statement: {claim.statement}", f"    concepts: {', '.join(claim.concepts)}"]
        lines += [f"    rubric {element.element_id}: {element.description} (accepts {_forms(element.accepts)})" for element in claim.rubric]
        lines.append(f"    concealed: {_forms(claim.concealed)}")
        return lines
    if unit.kind == "misconception":
        for claim in content.claims:
            for misconception in claim.misconceptions:
                if f"misconception.{claim.claim_id}.{misconception.misconception_id}" == unit.unit_id:
                    trigger = _forms([misconception.trigger]) if misconception.trigger is not None else "(none)"
                    return [f"    description: {misconception.description}", f"    trigger: {trigger}", f"    probe: {misconception.probe}",
                            f"    challenge: {misconception.challenge}"]
        return []
    if unit.kind == "material":
        material = next(m for m in content.materials if f"material.{m.material_id}" == unit.unit_id)
        where = f" ({material.locator})" if material.locator else ""
        return [f"    {material.usage.value} {material.kind.value} for {material.question_id}{where}: {material.text}"]
    return [f"    for_minors: {content.for_minors}", f"    prerequisites: {', '.join(content.prerequisites) or '(none)'}",
            f"    questions: {', '.join(q.question_id for q in content.questions)}"]


def _beside_claims(state: InquiryVersion) -> list[str]:
    """Each pre-explanation text of a teaching question beside the statement of the claim it must not give away."""
    content = state.content
    lines: list[str] = []
    for position, question in enumerate(content.teaching, start=1):
        claim = next((c for c in content.claims if c.claim_id == question.claim_id), None)
        lines.append(f"  {question.question_id} (position {position}, claim {question.claim_id})")
        lines.append(f"    claim: {claim.statement if claim is not None else '(unknown claim)'}")
        lines.append(f"    must not state: {_forms(content.f_pre(position))}")
        lines += [f"    {role}: {getattr(question, 'text' if role == 'question' else role)}" for role in PRE_EXPLANATION_ROLES]
        scaffolds = [m for m in content.materials if m.question_id == question.question_id and m.usage is Usage.SCAFFOLD]
        lines += [f"    scaffold material {m.material_id}: {m.text}" for m in scaffolds]
    return lines


def review_packet(state: InquiryVersion, others: Sequence[InquiryVersion] = ()) -> str:
    """The packet of one version; `others` are the stored versions the shared-form warnings compare with."""
    content = state.content
    out = [
        f"Review packet: inquiry {state.inquiry_id} version {state.version} ({state.status.value})", f"Content hash: {state.content_hash}",
    ]
    origin = content.source.origin
    if origin is None:
        out.append("Provenance: none")
    else:
        out.append(
            f"Provenance: {origin.system} document {origin.document_id}, name {origin.name}, modified {origin.modified_at.isoformat()}, "
            f"essay hash {origin.content_hash}"
        )
    out.append(f"Licence: {content.source.licence} (provider {content.source.provider}); for minors: {content.for_minors}")
    failing = publication_gaps(content, state.inquiry_id, state.approvals, state.preapprovals)
    out += ["", f"Problems that would block publication ({sum(len(found) for _, found in failing)}):"]
    out += [f"  {code}: " + ", ".join(str(problem) for problem in found) for code, found in failing] or ["  none"]
    warnings = shared_form_warnings(state, others)
    out += ["", f"Warnings (not a gate): forms shared with other published inquiries ({len(warnings)}):"]
    out += [f"  {warning}" for warning in warnings] or ["  none"]
    out += ["", f"Units ({len(content.units)}):"]
    for unit in content.units:
        author = state.author_of(unit.unit_id)
        via = f" via {author.draft_ref.route}" if author is not None and author.draft_ref else ""
        mark = "no author recorded" if author is None else author.authorship.value + via
        signers = _approvers(state, unit)
        approval = f"approved by {', '.join(signers)}" if signers else "NOT approved"
        out.append(f"  {unit.unit_id}  {unit.hash}  {mark}  {approval}")
        out += _unit_body(state, unit)
    drafted = [a.unit_id for a in state.authorship if a.authorship is Authorship.AI_DRAFTED]
    out += ["", f"AI-drafted units: {len(drafted)} of {len(content.units)}; each needs a person's approval before publication (CUR-D31)."]
    out += ["", "Pre-explanation texts beside the claims they must not give away:", *_beside_claims(state)]
    return "\n".join(out) + "\n"

