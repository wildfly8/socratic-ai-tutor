"""Hypothesis strategies of the curriculum evidence (specs/003-curriculum T102): inquiry contents of every shape, the defects of the catalogue,
evidence (approvals and verdicts) that is complete, short by one thing or random, authorship of both kinds, and the J-states and commands of
CUR-I2, CUR-I3 and CUR-P1. A state is drawn from J directly (data-model, invariants.md) and never reached by commands, so that every
command is tried from every kind of state; the oracles say what each command must do.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from hypothesis import strategies as st

from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.content import Authorship, DraftRef
from socratic_ai_tutor.curriculum.domain.course import (
    AddInquiry,
    AddPrerequisite,
    Course,
    MoveInquiry,
    RemoveInquiry,
    RemovePrerequisite,
)
from socratic_ai_tutor.curriculum.domain.course import Command as CourseCommand
from socratic_ai_tutor.curriculum.domain.inquiry import (
    Approval,
    Approve,
    Command,
    CreateDraft,
    Edit,
    Fork,
    InquiryContent,
    InquiryVersion,
    Preapproval,
    Preapprove,
    Publish,
    Reject,
    Retire,
    Status,
    Submit,
    UnitAuthor,
)
from tests.property.curriculum.builders import (
    INQUIRY_ID,
    NOW,
    REVIEWER,
    Defect,
    build_content,
    catalogue,
    evidence_defects,
    full_evidence,
)

DRAFT_REF = DraftRef("curriculum.draft", "config-1", "request-1")


@st.composite
def contents(draw: st.DrawFn, min_claims: int = 1, max_claims: int = 4) -> InquiryContent:
    """A content that satisfies every check of publication: one to four claims taught in any order, with or without the assessment questions
    and the materials, for adults or for minors, with or without prerequisites (on inquiries other than the two the tests publish under)."""
    claims = draw(st.integers(min_claims, max_claims))
    order = draw(st.permutations(range(claims)))
    prerequisites = draw(st.lists(st.sampled_from(["inquiry-3", "inquiry-4", "inquiry-5"]), max_size=2, unique=True))
    return build_content(claims, order=order, minors=draw(st.booleans()), extras=draw(st.booleans()), prerequisites=prerequisites)


@dataclass(frozen=True)
class Scenario:
    """A content, the defect that was made on it (None for a content that publishes) and the content after the defect."""

    base: InquiryContent
    defect: Defect | None
    content: InquiryContent


@st.composite
def scenarios(draw: st.DrawFn, defective: bool | None = None) -> Scenario:
    """`defective`: True for a content with one defect, False for a clean one, None for either (a third of the draws are clean)."""
    base = draw(contents())
    broken = draw(st.booleans()) if defective is None else defective
    if not broken:
        return Scenario(base, None, base)
    defect = draw(st.sampled_from(catalogue(base)))
    return Scenario(base, defect, defect.apply(base))


@st.composite
def authorships(draw: st.DrawFn, content: InquiryContent) -> tuple[UnitAuthor, ...]:
    """The authorship of every unit of `content`: each unit written by the drafting step or by a person."""
    drafted = draw(st.lists(st.booleans(), min_size=len(content.units), max_size=len(content.units)))
    return tuple(
        UnitAuthor(unit.unit_id, Authorship.AI_DRAFTED, DRAFT_REF) if ai else UnitAuthor(unit.unit_id, Authorship.PERSON)
        for unit, ai in zip(content.units, drafted, strict=True)
    )


def stale_approval(unit_id: str, number: int = 0) -> Approval:
    """An approval of a unit at a hash that is not its current one: the approval of an earlier text of the unit."""
    return Approval(unit_id, "sha256:" + sha256_hex(f"an earlier text of {unit_id} {number}"), REVIEWER, NOW)


@st.composite
def evidence(draw: st.DrawFn, content: InquiryContent, kind: str | None = None) -> tuple[frozenset[Approval], frozenset[Preapproval]]:
    """Approvals and verdicts for `content`: `full`, short by one thing (`defect`) or a random subset with stale approvals mixed in."""
    which = draw(st.sampled_from(["full", "defect", "subset"])) if kind is None else kind
    approvals, verdicts = full_evidence(content)
    if which == "full":
        return approvals, verdicts
    if which == "defect":
        return draw(st.sampled_from(list(evidence_defects(content).values())))
    ordered_approvals, ordered_verdicts = sorted(approvals, key=lambda a: a.unit_id), sorted(verdicts, key=lambda v: v.text_hash)
    keep_approvals = draw(st.lists(st.booleans(), min_size=len(ordered_approvals), max_size=len(ordered_approvals)))
    keep_verdicts = draw(st.lists(st.booleans(), min_size=len(ordered_verdicts), max_size=len(ordered_verdicts)))
    stale = draw(st.lists(st.sampled_from([unit.unit_id for unit in content.units]), max_size=3))
    chosen = frozenset(a for a, keep in zip(ordered_approvals, keep_approvals, strict=True) if keep)
    return (chosen | {stale_approval(unit_id, number) for number, unit_id in enumerate(stale)},
            frozenset(v for v, keep in zip(ordered_verdicts, keep_verdicts, strict=True) if keep))


@st.composite
def j2_states(draw: st.DrawFn, statuses: tuple[Status, ...] = tuple(Status), version: int = 1) -> InquiryVersion:
    """A version of CUR-I2's J in any of `statuses`: a draft holds any content and any evidence; a version in review the hash it was submitted
    with; a published or retired one a content that publishes with all its evidence and the hash it was published with."""
    status = draw(st.sampled_from(statuses))
    frozen = status in (Status.PUBLISHED, Status.RETIRED)
    scenario = draw(scenarios(defective=False if frozen else None))
    content = scenario.content
    approvals, verdicts = draw(evidence(content, "full" if frozen else None))
    authorship = draw(authorships(content))
    return InquiryVersion(
        INQUIRY_ID, version, status, content, authorship,
        submitted_hash=None if status is Status.DRAFT else content.hash,
        published_hash=content.hash if frozen else None,
        published_at=NOW if frozen else None,
        approvals=approvals, preapprovals=verdicts,
    )


def titled(content: InquiryContent, title: str) -> InquiryContent:
    return replace(content, title=title)


@st.composite
def commands(draw: st.DrawFn, state: InquiryVersion) -> Command:
    """Any command, valid or not, for `state`: an edit to a content of any shape, an approval at the current or a stale hash (or of a unit
    the version does not have), a verdict for a text of the version or for another, and every other command."""
    unit_ids = [unit.unit_id for unit in state.content.units]
    kind = draw(st.sampled_from(["edit", "edit_small", "approve", "approve_stale", "approve_unknown", "preapprove", "preapprove_other",
                                 "submit", "reject", "publish", "retire", "fork", "create"]))
    if kind == "edit":
        return Edit(draw(scenarios()).content)
    if kind == "edit_small":
        return Edit(titled(state.content, draw(st.sampled_from(["Another title", state.content.title]))))
    if kind in ("approve", "approve_stale", "approve_unknown"):
        unit = draw(st.sampled_from(state.content.units))
        if kind == "approve":
            return Approve(Approval(unit.unit_id, unit.hash, REVIEWER, NOW))
        if kind == "approve_stale":
            return Approve(stale_approval(unit.unit_id, 1))
        return Approve(Approval("no-such-unit", unit.hash, REVIEWER, NOW))
    if kind in ("preapprove", "preapprove_other"):
        text = draw(st.sampled_from([item.text for item in state.content.text_items])) if kind == "preapprove" else "a text this version does not hold"
        digest = sha256_hex(text)
        return Preapprove(Preapproval(digest, f"verdict-{digest[:16]}"))
    if kind == "submit":
        return Submit()
    if kind == "reject":
        return Reject()
    if kind == "publish":
        return Publish(NOW)
    if kind == "retire":
        return Retire()
    if kind == "fork":
        return Fork(draw(st.integers(max(1, state.version - 1), state.version + 2)))
    assert unit_ids
    return CreateDraft(state.inquiry_id, state.version, state.content)


# --- CUR-I1: courses and their commands ------------------------------------------------------------------------------------------------

POOL = tuple(f"inquiry-{number}" for number in range(1, 7))  # the inquiries a course may name; six keeps cycles and reorderings likely


@st.composite
def j1_courses(draw: st.DrawFn) -> Course:
    """A course of J: some of the pool in any order, with any set of edges that point forward (a random DAG consistent with the order)."""
    members = draw(st.lists(st.sampled_from(POOL), unique=True, max_size=len(POOL)))
    forward = [(members[a], members[b]) for a in range(len(members)) for b in range(a + 1, len(members))]
    edges = draw(st.lists(st.sampled_from(forward), unique=True)) if forward else []
    return Course("course-1", tuple(members), frozenset(edges))


@st.composite
def course_commands(draw: st.DrawFn, course: Course) -> CourseCommand:
    """Any command for `course`, valid or not: a position that is inside, at an end or outside the course, an inquiry that is a member or not, an
    edge that exists, would close a cycle, points backward or names a stranger."""
    kind = draw(st.sampled_from(["add", "remove", "move", "edge", "unedge", "edge_new", "unedge_existing"]))
    inquiry = st.sampled_from(POOL)
    position = st.integers(-1, len(course.members) + 1)
    if kind == "add":
        return AddInquiry(draw(inquiry), draw(position))
    if kind == "remove":
        return RemoveInquiry(draw(inquiry))
    if kind == "move":
        return MoveInquiry(draw(inquiry), draw(position))
    if kind == "unedge_existing" and course.prerequisites:
        return RemovePrerequisite(*draw(st.sampled_from(sorted(course.prerequisites))))
    if kind == "edge_new" and len(course.members) >= 2:  # between two members, forward or backward, reaching or not
        first, then = draw(st.sampled_from(course.members)), draw(st.sampled_from(course.members))
        return AddPrerequisite(first, then)
    if kind == "unedge":
        return RemovePrerequisite(draw(inquiry), draw(inquiry))
    return AddPrerequisite(draw(inquiry), draw(inquiry))
