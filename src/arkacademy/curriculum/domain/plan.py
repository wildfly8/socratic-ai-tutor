"""`LessonPlan`: a plan version's content, the checks that publication runs, and its lifecycle (specs/003-curriculum).

Invariants: CUR-I2 (published means complete, leak-free, readable, licensed and approved for the exact content), CUR-I3
(published content never changes) and, with `index_rows`, CUR-P1. The aggregate follows the constitution's domain rules:
`decide(state, command)` returns events or a `Rejection`, `evolve(state, event)` returns the next state, both pure.

Approvals are keyed by content hash (S1): an educator's approval of a text counts for exactly that text, so a text edited
after its approval needs a new one. Approvals and pre-approvals are only ever added (A3).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import Enum
from functools import cached_property

from arkacademy.shared.ids import require_id
from arkacademy.shared.lexicon import leaks, normalize
from arkacademy.shared.result import Rejection

from .canonical import content_hash
from .content import (
    GRADED,
    RESOLVING,
    AgeBand,
    Asset,
    AssetKind,
    Language,
    PlanParams,
    StepKind,
    Usage,
    as_pairs,
    session_moves,
    step_moves,
)
from .group import GroupPlanContent, group_completeness
from .group_published import Problem
from .item import ItemRef, ItemVersion
from .licence import COMMERCIAL, admits
from .readability import readable

MAX_NEW_WORDS = 3
_HASH = re.compile(r"[0-9a-f]{64}")


# --- content -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class L1Lines:
    """Approved Korean lines of a graded step, quoted verbatim by `001-tutoring` when `l1_support` is `hints` (CUR-D10)."""

    instruction: str | None = None
    meaning_cue: str | None = None
    reexplain: str | None = None

    def __post_init__(self) -> None:
        for _, asset_id in self.slots():
            require_id(asset_id, "an asset id")

    def slots(self) -> tuple[tuple[str, str], ...]:
        named = (("instruction", self.instruction), ("meaning_cue", self.meaning_cue), ("reexplain", self.reexplain))
        return tuple((name, asset_id) for name, asset_id in named if asset_id is not None)


@dataclass(frozen=True)
class Step:
    """One step of the plan. `item` is the word of a graded step or of a story that conceals it; `attached` are the assets
    retrieval may return for the step; `fallbacks` map each move the step can produce to a text asset (FR-CUR-2)."""

    kind: StepKind
    item: ItemRef | None = None
    attached: tuple[str, ...] = ()
    fallbacks: tuple[tuple[str, str], ...] = ()
    l1: L1Lines | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, StepKind):
            raise ValueError("a step has a kind")
        if self.item is not None and not isinstance(self.item, ItemRef):
            raise ValueError("a step's item is an ItemRef")
        if self.l1 is not None and not isinstance(self.l1, L1Lines):
            raise ValueError("a step's first-language lines are L1Lines")
        object.__setattr__(self, "attached", tuple(self.attached))
        for asset_id in self.attached:
            require_id(asset_id, "an asset id")
        object.__setattr__(self, "fallbacks", as_pairs(self.fallbacks, "fallbacks"))


@dataclass(frozen=True)
class PlanContent:
    """Everything a plan version says; its hash is what approvals, pins and the retrieval index are keyed by."""

    steps: tuple[Step, ...]
    items: tuple[ItemVersion, ...]
    assets: tuple[Asset, ...]
    session_fallbacks: tuple[tuple[str, str], ...]
    age_band: AgeBand
    level: str
    params: PlanParams = field(default_factory=PlanParams)

    def __post_init__(self) -> None:
        for name in ("steps", "items", "assets"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not all(isinstance(step, Step) for step in self.steps) or not all(isinstance(i, ItemVersion) for i in self.items):
            raise ValueError("a plan has steps and items")
        if not all(isinstance(asset, Asset) for asset in self.assets):
            raise ValueError("a plan has assets")
        if len({asset.asset_id for asset in self.assets}) != len(self.assets):
            raise ValueError("asset ids are unique within a plan")
        if len({item.ref for item in self.items}) != len(self.items):
            raise ValueError("item references are unique within a plan")
        if not isinstance(self.age_band, AgeBand) or not isinstance(self.params, PlanParams):
            raise ValueError("a plan has an age band and parameters")
        if not isinstance(self.level, str) or not self.level.strip():
            raise ValueError("a level is a name")
        object.__setattr__(self, "session_fallbacks", as_pairs(self.session_fallbacks, "session fallbacks"))

    @cached_property
    def hash(self) -> str:
        return content_hash(self)

    @cached_property
    def _assets_by_id(self) -> dict[str, Asset]:
        return {asset.asset_id: asset for asset in self.assets}

    @cached_property
    def _items_by_ref(self) -> dict[ItemRef, ItemVersion]:
        return {item.ref: item for item in self.items}

    def asset(self, asset_id: str) -> Asset | None:
        return self._assets_by_id.get(asset_id)

    def item(self, ref: ItemRef) -> ItemVersion | None:
        return self._items_by_ref.get(ref)


# --- what is concealed where (001 data-model.md, section 6, computed along the plan as in WF5) -------------------------


def _hidden(content: PlanContent, index: int, resolved: bool) -> tuple[ItemRef, ...]:
    """The words concealed at step `index`: the items whose `Elicit` is still to come, and a graded step's own word unless
    the move being written has resolved its question."""
    step = content.steps[index]
    hidden = {
        other.item for position, other in enumerate(content.steps)
        if other.kind is StepKind.ELICIT and other.item is not None and position > index
    }
    if step.kind in GRADED and not resolved and step.item is not None:
        hidden.add(step.item)
    return tuple(sorted(hidden))


def forbidden(content: PlanContent, index: int, move: str) -> tuple[ItemRef, ...]:
    """The words a text for `move` at step `index` must not say: words whose `Elicit` has not come yet, and the graded
    step's own word until the move that resolves it (`confirm`, `reveal`, and the `acknowledge` after the echo)."""
    return _hidden(content, index, move in RESOLVING)


