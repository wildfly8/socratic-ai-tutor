"""Independent oracles of the curriculum evidence (specs/003-curriculum T102): `Complete`, `LeakFree`, `Readable`, `Licensed`, `Approved`,
`forbidden`, the units and retrieval, each read literally from data-model.md and invariants.md and written without calling the code they
check (no `text_items`, `units`, `f_pre`, `states`, `completeness`, `leak_gaps` or `RetrievalService`).

The matcher is the oracle's own: the invented texts are plain ASCII, so a form is stated by a text when its words occur as consecutive words
of the text, case ignored, and not wholly inside an allow-pattern's occurrence. The one thing the oracles borrow is a unit's hash (from
`InquiryContent.units`), because what makes two hashes equal is the canonical serialization, which has its own unit tests.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import timedelta

from socratic_ai_tutor.curriculum.domain.content import ALLOWED_USAGES, Authorship, Format, Usage
from socratic_ai_tutor.curriculum.domain.inquiry import (
    Approval,
    AssessmentQuestion,
    InquiryContent,
    InquiryVersion,
    Preapproval,
    Status,
    TeachingQuestion,
    UnitAuthor,
)
from socratic_ai_tutor.shared.lexicon import TermSpec

_WORDS = re.compile(r"[a-z0-9]+")
FIRST_FAILURE_ORDER = ("incomplete", "leak", "unreadable", "unlicensed", "unapproved")


# --- the oracle's own matcher --------------------------------------------------------------------------------------------------


def words(text: str) -> list[str]:
    return _WORDS.findall(text.lower())


def _occurrences(text: list[str], phrase: list[str]) -> list[tuple[int, int]]:
    return [(i, i + len(phrase)) for i in range(len(text) - len(phrase) + 1) if text[i:i + len(phrase)] == phrase] if phrase else []


def oracle_states(text: str, spec: TermSpec) -> bool:
    """Whether `text` states one of `spec`'s forms as whole words outside every occurrence of its allow-patterns."""
    tokens = words(text)
    allowed = [span for pattern in spec.allow_patterns for span in _occurrences(tokens, words(pattern))]
    for form in spec.forms:
        for start, end in _occurrences(tokens, words(form)):
            if not any(a <= start and end <= b for a, b in allowed):
                return True
    return False


# --- the units and the texts of a content, listed from the spec --------------------------------------------------------------


@dataclass(frozen=True)
class Said:
    """A text with what it may not state and the limits it must meet."""

    text: str
    forbidden: frozenset[TermSpec]
    readability: str | None  # spoken, explanation or None
    spoken: bool  # needs `005`'s verdict


def _first_positions(content: InquiryContent) -> dict[str, int]:
    first: dict[str, int] = {}
    position = 0
    for question in content.questions:
        if isinstance(question, TeachingQuestion):
            position += 1
            first.setdefault(question.claim_id, position)
    return first


def _terms(content: InquiryContent, claims: Iterable[str]) -> frozenset[TermSpec]:
    wanted = set(claims)
    return frozenset(spec for claim in content.claims if claim.claim_id in wanted for spec in claim.concealed)


