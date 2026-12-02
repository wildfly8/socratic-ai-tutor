"""`GroupPlanContent`: the content of a group activity plan, and the checks that publication runs on it (specs/003-curriculum CUR-D20 to
CUR-D25, FR-CUR-10 to FR-CUR-14; invariant CUR-I2 for a group plan, S5 to S7).

A group plan is a plan version for a live class that the facilitator runs (`011-facilitation`): phases with time boxes, one of four activity
kinds (call-and-response, pair prompts, hand signals, a song), the words, the facilitation moves as ids with Korean-first texts, the
re-anchoring ladder, the persona's lines and a teacher guide. It lives in the same aggregate as a lesson plan (`PlanVersion`): the
lifecycle, the hash, the pin and the immutability are the same; `completeness`, `approval_gaps`, `licence_gaps` and `index_rows` dispatch on
the content's type.

Every text of a move, of the persona and of the guide is an `Asset` of the content, so approvals (by content hash, a bilingual educator for
the Korean), `005-safety`'s verdicts (by text hash) and licences work as they do for a lesson. The guide has usage `teacher`: it is never
spoken, so no verdict, readability or leak check applies to it. Every text carries a `draft` mark in the content (`drafts`, part of its
hash) until the owner approves it (CUR-D25); a production profile refuses a published plan that holds one.

Concealment is checked along the plan by the pair (phase, move) (CUR-D22): the items a phase conceals, and every item concealed by a later
phase (it is not revealed yet), against every move the phase may use, with a `{word}` slot resolved to the phase's own items and refused
where that item is concealed."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property

from arkacademy.shared.ids import require_id
from arkacademy.shared.lexicon import leaks

from . import group_published as published
from .canonical import content_hash
from .content import AgeBand, Asset, AssetKind, Language, Usage
from .group_published import (
    GROUP_SAFE_SCRIPT_IDS,
    NICKNAME_KINDS,
    OWN_WORDS_KINDS,
    ActivityKind,
    GroupPlanParams,
    MoveKind,
    PhaseKind,
    PhaseMode,
    Problem,
    TurnPattern,
    slots_of,
    well_formed,
)
from .item import ItemRef, ItemVersion
from .readability import readable

__all__ = [
    "ActivityKind", "GroupMove", "GroupPlanContent", "GroupPlanParams", "GuideRef", "MoveKind", "PersonaLines", "Phase", "PhaseKind",
    "PhaseMode", "TurnPattern", "draft_problems", "group_approval_texts", "group_completeness", "group_leaks", "group_view",
    "slot_problems", "words_of",
]

PERSONA_NAME = {"ko": "루미", "en": "Lumi"}  # the working name until the owner decides (FAC-Q5, CUR-D23)


def _ids(values: Iterable[str], what: str) -> tuple[str, ...]:
    items = tuple(values)
    for value in items:
        require_id(value, what)
    return items


# --- content -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class GroupMove:
    """A facilitation move: an id, a kind, and its Korean and English texts (asset ids). `rung` places a ladder move, `activity` names the
    kind of play a move belongs to (an activity phase needs one)."""

    move_id: str
    kind: MoveKind
    ko: str  # asset id of the Korean text: Korean first (CUR-D21)
    en: str  # asset id of the English text: a gloss for readers and the text of English phases
    rung: int | None = None
    activity: ActivityKind | None = None

    def __post_init__(self) -> None:
        require_id(self.move_id, "a move id")
        if not isinstance(self.kind, MoveKind):
            raise ValueError("a move has a kind")
        require_id(self.ko, "an asset id")
        require_id(self.en, "an asset id")
        if self.rung is not None and (isinstance(self.rung, bool) or not isinstance(self.rung, int) or self.rung < 1):
            raise ValueError("a rung is a positive integer")
        if self.activity is not None and not isinstance(self.activity, ActivityKind):
            raise ValueError("an activity is one of the four kinds")


@dataclass(frozen=True)
class Phase:
    phase_id: str
    kind: PhaseKind
    budget_s: int
    mode: PhaseMode
    turn_pattern: TurnPattern
    script: tuple[str, ...]
    moves: tuple[str, ...]
    activity: ActivityKind | None = None
    items: tuple[ItemRef, ...] = ()
    conceals: tuple[ItemRef, ...] = ()
    attached: tuple[str, ...] = ()  # asset ids of teaching pictures for the activity: indexed with the version (CUR-P1)
    language: str = "ko"

    def __post_init__(self) -> None:
        require_id(self.phase_id, "a phase id")
        if not (isinstance(self.kind, PhaseKind) and isinstance(self.mode, PhaseMode) and isinstance(self.turn_pattern, TurnPattern)):
            raise ValueError("a phase has a kind, a mode and a turn pattern")
        if self.activity is not None and not isinstance(self.activity, ActivityKind):
            raise ValueError("an activity is one of the four kinds")
        if isinstance(self.budget_s, bool) or not isinstance(self.budget_s, int):
            raise ValueError("a time box is a whole number of seconds")
        for name in ("script", "moves", "attached"):
            object.__setattr__(self, name, _ids(getattr(self, name), "a move or asset id"))
        for name in ("items", "conceals"):
            refs = tuple(getattr(self, name))
            if not all(isinstance(ref, ItemRef) for ref in refs):
                raise ValueError(f"a phase's {name} are item references")
            object.__setattr__(self, name, refs)


@dataclass(frozen=True)
class PersonaLines:
    """The two lines that name the facilitator (CUR-D23): asset ids of the introduction and the goodbye, in both languages."""

    intro_ko: str
    intro_en: str
    goodbye_ko: str
    goodbye_en: str

    def __post_init__(self) -> None:
        for asset_id in self.asset_ids():
            require_id(asset_id, "an asset id")

    def asset_ids(self) -> tuple[str, ...]:
        return (self.intro_ko, self.intro_en, self.goodbye_ko, self.goodbye_en)


@dataclass(frozen=True)
class GuideRef:
    """The teacher guide: asset ids of its Korean and English text, usage `teacher` (CUR-D24)."""

    ko: str
    en: str

    def __post_init__(self) -> None:
        require_id(self.ko, "an asset id")
        require_id(self.en, "an asset id")

    def asset_ids(self) -> tuple[str, str]:
        return (self.ko, self.en)


@dataclass(frozen=True)
class GroupPlanContent:
    """Everything a group plan version says; its hash is what approvals, pins and the retrieval index are keyed by (S1, S7)."""

    course_id: str
    phases: tuple[Phase, ...]
    moves: tuple[GroupMove, ...]
    ladder: tuple[str, ...]
    items: tuple[ItemVersion, ...]
    assets: tuple[Asset, ...]
    params: GroupPlanParams
    persona: PersonaLines
    guide: GuideRef | None
    age_band: AgeBand
    level: str
    safe_scripts: tuple[str, ...] = GROUP_SAFE_SCRIPT_IDS
    drafts: frozenset[str] = field(default_factory=frozenset)  # asset ids that carry the draft mark: part of the hashed content (S7)

    def __post_init__(self) -> None:
        require_id(self.course_id, "a course id")
        for name in ("phases", "moves", "items", "assets"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not all(isinstance(phase, Phase) for phase in self.phases) or not all(isinstance(move, GroupMove) for move in self.moves):
            raise ValueError("a group plan has phases and moves")
        if not all(isinstance(item, ItemVersion) for item in self.items) or not all(isinstance(asset, Asset) for asset in self.assets):
            raise ValueError("a group plan has items and assets")
        if len({asset.asset_id for asset in self.assets}) != len(self.assets):
            raise ValueError("asset ids are unique within a plan")
        if len({item.ref for item in self.items}) != len(self.items):
            raise ValueError("item references are unique within a plan")
        object.__setattr__(self, "ladder", _ids(self.ladder, "a move id"))
        object.__setattr__(self, "safe_scripts", tuple(self.safe_scripts))
        object.__setattr__(self, "drafts", frozenset(self.drafts))
        if not isinstance(self.params, GroupPlanParams) or not isinstance(self.persona, PersonaLines):
            raise ValueError("a group plan has parameters and persona lines")
        if self.guide is not None and not isinstance(self.guide, GuideRef):
            raise ValueError("the guide is a GuideRef")
        if not isinstance(self.age_band, AgeBand) or not isinstance(self.level, str) or not self.level.strip():
            raise ValueError("a group plan has an age band and a level")
        if not all(isinstance(d, str) for d in self.drafts):
            raise ValueError("draft marks name assets")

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

    def move(self, move_id: str) -> GroupMove | None:
        for found in self.moves:
            if found.move_id == move_id:
                return found
        return None

    @property
    def steps(self) -> tuple[()]:
        """A group plan has no lesson steps (the retrieval index of a lesson is by step)."""
        return ()


def words_of(content: GroupPlanContent) -> tuple[ItemRef, ...]:
    """Every item the plan names, so that `011` and `008` can compare it with a held-out set (OUT-D31)."""
    named = {item.ref for item in content.items} | {ref for phase in content.phases for ref in (*phase.items, *phase.conceals)}
    return tuple(sorted(named))


def _text(content: GroupPlanContent, asset_id: str) -> str | None:
    asset = content.asset(asset_id)
    return asset.content if asset is not None and asset.kind is AssetKind.TEXT else None


# --- the published view of a version's structure (what `well_formed` reads) -----------------------------------------------


def _move_text(content: GroupPlanContent, asset_id: str, verdicts: dict[str, str]) -> published.MoveText:
    asset = content.asset(asset_id)
    text = asset.content if asset is not None else ""
    text_hash = (asset.text_hash if asset is not None else None) or ""
    return published.MoveText(text, text_hash, verdicts.get(text_hash, ""))


def _published_move(content: GroupPlanContent, move: GroupMove, verdicts: dict[str, str]) -> published.FacilitationMove:
    ko, en = _move_text(content, move.ko, verdicts), _move_text(content, move.en, verdicts)
    slots = slots_of(ko.text) or frozenset()
    specs = tuple(item.leak_spec for ref in _word_slot_items(content, move) if (item := content.item(ref)) is not None)
    return published.FacilitationMove(move.move_id, move.kind, {"ko": ko, "en": en}, slots, specs, move.rung, move.activity)


def _word_slot_items(content: GroupPlanContent, move: GroupMove) -> tuple[ItemRef, ...]:
    """The items a `{word}` slot of this move may stand for: the items of every phase that may use it."""
    if "word" not in (slots_of(_text(content, move.ko) or "") or frozenset()):
        return ()
    refs = {ref for phase in content.phases if move.move_id in phase.moves for ref in phase.items}
    return tuple(sorted(refs))


def group_view(
    content: GroupPlanContent, verdicts: dict[str, str] | None = None, *, plan_id: str = "plan", version: int = 1
) -> published.PublishedGroupPlan:
    """The structure of a version as the published language says it (`verdicts` by text hash; none before pre-approval): what the one
    structural check, `well_formed`, reads, and what `011` reads once published."""
    marks = verdicts or {}
    every = tuple(_published_move(content, move, marks) for move in content.moves)  # duplicates kept: `well_formed` finds them
    moves = {move.move_id: found for move, found in zip(content.moves, every, strict=True)}
    phases = tuple(
        published.Phase(
            phase.phase_id, phase.kind, phase.budget_s, phase.mode, phase.turn_pattern, phase.activity,
            phase.items, phase.conceals, phase.script,
            tuple(moves[move_id] for move_id in phase.moves if move_id in moves), phase.language)
        for phase in content.phases)
    persona = published.PersonaLines(
        PERSONA_NAME,
        {"ko": _move_text(content, content.persona.intro_ko, marks), "en": _move_text(content, content.persona.intro_en, marks)},
        {"ko": _move_text(content, content.persona.goodbye_ko, marks), "en": _move_text(content, content.persona.goodbye_en, marks)})
    guide = content.guide
    assets = {lang: content.asset(asset_id) for lang, asset_id in (("ko", guide.ko), ("en", guide.en))} if guide is not None else {}
    guide_ref = published.TeacherGuideRef(
        {lang: asset.asset_id for lang, asset in assets.items() if asset is not None},
        {lang: asset.text_hash or "" for lang, asset in assets.items() if asset is not None})
    return published.PublishedGroupPlan(
        plan_id, version, content.hash, content.course_id, words_of(content), phases, content.ladder,
        every, content.params, persona, guide_ref, content.safe_scripts, content.drafts)


# --- Complete for a group plan (CUR-I2 (i) to (iv)) -----------------------------------------------------------------------


def _says(content: GroupPlanContent, text: str, refs: Iterable[ItemRef]) -> bool:
    return any(leaks(text, item.leak_spec) for ref in refs if (item := content.item(ref)) is not None)


def _spoken_assets(content: GroupPlanContent) -> list[tuple[str, str]]:
    """(where, asset id) of every text the facilitator speaks: the moves' (both languages) and the persona's lines."""
    spoken = [(f"move {move.move_id}", asset_id) for move in content.moves for asset_id in (move.ko, move.en)]
    spoken += [(f"persona {asset_id}", asset_id) for asset_id in content.persona.asset_ids()]
    return spoken


def _references(content: GroupPlanContent) -> list[Problem]:
    found: list[Problem] = []
    wanted = (AssetKind.TEXT, Usage.TEACHING)
    for move in content.moves:
        for language, asset_id in ((Language.KO, move.ko), (Language.EN, move.en)):
            _check_asset(content, f"move {move.move_id}", asset_id, wanted, language, found)
    for asset_id, language in zip(content.persona.asset_ids(), (Language.KO, Language.EN, Language.KO, Language.EN), strict=True):
        _check_asset(content, f"persona {asset_id}", asset_id, wanted, language, found)
    if content.guide is not None:
        for asset_id, language in ((content.guide.ko, Language.KO), (content.guide.en, Language.EN)):
            _check_asset(content, f"guide {asset_id}", asset_id, (AssetKind.TEXT, Usage.TEACHER), language, found)
    for phase in content.phases:
        for asset_id in phase.attached:
            asset = content.asset(asset_id)
            if asset is None:
                found.append(Problem("unknown_asset", f"phase {phase.phase_id} attached"))
            elif asset.usage is not Usage.TEACHING:
                found.append(Problem("wrong_asset", f"phase {phase.phase_id} attached"))
    known = {move.move_id for move in content.moves}
    refs = {item.ref for item in content.items}
    for phase in content.phases:
        for move_id in (*phase.script, *phase.moves):
            if move_id not in known:
                found.append(Problem("unknown_move", f"phase {phase.phase_id} {move_id}"))
        for ref in (*phase.items, *phase.conceals):
            if ref not in refs:
                found.append(Problem("unknown_item", f"phase {phase.phase_id} {ref.item_id}"))
    for move_id in content.ladder:
        if move_id not in known:
            found.append(Problem("unknown_move", f"ladder {move_id}"))
    if len(known) != len(content.moves):
        found.append(Problem("duplicate_move", "moves"))
    return found


def _check_asset(content: GroupPlanContent, where: str, asset_id: str, shape: tuple[AssetKind, Usage], language: Language,
                 found: list[Problem]) -> None:
    asset = content.asset(asset_id)
    if asset is None:
        found.append(Problem("unknown_asset", where))
    elif (asset.kind, asset.usage, asset.language) != (*shape, language):
        found.append(Problem("wrong_asset", where))


def slot_problems(content: GroupPlanContent) -> list[Problem]:
    """CUR-D21 and CUR-I2 (iii): no text names a child except through `{nickname}` in a kind that allows it, the child's own words come
    only through `{own}` in an echo, both languages of a move have the same slots, and the persona's name is in two lines only."""
    found: list[Problem] = []
    for move in content.moves:
        seen = []
        for asset_id in (move.ko, move.en):
            text = _text(content, asset_id)
            if text is None:
                continue
            slots = slots_of(text)
            if slots is None:
                found.append(Problem("bad_slot", f"move {move.move_id}"))
                continue
            seen.append(slots)
            if "nickname" in slots and move.kind not in NICKNAME_KINDS:
                found.append(Problem("nickname_slot", f"move {move.move_id}"))
            if "own" in slots and move.kind not in OWN_WORDS_KINDS:
                found.append(Problem("own_words_slot", f"move {move.move_id}"))
            lowered = text.casefold()
            if any(name.casefold() in lowered for name in PERSONA_NAME.values()):
                found.append(Problem("persona_name", f"move {move.move_id}"))  # only the two persona lines name the facilitator (CUR-D23)
        if len(seen) == 2 and seen[0] != seen[1]:
            found.append(Problem("slot_mismatch", f"move {move.move_id}"))
    for asset_id, language in zip(content.persona.asset_ids(), ("ko", "en", "ko", "en"), strict=True):
        text = _text(content, asset_id)
        if text is None:
            continue
        if slots_of(text) != frozenset():
            found.append(Problem("bad_slot", f"persona {asset_id}"))
        if PERSONA_NAME[language].casefold() not in text.casefold():
            found.append(Problem("persona_name_missing", f"persona {asset_id}"))
    return found