def concealed(content: PlanContent, index: int) -> tuple[ItemRef, ...]:
    """The words concealed at a step (before any move that resolves its question): what the lesson must not say yet."""
    return _hidden(content, index, False)


def _says(content: PlanContent, text: str, refs: tuple[ItemRef, ...]) -> bool:
    return any(leaks(text, item.leak_spec) for ref in refs if (item := content.item(ref)) is not None)


# --- Complete (FR-CUR-2, FR-CUR-3) ---------------------------------------------------------------------------------------


def _structure(content: PlanContent) -> list[Problem]:
    found: list[Problem] = []
    if not content.steps:
        found.append(Problem("no_steps", "plan"))
    elicit_at: dict[ItemRef, list[int]] = {}
    for index, step in enumerate(content.steps):
        if step.kind in GRADED and step.item is None:
            found.append(Problem("no_item", f"step {index}"))
        if step.kind in (StepKind.ASK_OPEN, StepKind.RECAP) and step.item is not None:
            found.append(Problem("unexpected_item", f"step {index}"))
        if step.item is not None and content.item(step.item) is None:
            found.append(Problem("unknown_item", f"step {index}"))
        if step.kind is StepKind.ELICIT and step.item is not None:
            elicit_at.setdefault(step.item, []).append(index)
    for ref, positions in elicit_at.items():
        if len(positions) > 1:
            found.append(Problem("two_elicits", ref.item_id))
    for index, step in enumerate(content.steps):
        first = elicit_at.get(step.item) if step.item is not None else None
        if first is None:
            continue
        if step.kind is StepKind.CHECK and index < first[0]:
            found.append(Problem("check_before_elicit", f"step {index}"))
        if step.kind is StepKind.NARRATE and index > first[0]:
            found.append(Problem("story_after_elicit", f"step {index}"))
    lexemes = [normalize(item.leak_spec.lexeme) for item in content.items]
    if len(set(lexemes)) != len(lexemes):
        found.append(Problem("shared_lexeme", "items"))
    if len(elicit_at) > MAX_NEW_WORDS:
        found.append(Problem("too_many_new_words", "plan"))
    return found


_Shape = tuple[AssetKind | None, Usage | None, Language | None]
_ANY: _Shape = (None, None, None)
_TEACHING_TEXT = (AssetKind.TEXT, Usage.TEACHING, Language.EN)