def oracle_texts(content: InquiryContent) -> dict[str, Said]:
    """Every text of `content` by its id, with the terms it must not state (data-model §5): a pre-explanation text of the question at position
    `k` (the question, L1 to L4, the redirect, a scaffold material) none of a claim whose first question is at `k` or later; an explanation or
    acknowledgement (and an explanation material) none of a claim whose first question is later than `k`; a generic text (the title and the
    fallbacks but the summary) none of any claim that has a question; an assessment question none of its own claim's terms; an option none; a
    misconception's probe and challenge what is still concealed at its claim's first question; the summary fallback none."""
    first = _first_positions(content)
    everything: dict[str, Said] = {"title": Said(content.title, _terms(content, first), "spoken", True)}
    for name, text in (("frame", content.fallbacks.frame), ("probe", content.fallbacks.probe), ("summarise", content.fallbacks.summarise),
                       ("wrap_up", content.fallbacks.wrap_up), ("re_engage", content.fallbacks.re_engage)):
        everything[f"fallback.{name}"] = (
            Said(text, frozenset(), "explanation", True) if name == "summarise" else Said(text, _terms(content, first), "spoken", True))
    position = 0
    position_of: dict[str, int] = {}
    for question in content.questions:
        if isinstance(question, TeachingQuestion):
            position += 1
            position_of[question.question_id] = position
            before = _terms(content, (c for c, at in first.items() if at >= position))
            after = _terms(content, (c for c, at in first.items() if at > position))
            for part, text, forbidden, limit in (
                ("text", question.text, before, "spoken"), ("l1", question.l1, before, "spoken"), ("l2", question.l2, before, "spoken"),
                ("l3", question.l3, before, "spoken"), ("l4", question.l4, before, "spoken"), ("redirect", question.redirect, before, "spoken"),
                ("explanation", question.explanation, after, "explanation"), ("acknowledge", question.acknowledge, after, "spoken"),
            ):
                everything[f"{question.question_id}.{part}"] = Said(text, forbidden, limit, True)
        else:
            everything[f"{question.question_id}.text"] = Said(question.text, _terms(content, [question.claim_id]), "spoken", True)
            for option in question.options:
                everything[f"{question.question_id}.option.{option.option_id}"] = Said(option.text, frozenset(), "spoken", True)
    for claim in content.claims:
        at = first.get(claim.claim_id)
        hidden = frozenset() if at is None else _terms(content, (c for c, other in first.items() if other >= at))
        for misconception in claim.misconceptions:
            for part, text in (("probe", misconception.probe), ("challenge", misconception.challenge)):
                everything[f"misconception.{claim.claim_id}.{misconception.misconception_id}.{part}"] = Said(text, hidden, "spoken", True)
    for material in content.materials:
        at = position_of.get(material.question_id)
        if at is None:
            forbidden = frozenset()
        elif material.usage is Usage.SCAFFOLD:
            forbidden = _terms(content, (c for c, other in first.items() if other >= at))
        else:
            forbidden = _terms(content, (c for c, other in first.items() if other > at))
        everything[f"material.{material.material_id}"] = Said(material.text, forbidden, None, False)
    return everything


def oracle_unit_ids(content: InquiryContent) -> set[str]:
    """The ids of the units a reviewer approves (data-model §4), from the content's structure."""
    ids = {"title", "structure"} | {f"fallback.{name}" for name in ("frame", "probe", "summarise", "wrap_up", "re_engage")}
    ids |= {f"concept.{concept.concept_id}" for concept in content.concepts}
    for claim in content.claims:
        ids.add(f"claim.{claim.claim_id}")
        ids |= {f"misconception.{claim.claim_id}.{m.misconception_id}" for m in claim.misconceptions}
    for question in content.questions:
        if isinstance(question, TeachingQuestion):
            ids |= {f"{question.question_id}.{part}" for part in ("text", "l1", "l2", "l3", "l4", "explanation", "acknowledge", "redirect")}
        else:
            ids.add(f"{question.question_id}.text")
            ids |= {f"{question.question_id}.option.{option.option_id}" for option in question.options}
    ids |= {f"material.{material.material_id}" for material in content.materials}
    return ids


# --- the predicates of publication ---------------------------------------------------------------------------------------------


def _all_ids_unique(values: Iterable[str]) -> bool:
    listed = list(values)
    return len(listed) == len(set(listed))