def _checked_moves(content: GroupPlanContent, index: int) -> tuple[str, ...]:
    """The moves checked in phase `index`: every move the phase may use, whether or not an earlier phase may use it too (CUR-D22)."""
    return tuple(dict.fromkeys(content.phases[index].moves))


def group_leaks(content: GroupPlanContent) -> list[Problem]:
    """CUR-I2 S5: concealment along the plan, by the pair (phase, move). A phase conceals its own items and every item that a later phase
    conceals (they are not revealed yet); each move it may use is checked against all of them, in both languages, with a `{word}` slot
    resolved to the phase's own items and refused where one of those is concealed. A move that several phases may use is checked in each
    of them."""
    found: list[Problem] = []
    for index, phase in enumerate(content.phases):
        hidden = tuple(dict.fromkeys(ref for later in content.phases[index:] for ref in later.conceals))
        for move_id in _checked_moves(content, index):
            move = content.move(move_id)
            if move is None:
                continue
            for asset_id in (move.ko, move.en):
                text = _text(content, asset_id)
                slots = slots_of(text or "")
                if text is None or slots is None:
                    continue
                where = f"phase {phase.phase_id} move {move.move_id}"
                if "word" in slots:
                    if not phase.items:
                        found.append(Problem("word_slot_without_item", where))
                    elif any(ref in hidden for ref in phase.items):
                        found.append(Problem("word_slot_concealed", where))
                bare = text.replace("{word}", " ").replace("{nickname}", " ").replace("{own}", " ")
                if _says(content, bare, hidden):
                    found.append(Problem("leak", where))
    everything = tuple(item.ref for item in content.items)
    for where, asset_id in ((f"persona {asset_id}", asset_id) for asset_id in content.persona.asset_ids()):
        text = _text(content, asset_id)
        if text is not None and _says(content, text, everything):  # the persona's lines say no word of the plan at all
            found.append(Problem("leak", where))
    return found