def _slots(content: PlanContent):  # -> Iterator[tuple[str, str, _Shape]]
    for index, step in enumerate(content.steps):
        for asset_id in step.attached:
            yield f"step {index} attached", asset_id, _ANY
        for move, asset_id in step.fallbacks:
            yield f"step {index} {move}", asset_id, _TEACHING_TEXT
        if step.l1 is not None:
            for slot, asset_id in step.l1.slots():
                yield f"step {index} {slot}", asset_id, (AssetKind.TEXT, Usage.TEACHING, Language.KO)
    for move, asset_id in content.session_fallbacks:
        yield f"session {move}", asset_id, _TEACHING_TEXT
    for item in content.items:
        name = item.item_id
        yield f"{name} explanation", item.explanation, _TEACHING_TEXT
        for role, ids in (("example", item.examples), ("story seed", item.story_seeds), ("hint seed", item.hint_seeds)):
            for asset_id in ids:
                yield f"{name} {role}", asset_id, _TEACHING_TEXT
        for move, asset_id in item.fallbacks:
            yield f"{name} {move}", asset_id, _TEACHING_TEXT
        if item.picture is not None:
            yield f"{name} picture", item.picture, (AssetKind.PICTURE, Usage.TEACHING, None)
        if item.assessment is not None:
            for asset_id in item.assessment.choices:
                yield f"{name} assessment picture", asset_id, (AssetKind.PICTURE, Usage.ASSESSMENT, None)
            if item.assessment.prompt is not None:
                yield f"{name} assessment prompt", item.assessment.prompt, (AssetKind.TEXT, Usage.ASSESSMENT, Language.EN)


def _references(content: PlanContent) -> list[Problem]:
    found: list[Problem] = []
    for where, asset_id, (kind, usage, language) in _slots(content):
        asset = content.asset(asset_id)
        if asset is None:
            found.append(Problem("unknown_asset", where))
        elif (
            (kind is not None and asset.kind is not kind)
            or (usage is not None and asset.usage is not usage)
            or (language is not None and asset.language is not language)
        ):
            found.append(Problem("wrong_asset", where))
    return found


def _text(content: PlanContent, asset_id: str) -> str | None:
    asset = content.asset(asset_id)
    return asset.content if asset is not None and asset.kind is AssetKind.TEXT else None


def _fallbacks(content: PlanContent) -> list[Problem]:
    found: list[Problem] = []
    for index, step in enumerate(content.steps):
        present = dict(step.fallbacks)
        for move in step_moves(step.kind, content.params):
            if move not in present:
                found.append(Problem("missing_fallback", f"step {index} {move}"))
        for move, asset_id in present.items():
            text = _text(content, asset_id)
            if text is not None and _says(content, text, forbidden(content, index, move)):
                found.append(Problem("leak", f"step {index} {move}"))
    everything = tuple(item.ref for item in content.items)
    present = dict(content.session_fallbacks)
    for move in session_moves():
        if move not in present:
            found.append(Problem("missing_fallback", f"session {move}"))
    for move, asset_id in present.items():
        text = _text(content, asset_id)
        if text is not None and _says(content, text, everything):
            found.append(Problem("leak", f"session {move}"))
    return found


def _first_language(content: PlanContent) -> list[Problem]:
    found: list[Problem] = []
    hints = content.params.l1_support == "hints"
    for index, step in enumerate(content.steps):
        if hints and step.kind in GRADED and (step.l1 is None or step.l1.meaning_cue is None or step.l1.reexplain is None):
            found.append(Problem("missing_l1", f"step {index}"))
        if not hints and step.l1 is not None:
            found.append(Problem("l1_without_support", f"step {index}"))
        if step.l1 is not None:
            for slot, asset_id in step.l1.slots():
                text = _text(content, asset_id)
                if text is not None and _says(content, text, concealed(content, index)):
                    found.append(Problem("leak", f"step {index} {slot}"))
    return found


def _items(content: PlanContent) -> list[Problem]:
    found: list[Problem] = []
    for item in content.items:
        name = item.item_id
        if not item.examples:
            found.append(Problem("missing_example", name))
        if not item.story_seeds:
            found.append(Problem("missing_story_seed", name))
        if len(item.hint_seeds) != 3:
            found.append(Problem("hint_seeds", name))
        if not item.age_band.contains(content.age_band):
            found.append(Problem("age_band", name))
        if item.word_set in ("A", "B") and item.assessment is None:
            found.append(Problem("no_assessment", name))
        present = dict(item.fallbacks)
        for move in step_moves(StepKind.CHECK, content.params):
            if move not in present:
                found.append(Problem("missing_fallback", f"{name} {move}"))
        for asset_id in (*item.story_seeds, *item.hint_seeds):
            text = _text(content, asset_id)
            if text is not None and leaks(text, item.leak_spec):
                found.append(Problem("leak", f"{name} seed"))
        for move, asset_id in present.items():
            text = _text(content, asset_id)
            if text is not None and move not in RESOLVING and leaks(text, item.leak_spec):
                found.append(Problem("leak", f"{name} {move}"))
    return found