def oracle_complete(content: InquiryContent, inquiry_id: str) -> bool:
    """`Complete` (data-model §3, WF1 to WF12)."""
    claims = {claim.claim_id: claim for claim in content.claims}
    concepts = {concept.concept_id for concept in content.concepts}
    teaching = [q for q in content.questions if isinstance(q, TeachingQuestion)]
    # WF1: ids are unique in their kind and every reference resolves
    if not _all_ids_unique(c.concept_id for c in content.concepts) or len(claims) != len(content.claims):
        return False
    if not _all_ids_unique(q.question_id for q in content.questions):
        return False
    if not _all_ids_unique(m.material_id for m in content.materials):
        return False
    for claim in content.claims:
        if not (_all_ids_unique(e.element_id for e in claim.rubric) and _all_ids_unique(m.misconception_id for m in claim.misconceptions)):
            return False
        if any(concept not in concepts for concept in claim.concepts):
            return False
    if any(q.claim_id not in claims for q in content.questions) or any(m.question_id not in {q.question_id for q in teaching} for m in content.materials):
        return False
    for question in content.questions:
        if isinstance(question, AssessmentQuestion) and not _all_ids_unique(o.option_id for o in question.options):
            return False
    # WF2: concepts, claims and teaching questions exist; a concept is borne by a claim and a claim bears a concept
    if not (content.concepts and content.claims and teaching):
        return False
    if any(not claim.concepts for claim in content.claims) or any(not any(c.concept_id in claim.concepts for claim in content.claims) for c in content.concepts):
        return False
    # WF3, WF4, WF6: a rubric whose forms are concealed, forms no other claim conceals, misconceptions with a trigger
    for claim in content.claims:
        if not claim.rubric or not claim.concealed:
            return False
        for element in claim.rubric:
            if not element.accepts:
                return False
            if any(not any(oracle_states(form, concealed) for concealed in claim.concealed) for spec in element.accepts for form in spec.forms):
                return False
        if any(m.trigger is None for m in claim.misconceptions):
            return False
        for other in content.claims:
            if other is not claim and any(oracle_states(form, theirs) for spec in claim.concealed for form in spec.forms for theirs in other.concealed):
                return False
    # WF5: every claim has a teaching question; a choice question has options of which exactly one is correct, an explain question none
    if any(claim.claim_id not in {q.claim_id for q in teaching} for claim in content.claims):
        return False
    for question in content.questions:
        if isinstance(question, AssessmentQuestion):
            if question.format is Format.EXPLAIN and question.options:
                return False
            if question.format is Format.CHOICE and (len(question.options) < 2 or sum(1 for o in question.options if o.correct) != 1):
                return False
    # WF9: prerequisites are other inquiries, each named once
    if inquiry_id in content.prerequisites or not _all_ids_unique(content.prerequisites):
        return False
    # WF8, WF12: every text is present and not too long; the prose of claims, rubric elements, misconceptions and concepts too
    for said in oracle_texts(content).values():
        if not said.text.strip() or len(said.text) > (4000 if said.readability is None else 2000):
            return False
    prose = [c.statement for c in content.claims] + [e.description for c in content.claims for e in c.rubric]
    prose += [m.description for c in content.claims for m in c.misconceptions]
    if any(not text.strip() or len(text) > 2000 for text in prose) or len(content.title) > 120:
        return False
    if any(not c.label.strip() or len(c.label) > 80 for c in content.concepts):
        return False
    # WF10, WF11: the provenance is well formed, `for_minors` is present
    origin = content.source.origin
    if origin is None or origin.system != "onto-kb" or not origin.document_id.strip() or not origin.name.strip():
        return False
    if origin.modified_at.utcoffset() != timedelta(0) or re.fullmatch(r"sha256:[0-9a-f]{64}", origin.content_hash) is None:
        return False
    return content.for_minors is not None


def oracle_leak_free(content: InquiryContent) -> bool:
    return not any(oracle_states(said.text, spec) for said in oracle_texts(content).values() for spec in said.forbidden)


def oracle_leaks(content: InquiryContent) -> set[str]:
    """The ids of the texts that state a concealed term where it is still concealed."""
    return {text_id for text_id, said in oracle_texts(content).items() if any(oracle_states(said.text, spec) for spec in said.forbidden)}


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?])\s+", text.strip()) if re.search(r"\w", part)]


def oracle_readable(content: InquiryContent) -> bool:
    """`Readable` (CUR-D33): a spoken text has at most 3 sentences of at most 25 words, an explanation at most 6 of at most 30."""
    limits = {"spoken": (3, 25), "explanation": (6, 30)}
    for said in oracle_texts(content).values():
        if said.readability is None:
            continue
        most_sentences, most_words = limits[said.readability]
        sentences = _sentences(said.text)
        if not 1 <= len(sentences) <= most_sentences or any(len(sentence.split()) > most_words for sentence in sentences):
            return False
    return True


def oracle_licensed(content: InquiryContent) -> bool:
    """`Licensed(content, commercial)`: the one licence of the table is `in-house`."""
    return content.source.provider == "in-house" and content.source.licence == "in-house"


def oracle_approved(content: InquiryContent, approvals: Iterable[Approval], preapprovals: Iterable[Preapproval]) -> bool:
    """`Approved`: every unit has an approval at its current hash, and every spoken text a verdict for its own text hash."""
    from hashlib import sha256

    given = {(approval.unit_id, approval.hash) for approval in approvals}
    verdicts = {verdict.text_hash for verdict in preapprovals}
    if any((unit.unit_id, unit.hash) not in given for unit in content.units):
        return False
    return all(sha256(said.text.encode("utf-8")).hexdigest() in verdicts for said in oracle_texts(content).values() if said.spoken)


def oracle_first_failure(
    content: InquiryContent, inquiry_id: str, approvals: Iterable[Approval], preapprovals: Iterable[Preapproval],
) -> str | None:
    """The first predicate of `Publish` that fails, in the spec's order, or None when the content is publishable."""
    checks = (
        ("incomplete", oracle_complete(content, inquiry_id)), ("leak", oracle_leak_free(content)), ("unreadable", oracle_readable(content)),
        ("unlicensed", oracle_licensed(content)), ("unapproved", oracle_approved(content, approvals, preapprovals)),
    )
    return next((name for name, holds in checks if not holds), None)