def _readability(content: GroupPlanContent) -> list[Problem]:
    found: list[Problem] = []
    for where, asset_id in _spoken_assets(content):
        text = _text(content, asset_id)
        if text is not None and not readable(text):
            found.append(Problem("unreadable", where))
    return found


def _guide(content: GroupPlanContent) -> list[Problem]:
    return [] if content.guide is not None else [Problem("no_guide", "plan")]


def _draft_marks(content: GroupPlanContent) -> list[Problem]:
    known = {asset.asset_id for asset in content.assets}
    return [Problem("unknown_draft_mark", asset_id) for asset_id in sorted(content.drafts - known)]


def group_completeness(content: GroupPlanContent) -> list[Problem]:
    """`Complete(content)` of a group plan: `well_formed`, every reference resolved, no leak along the phases, no child named but through a
    slot, readable, and a teacher guide. No problem is the answer that makes a group plan complete."""
    return [*well_formed(group_view(content)), *_references(content), *slot_problems(content), *group_leaks(content),
            *_readability(content), *_guide(content), *_draft_marks(content)]


# --- drafts (CUR-D25) and the texts that need a verdict --------------------------------------------------------------------


def draft_problems(content: GroupPlanContent) -> list[Problem]:
    """The texts that still carry the draft mark: a production profile refuses to load a published plan that has any (FR-CUR-14)."""
    return [Problem("draft_text", asset_id) for asset_id in sorted(content.drafts)]


def group_approval_texts(content: GroupPlanContent) -> list[Asset]:
    """The texts that need a `005-safety` verdict: everything spoken. The teacher's guide is never spoken, so it needs none."""
    return [asset for asset in content.assets if asset.kind is AssetKind.TEXT and asset.usage is not Usage.TEACHER]