def _texts(content: PlanContent) -> list[Problem]:
    return [Problem("unreadable", asset.asset_id) for asset in content.assets
            if asset.kind is AssetKind.TEXT and not readable(asset.content)]


def completeness(content: PlanContent | GroupPlanContent) -> list[Problem]:
    """`Complete(content)`: no problem is the answer that makes a plan complete, leak-free and readable. For a group plan (CUR-2026-12-02)
    it is `group_completeness`: well-formed, leak-free along its phases, no child named but through a slot, readable, with a guide."""
    if isinstance(content, GroupPlanContent):
        return group_completeness(content)
    return [*_structure(content), *_references(content), *_fallbacks(content), *_first_language(content),
            *_items(content), *_texts(content)]


# --- Approved (CUR-D2, CUR-D10) and Licensed (CUR-D9) ---------------------------------------------------------------------


@dataclass(frozen=True)
class Approval:
    """An educator's sign-off on one asset's content hash (or one item's lexical hash). Counts for that hash only."""

    asset_id: str
    content_hash: str
    educator_id: str
    at: datetime
    bilingual: bool = False  # the educator signed as a reader of Korean and English (CUR-D10)

    def __post_init__(self) -> None:
        require_id(self.asset_id, "an asset id")
        require_id(self.educator_id, "an educator id")
        if not isinstance(self.content_hash, str) or not _HASH.fullmatch(self.content_hash):
            raise ValueError("a content hash is 64 lower-case hexadecimal digits")
        if not isinstance(self.at, datetime) or self.at.utcoffset() != timedelta(0):
            raise ValueError("an approval has a UTC time")
        if not isinstance(self.bilingual, bool):
            raise ValueError("bilingual is a boolean")


@dataclass(frozen=True)
class Preapproval:
    """`005-safety`'s `Preapproved` verdict for one text hash (SAF-I1)."""

    text_hash: str
    verdict_ref: str

    def __post_init__(self) -> None:
        if not isinstance(self.text_hash, str) or not _HASH.fullmatch(self.text_hash):
            raise ValueError("a text hash is 64 lower-case hexadecimal digits")
        require_id(self.verdict_ref, "a verdict reference")


def approval_gaps(
    content: PlanContent | GroupPlanContent, approvals: frozenset[Approval], preapprovals: frozenset[Preapproval]
) -> list[Problem]:
    """`Approved(content)`: every asset's current hash has an approval, every text a pre-approval, every Korean text and
    every item's Korean data a bilingual educator's approval. A teacher's guide (usage `teacher`) is approved by an educator like any text
    and is never spoken, so it needs no pre-approval (CUR-D24)."""
    approved = {approval.content_hash for approval in approvals}
    bilingual = {approval.content_hash for approval in approvals if approval.bilingual}
    preapproved = {preapproval.text_hash for preapproval in preapprovals}
    found: list[Problem] = []
    for asset in content.assets:
        if asset.content_hash not in approved:
            found.append(Problem("unapproved", asset.asset_id))
        elif asset.language is Language.KO and asset.content_hash not in bilingual:
            found.append(Problem("not_bilingual", asset.asset_id))
        if asset.kind is AssetKind.TEXT and asset.usage is not Usage.TEACHER and asset.text_hash not in preapproved:
            found.append(Problem("not_preapproved", asset.asset_id))
    for item in content.items:
        if item.lexical_hash not in approved:
            found.append(Problem("unapproved", item.lexical_id))
        elif item.has_korean_data and item.lexical_hash not in bilingual:
            found.append(Problem("not_bilingual", item.lexical_id))
    return found


def licence_gaps(content: PlanContent | GroupPlanContent) -> list[Problem]:
    """`Licensed(content, commercial)`: every asset's licence admits this product's use (S4)."""
    return [Problem("unlicensed", asset.asset_id) for asset in content.assets
            if not admits(asset.source.licence, asset.source.agreement_ref, COMMERCIAL)]


def item_fingerprint(content: PlanContent | GroupPlanContent, item: ItemVersion) -> str:
    """Everything an item version says in a plan: the item and the exact assets it names. A version of an item that is
    published once must say the same in every plan version that includes it (FR-CUR-4: a correction is a new version)."""
    return content_hash([item, [(asset_id, content.asset(asset_id).content_hash if content.asset(asset_id) else None)
                                for asset_id in item.asset_ids()]])