# --- CUR-I2 and CUR-I3 as properties of a state ----------------------------------------------------------------------------------


def j2(state: InquiryVersion) -> bool:
    """J of CUR-I2 for a version: P (a published or retired version satisfies the five predicates), S2 (a version in review or frozen has
    the hash it was submitted with), S1 and S4 hold by construction of the types."""
    frozen = state.status in (Status.PUBLISHED, Status.RETIRED)
    if frozen and oracle_first_failure(state.content, state.inquiry_id, state.approvals, state.preapprovals) is not None:
        return False
    return state.status is Status.DRAFT or state.submitted_hash == state.content.hash


def j3(state: InquiryVersion) -> bool:
    """P of CUR-I3: a published or retired version's content has the hash it was published with."""
    return state.status not in (Status.PUBLISHED, Status.RETIRED) or state.content.hash == state.published_hash


# --- CUR-P1 ----------------------------------------------------------------------------------------------------------------------


def expected_retrieval(state: InquiryVersion | None, content_hash: str, question_id: str, k: int, phase: str) -> list[str]:
    """The ids of the materials a retrieval must return, computed from the pinned version alone: those of its content attached to the
    question whose usage the phase allows, scaffold before explanation, in the inquiry's order, at most `k`; none for a pin that names no
    published or retired version, or one whose hash is not that version's."""
    if state is None or state.status not in (Status.PUBLISHED, Status.RETIRED) or state.published_hash != content_hash:
        return []
    allowed = ALLOWED_USAGES[phase]
    chosen: list[str] = []
    for usage in allowed:
        chosen += [m.material_id for m in state.content.materials if m.question_id == question_id and m.usage is usage]
    return chosen[: max(k, 0)]


def expected_rows(state: InquiryVersion) -> set[tuple[str, Usage]]:
    """The index rows a publication must write for a version: its materials and its assessment questions, by the unit and the usage."""
    rows = {(f"material.{m.material_id}", m.usage) for m in state.content.materials}
    rows |= {(f"{q.question_id}.text", Usage.ASSESSMENT) for q in state.content.questions if isinstance(q, AssessmentQuestion)}
    return rows


def approved_units(state: InquiryVersion) -> set[str]:
    """The units of a version that have an approval at their current hash."""
    given = {(a.unit_id, a.hash) for a in state.approvals}
    return {unit.unit_id for unit in state.content.units if (unit.unit_id, unit.hash) in given}


# --- CUR-I1: a plain model of the course ---------------------------------------------------------------------------------------------


def closure(edges: Iterable[tuple[str, str]]) -> set[tuple[str, str]]:
    """The transitive closure of a relation, by composing it with itself until nothing new appears (the code walks the edges instead)."""
    reached = set(edges)
    while True:
        grown = reached | {(a, d) for a, b in reached for c, d in reached if b == c}
        if grown == reached:
            return reached
        reached = grown


def i1_p(members: Iterable[str], edges: Iterable[tuple[str, str]]) -> bool:
    """P of CUR-I1: `pre` is acyclic, and every edge joins two members of the course and climbs a position strictly."""
    listed, pairs = list(members), set(edges)
    position = {member: index for index, member in enumerate(listed)}
    acyclic = not any(a == b for a, b in closure(pairs))
    forward = all(a in position and b in position and position[a] < position[b] for a, b in pairs)
    return acyclic and forward and len(position) == len(listed)