# --- the retrieval index rows (CUR-P1, S1) --------------------------------------------------------------------------------


@dataclass(frozen=True)
class IndexRow:
    """One asset attached to one step of one frozen version, keyed by the version's identity and content hash."""

    plan_id: str
    version: int
    content_hash: str
    step: int
    asset: Asset


GUIDE_STEP = -1  # a group plan's teacher guide is indexed here so that the audit sees it, never so that it is returned


def index_rows(plan_id: str, version: int, frozen_hash: str, content: PlanContent | GroupPlanContent) -> tuple[IndexRow, ...]:
    """The rows of the assets attached to the steps of `content`, which must be the frozen content of the version being published (S1): all
    of its approved assets, whatever their usage; the query chooses by usage (S3). For a group plan the steps are its phases (the
    pictures an activity shows) and the teacher guide is indexed at `GUIDE_STEP` with usage `teacher`: the teaching query never returns
    it (CUR-P1)."""
    if isinstance(content, GroupPlanContent):
        rows = [IndexRow(plan_id, version, frozen_hash, index, asset) for index, phase in enumerate(content.phases)
                for asset_id in phase.attached if (asset := content.asset(asset_id)) is not None]
        if content.guide is not None:
            rows += [IndexRow(plan_id, version, frozen_hash, GUIDE_STEP, asset) for asset_id in content.guide.asset_ids()
                     if (asset := content.asset(asset_id)) is not None]
        return tuple(rows)
    return tuple(
        IndexRow(plan_id, version, frozen_hash, index, asset)
        for index, step in enumerate(content.steps)
        for asset_id in step.attached
        if (asset := content.asset(asset_id)) is not None
    )


# --- the aggregate -----------------------------------------------------------------------------------------------------


class Status(str, Enum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    PUBLISHED = "published"
    RETIRED = "retired"


@dataclass(frozen=True)
class PlanVersion:
    plan_id: str
    version: int
    status: Status
    content: PlanContent | GroupPlanContent
    submitted_hash: str | None = None
    published_hash: str | None = None
    approvals: frozenset[Approval] = frozenset()
    preapprovals: frozenset[Preapproval] = frozenset()

    def __post_init__(self) -> None:
        require_id(self.plan_id, "a plan id")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError("a version is a positive integer")

    @property
    def content_hash(self) -> str:
        return self.content.hash

    @property
    def lesson(self) -> PlanContent:
        """The content of a lesson plan; a group plan has none (use `content` and `GroupPlanContent`)."""
        if not isinstance(self.content, PlanContent):
            raise TypeError("a group plan has no lesson steps")
        return self.content

    @property
    def group(self) -> GroupPlanContent:
        if not isinstance(self.content, GroupPlanContent):
            raise TypeError("a lesson plan is not a group plan")
        return self.content


# commands
@dataclass(frozen=True)
class CreateDraft:
    plan_id: str
    version: int
    content: PlanContent | GroupPlanContent


@dataclass(frozen=True)
class Edit:
    content: PlanContent | GroupPlanContent


@dataclass(frozen=True)
class Approve:
    approval: Approval


@dataclass(frozen=True)
class Preapprove:
    preapproval: Preapproval


@dataclass(frozen=True)
class Submit:
    pass


@dataclass(frozen=True)
class Reject:
    pass


@dataclass(frozen=True)
class Publish:
    pass


@dataclass(frozen=True)
class Retire:
    pass


@dataclass(frozen=True)
class Fork:
    new_version: int


Command = CreateDraft | Edit | Approve | Preapprove | Submit | Reject | Publish | Retire | Fork


# events (`Type@v1`)
@dataclass(frozen=True)
class DraftCreated:
    plan_id: str
    version: int
    content: PlanContent | GroupPlanContent
    type_ref = "DraftCreated@v1"


@dataclass(frozen=True)
class Edited:
    content: PlanContent | GroupPlanContent
    type_ref = "Edited@v1"


@dataclass(frozen=True)
class ApprovalRecorded:
    approval: Approval
    type_ref = "ApprovalRecorded@v1"


@dataclass(frozen=True)
class PreapprovalRecorded:
    preapproval: Preapproval
    type_ref = "PreapprovalRecorded@v1"


@dataclass(frozen=True)
class Submitted:
    content_hash: str
    type_ref = "Submitted@v1"


@dataclass(frozen=True)
class Returned:
    type_ref = "Returned@v1"


@dataclass(frozen=True)
class Published:
    content_hash: str
    type_ref = "Published@v1"


@dataclass(frozen=True)
class Retired:
    type_ref = "Retired@v1"


@dataclass(frozen=True)
class Forked:
    new_version: int
    type_ref = "Forked@v1"


Event = DraftCreated | Edited | ApprovalRecorded | PreapprovalRecorded | Submitted | Returned | Published | Retired | Forked


def _detail(failing: list[tuple[str, list[Problem]]]) -> str:
    return " | ".join(f"{code} ({len(found)}): " + ", ".join(str(problem) for problem in found[:5]) for code, found in failing)


def decide(state: PlanVersion | None, command: Command) -> tuple[Event, ...] | Rejection:
    """What `command` does to a plan version, or why it is refused. Nothing here changes `state`."""
    if isinstance(command, CreateDraft):
        if state is not None:
            return Rejection("exists", "that plan version already exists")
        return (DraftCreated(command.plan_id, command.version, command.content),)
    if state is None:
        return Rejection("unknown_version", "that plan version does not exist")
    if isinstance(command, Edit):
        if state.status is not Status.DRAFT:
            return Rejection("not_draft", "only a draft can be edited")
        return (Edited(command.content),)
    if isinstance(command, Approve):
        return (ApprovalRecorded(command.approval),)
    if isinstance(command, Preapprove):
        return (PreapprovalRecorded(command.preapproval),)
    if isinstance(command, Submit):
        if state.status is not Status.DRAFT:
            return Rejection("not_draft", "only a draft can be submitted")
        return (Submitted(state.content_hash),)
    if isinstance(command, Reject):
        if state.status is not Status.IN_REVIEW:
            return Rejection("not_in_review", "only a version in review can be sent back")
        return (Returned(),)
    if isinstance(command, Publish):
        if state.status is not Status.IN_REVIEW:
            return Rejection("not_in_review", "only a version in review can be published")
        checks = (
            ("incomplete", completeness(state.content)),
            ("unapproved", approval_gaps(state.content, state.approvals, state.preapprovals)),
            ("unlicensed", licence_gaps(state.content)),
        )
        failing = [(code, found) for code, found in checks if found]
        if failing:
            return Rejection(failing[0][0], _detail(failing))
        return (Published(state.content_hash),)
    if isinstance(command, Retire):
        if state.status is not Status.PUBLISHED:
            return Rejection("not_published", "only a published version can be retired")
        return (Retired(),)
    if state.status is not Status.PUBLISHED or command.new_version <= state.version:
        return Rejection("cannot_fork", "only a published version can be forked, into a later version number")
    return (Forked(command.new_version),)


def evolve(state: PlanVersion | None, event: Event) -> PlanVersion:
    """The state after `event`. The first event of a version is `DraftCreated`."""
    if isinstance(event, DraftCreated):
        return PlanVersion(event.plan_id, event.version, Status.DRAFT, event.content)
    assert state is not None, "a version starts with DraftCreated"
    if isinstance(event, Edited):
        return replace(state, content=event.content)
    if isinstance(event, ApprovalRecorded):
        return replace(state, approvals=state.approvals | {event.approval})
    if isinstance(event, PreapprovalRecorded):
        return replace(state, preapprovals=state.preapprovals | {event.preapproval})
    if isinstance(event, Submitted):
        return replace(state, status=Status.IN_REVIEW, submitted_hash=event.content_hash)
    if isinstance(event, Returned):
        return replace(state, status=Status.DRAFT, submitted_hash=None)
    if isinstance(event, Published):
        return replace(state, status=Status.PUBLISHED, published_hash=event.content_hash)
    if isinstance(event, Retired):
        return replace(state, status=Status.RETIRED)
    return state  # Forked: the source version is untouched; the new draft is `forked_draft`


def apply(state: PlanVersion | None, command: Command) -> tuple[PlanVersion, tuple[Event, ...]] | Rejection:
    """`decide`, then `evolve` over its events: the state after the command and the events that led there."""
    outcome = decide(state, command)
    if isinstance(outcome, Rejection):
        return outcome
    current = state
    for event in outcome:
        current = evolve(current, event)
    assert current is not None
    return current, outcome


def forked_draft(source: PlanVersion, event: Forked) -> PlanVersion:
    """The new draft a `Forked` event stands for: the same content and the same approvals, a later version (FR-CUR-4)."""
    return PlanVersion(
        source.plan_id, event.new_version, Status.DRAFT, source.content,
        approvals=source.approvals, preapprovals=source.preapprovals,
    )