def model_step(members: list[str], edges: set[tuple[str, str]], command: object) -> tuple[str, str] | tuple[str, list[str], set[tuple[str, str]]]:
    """What a course command must do, from the spec of the guards and nothing else: `("refused", code)` or `("ok", members, edges)`. A command that
    changes nothing is `("ok", members, edges)` with both unchanged. The guards are tried in the order the contract lists them."""
    from socratic_ai_tutor.curriculum.domain import course as c

    if isinstance(command, c.AddInquiry):
        if command.inquiry_id in members:
            return "refused", "inquiry_exists"
        if not 0 <= command.at <= len(members):
            return "refused", "bad_position"
        return "ok", [*members[: command.at], command.inquiry_id, *members[command.at:]], edges
    if isinstance(command, c.RemoveInquiry):
        if command.inquiry_id not in members:
            return "refused", "unknown_inquiry"
        if any(command.inquiry_id in edge for edge in edges):
            return "refused", "has_edges"
        return "ok", [m for m in members if m != command.inquiry_id], edges
    if isinstance(command, c.MoveInquiry):
        if command.inquiry_id not in members:
            return "refused", "unknown_inquiry"
        if not 0 <= command.at < len(members):
            return "refused", "bad_position"
        if members.index(command.inquiry_id) == command.at:
            return "ok", members, edges
        rest = [m for m in members if m != command.inquiry_id]
        moved = [*rest[: command.at], command.inquiry_id, *rest[command.at:]]
        if not i1_p(moved, edges):
            return "refused", "order"
        return "ok", moved, edges
    if isinstance(command, c.AddPrerequisite):
        first, then = command.first, command.then
        if first not in members or then not in members:
            return "refused", "unknown_inquiry"
        if (first, then) in edges:
            return "ok", members, edges
        if first == then or (then, first) in closure(edges):
            return "refused", "cycle"
        if not members.index(first) < members.index(then):
            return "refused", "order"
        return "ok", members, edges | {(first, then)}
    assert isinstance(command, c.RemovePrerequisite)
    return "ok", members, edges - {(command.first, command.then)}


# --- CUR-I2 and CUR-I3: what each command must do to an inquiry version, from the spec ---------------------------------------------------------


def expected_authors(state: InquiryVersion, content: InquiryContent, stated_authors: tuple[UnitAuthor, ...] | None) -> tuple[UnitAuthor, ...]:
    """Who wrote each unit after an edit (CUR-D31): the author the command states; else the earlier author when the unit is unchanged; else a person."""
    stated = {author.unit_id: author for author in stated_authors or ()}
    kept = {author.unit_id: author for author in state.authorship}
    before = {unit.unit_id: unit.hash for unit in state.content.units}
    chosen = {}
    for unit in content.units:
        if unit.unit_id in stated:
            chosen[unit.unit_id] = stated[unit.unit_id]
        elif before.get(unit.unit_id) == unit.hash and unit.unit_id in kept:
            chosen[unit.unit_id] = kept[unit.unit_id]
        else:
            chosen[unit.unit_id] = UnitAuthor(unit.unit_id, Authorship.PERSON)
    return tuple(chosen[unit_id] for unit_id in sorted(chosen))


def expected_step(state: InquiryVersion, command: object) -> str | InquiryVersion:
    """What `command` must do to the version `state` (which exists): the code of the refusal, or the next state, written out field by field from
    the commands of invariants.md. `Fork` leaves the source as it is (the new draft is another version)."""
    from socratic_ai_tutor.curriculum.domain import inquiry as q

    opened = state.status in (Status.DRAFT, Status.IN_REVIEW)
    frozen = state.status in (Status.PUBLISHED, Status.RETIRED)
    if isinstance(command, q.CreateDraft):
        return "exists"
    if isinstance(command, q.Edit):
        if state.status is not Status.DRAFT:
            return "not_draft"
        return replace(state, content=command.content, authorship=expected_authors(state, command.content, command.authorship))
    if isinstance(command, q.Approve):
        if not opened:
            return "not_open"
        current = {unit.unit_id: unit.hash for unit in state.content.units}
        if command.approval.unit_id not in current:
            return "unknown_unit"
        if current[command.approval.unit_id] != command.approval.hash:
            return "stale_hash"
        return replace(state, approvals=state.approvals | {command.approval})
    if isinstance(command, q.Preapprove):
        return replace(state, preapprovals=state.preapprovals | {command.preapproval}) if opened else "not_open"
    if isinstance(command, q.Submit):
        return replace(state, status=Status.IN_REVIEW, submitted_hash=state.content.hash) if state.status is Status.DRAFT else "not_draft"
    if isinstance(command, q.Reject):
        return replace(state, status=Status.DRAFT, submitted_hash=None) if state.status is Status.IN_REVIEW else "not_in_review"
    if isinstance(command, q.Publish):
        if state.status is not Status.IN_REVIEW:
            return "not_in_review"
        failure = oracle_first_failure(state.content, state.inquiry_id, state.approvals, state.preapprovals)
        if failure is not None:
            return failure
        return replace(state, status=Status.PUBLISHED, published_hash=state.content.hash, published_at=command.at)
    if isinstance(command, q.Retire):
        return replace(state, status=Status.RETIRED) if state.status is Status.PUBLISHED else "not_published"
    assert isinstance(command, q.Fork)
    return state if frozen and command.new_version > state.version else "cannot_fork"
