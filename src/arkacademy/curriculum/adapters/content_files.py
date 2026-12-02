"""The authoring format (`content/curriculum/*.yaml`, specs/003-curriculum CUR-D7) and its import as drafts (FR-CUR-6).

One file per item, per plan and per course, told apart by their first key (`item`, `plan`, `course`). An item file holds a
word's texts and its lexical data; a plan file lists its items (`id@version`) and the three texts of the plan itself, and the
importer lays the standard lesson out of them (001 FR-TUT-2): for each new word a concealing story, the question and a use
question, then one check per word and a recap. Nothing is published by importing: a plan arrives as a draft (a new version
when the latest one is published), and educators review, approve and publish it (CUR-D4).

Errors name the file and the field and never quote a value.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from arkacademy.shared.lexicon import LeakSpec
from arkacademy.shared.result import Rejection

from ..application.ports import CourseRepository, PlanRepository
from ..application.workflow import PlanWorkflow
from ..domain.content import AgeBand, Asset, AssetKind, Language, PlanParams, Source, StepKind, Usage
from ..domain.course import AddPlan, AddPrerequisite, Course, apply
from ..domain.item import AssessmentSpec, ItemRef, ItemVersion, Pronunciation
from ..domain.plan import L1Lines, PlanContent, Status, Step
from .yaml_lite import YamlError, load


class ContentError(ValueError):
    """A content file is not valid; the message is `<file>: <field>: <reason>`."""

    def __init__(self, where: str, reason: str) -> None:
        super().__init__(f"{where}: {reason}")


def _field(document: Mapping[str, object], key: str, kind: type | tuple[type, ...], where: str, default: object = ...) -> object:
    if key not in document or document[key] is None:
        if default is ...:
            raise ContentError(f"{where}.{key}", "is required")
        return default
    value = document[key]
    if isinstance(value, bool) and kind is not bool:
        raise ContentError(f"{where}.{key}", "has the wrong type")
    if not isinstance(value, kind):
        raise ContentError(f"{where}.{key}", "has the wrong type")
    return value


def _strings(document: Mapping[str, object], key: str, where: str, default: object = ...) -> tuple[str, ...]:
    values = _field(document, key, list, where, default)
    if not all(isinstance(value, str) for value in values):  # type: ignore[union-attr]
        raise ContentError(f"{where}.{key}", "is a list of texts")
    return tuple(values)  # type: ignore[arg-type]


def _guarded(where: str, build):
    try:
        return build()
    except ContentError:
        raise
    except ValueError as problem:
        raise ContentError(where, str(problem)) from None


# --- items -------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BuiltItem:
    item: ItemVersion
    assets: tuple[Asset, ...]
    story: str | None  # asset id of the concealing story (the `narrate` fallback)
    ask_open: str | None  # asset id of the use question
    l1: L1Lines | None


def _source(document: Mapping[str, object], where: str) -> Source:
    raw = _field(document, "source", dict, where)
    return _guarded(f"{where}.source", lambda: Source(
        str(raw.get("provider")), str(raw.get("licence")), raw.get("agreement_ref"), raw.get("external_id")))  # type: ignore[union-attr,arg-type]


def build_item(document: object, where: str) -> BuiltItem:
    """An item file as an item version and its assets. Fields the educators have not written yet may be missing: the
    item is then a draft that publication will refuse."""
    if not isinstance(document, dict):
        raise ContentError(where, "an item file is a mapping")
    name = str(_field(document, "item", str, where))
    version = _field(document, "version", int, where, 1)
    source = _source(document, where)
    assets: dict[str, Asset] = {}

    def text(role: str, content: object, *, language: Language = Language.EN, usage: Usage = Usage.TEACHING,
             tags: frozenset[str] = frozenset()) -> str:
        if not isinstance(content, str):
            raise ContentError(f"{where}.{role}", "is a text")
        asset_id = f"{name}.{role}"
        assets[asset_id] = _guarded(f"{where}.{role}", lambda: Asset(
            asset_id, AssetKind.TEXT, usage, language, source, content, tags))
        return asset_id

    def picture(role: str, locator: object, usage: Usage = Usage.TEACHING) -> str:
        if not isinstance(locator, str):
            raise ContentError(f"{where}.{role}", "is a picture's locator")
        asset_id = f"{name}.{role}"
        assets[asset_id] = _guarded(f"{where}.{role}", lambda: Asset(
            asset_id, AssetKind.PICTURE, usage, Language.EN, source, locator))
        return asset_id

    explanation = text("explanation", _field(document, "explanation", str, where))
    examples = tuple(text(f"example.{n}", value) for n, value in enumerate(_field(document, "examples", list, where, []), 1))
    seeds = []
    for n, value in enumerate(_field(document, "story_seeds", list, where, []), 1):
        if isinstance(value, dict):
            tags = frozenset(_strings(value, "tags", f"{where}.story_seeds[{n}]", []))
            seeds.append(text(f"story.{n}", value.get("text"), tags=tags))
        else:
            seeds.append(text(f"story.{n}", value))
    hints = tuple(text(f"hint.{n}", value) for n, value in enumerate(_field(document, "hint_seeds", list, where, []), 1))
    fallbacks = {str(move): text(f"fb.{move}", value) for move, value in _field(document, "fallbacks", dict, where, {}).items()}  # type: ignore[union-attr]
    story = text("narrate", document["story"]) if document.get("story") is not None else None
    ask_open = text("ask_open", document["ask_open"]) if document.get("ask_open") is not None else None
    korean = _field(document, "korean", dict, where, None)
    l1 = None
    if korean:
        l1 = L1Lines(*(text(f"ko.{slot}", korean[slot], language=Language.KO) if korean.get(slot) is not None else None  # type: ignore[union-attr]
                       for slot in ("instruction", "meaning_cue", "reexplain")))
    picture_id = picture("picture", document["picture"]) if document.get("picture") is not None else None
    assessment = None
    if document.get("assessment") is not None:
        spec = _field(document, "assessment", dict, where)
        choices = tuple(picture(f"assess.{n}", locator, Usage.ASSESSMENT)
                        for n, locator in enumerate(_field(spec, "pictures", list, f"{where}.assessment"), 1))  # type: ignore[arg-type]
        target = _field(spec, "target", int, f"{where}.assessment", 0)
        prompt = text("assess.prompt", spec["prompt"], usage=Usage.ASSESSMENT) if spec.get("prompt") is not None else None  # type: ignore[union-attr]
        if not 0 <= target < len(choices):  # type: ignore[operator]
            raise ContentError(f"{where}.assessment.target", "is the position of one of the pictures")
        assessment = _guarded(f"{where}.assessment", lambda: AssessmentSpec(choices, choices[target], prompt))  # type: ignore[index]
    band = _ages(document, "age_band", where)
    pronunciation = _field(document, "pronunciation", dict, where, {})
    item = _guarded(where, lambda: ItemVersion(
        ItemRef(name, version),  # type: ignore[arg-type]
        LeakSpec(str(_field(document, "word", str, where)), _strings(document, "variants", where, []),
                 _strings(document, "allow_patterns", where, []), _strings(document, "transliterations", where, [])),
        Pronunciation(_strings(pronunciation, "accepted", f"{where}.pronunciation", []),  # type: ignore[arg-type]
                      _strings(pronunciation, "korean_transfer", f"{where}.pronunciation", []),  # type: ignore[arg-type]
                      pronunciation.get("tolerance", 0.8), pronunciation.get("wide_tolerance", 0.6)),  # type: ignore[union-attr]
        explanation, examples, tuple(seeds), hints, tuple(fallbacks.items()), AgeBand(*band),
        str(_field(document, "level", str, where)), picture=picture_id, assessment=assessment,
        word_set=document.get("word_set"),  # type: ignore[arg-type]
    ))
    return BuiltItem(item, tuple(assets.values()), story, ask_open, l1)


def _ages(document: Mapping[str, object], key: str, where: str) -> tuple[int, int]:
    values = _field(document, key, list, where)
    if len(values) != 2 or not all(isinstance(value, int) and not isinstance(value, bool) for value in values):  # type: ignore[arg-type]
        raise ContentError(f"{where}.{key}", "is two ages")
    return values[0], values[1]  # type: ignore[index]


# --- plans and courses -------------------------------------------------------------------------------------------------


def build_plan(document: object, items: Mapping[str, BuiltItem], where: str) -> tuple[str, PlanContent]:
    """A plan file as the content of a draft: the standard lesson over its items."""
    if not isinstance(document, dict):
        raise ContentError(where, "a plan file is a mapping")
    plan_id = str(_field(document, "plan", str, where))
    source = _source(document, where)
    assets: dict[str, Asset] = {}

    def text(asset_id: str, key: str) -> str:
        content = _field(document, key, str, where)
        assets[asset_id] = _guarded(f"{where}.{key}", lambda: Asset(
            asset_id, AssetKind.TEXT, Usage.TEACHING, Language.EN, source, content))  # type: ignore[arg-type]
        return asset_id

    built: list[BuiltItem] = []
    for reference in _strings(document, "items", where):
        name, _, number = reference.partition("@")
        found = items.get(name)
        if found is None or str(found.item.ref.version) != (number or "1"):
            raise ContentError(f"{where}.items", f"names an item that was not imported: {reference}")
        built.append(found)
    for part in built:
        assets.update({asset.asset_id: asset for asset in part.assets})
    hints = _field(document, "l1_support", str, where, "none") == "hints"
    steps: list[Step] = []

    def graded(kind: StepKind, part: BuiltItem, attached: tuple[str, ...]) -> Step:
        return Step(kind, part.item.ref, attached, part.item.fallbacks, part.l1 if hints else None)

    for part in built:
        steps.append(Step(StepKind.NARRATE, part.item.ref, part.item.story_seeds,
                          {"narrate": part.story} if part.story else {}))
        steps.append(graded(StepKind.ELICIT, part, (part.item.picture,) if part.item.picture else ()))
        use = {"ask_open": part.ask_open} if part.ask_open else {}
        steps.append(Step(StepKind.ASK_OPEN, None, (), {**use, **({"acknowledge": dict(part.item.fallbacks)["acknowledge"]}
                                                                   if "acknowledge" in dict(part.item.fallbacks) else {})}))
    steps.extend(graded(StepKind.CHECK, part, part.item.examples) for part in built)
    steps.append(Step(StepKind.RECAP, None, (), {"recap": text(f"{plan_id}.recap", "recap")}))
    session = {"wrap_up": text(f"{plan_id}.wrap_up", "wrap_up"), "re_engage": text(f"{plan_id}.re_engage", "re_engage")}
    band = _ages(document, "age_band", where)
    content = _guarded(where, lambda: PlanContent(
        tuple(steps), tuple(part.item for part in built), tuple(assets.values()), session, AgeBand(*band),
        str(_field(document, "level", str, where)), PlanParams(l1_support="hints" if hints else "none")))
    return plan_id, content


def build_course(document: object, where: str) -> Course:
    """A course file, built through the aggregate: a prerequisite that makes a cycle or breaks the order is refused (CUR-I1)."""
    if not isinstance(document, dict):
        raise ContentError(where, "a course file is a mapping")
    course = Course(str(_field(document, "course", str, where)))
    for index, entry in enumerate(_field(document, "plans", list, where)):  # type: ignore[arg-type]
        outcome = apply(course, AddPlan(str(_field(entry, "plan", str, f"{where}.plans[{index}]")),  # type: ignore[arg-type]
                                        _strings(entry, "introduces", f"{where}.plans[{index}]", []), index))  # type: ignore[arg-type]
        if isinstance(outcome, Rejection):
            raise ContentError(f"{where}.plans[{index}]", f"{outcome.code}: {outcome.detail}")
        course = outcome[0]
    for index, pair in enumerate(_field(document, "prerequisites", list, where, [])):  # type: ignore[arg-type]
        if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(word, str) for word in pair)):
            raise ContentError(f"{where}.prerequisites[{index}]", "is two words")
        outcome = apply(course, AddPrerequisite(pair[0], pair[1]))
        if isinstance(outcome, Rejection):
            raise ContentError(f"{where}.prerequisites[{index}]", f"{outcome.code}: {outcome.detail}")
        course = outcome[0]
    return course


# --- importing ---------------------------------------------------------------------------------------------------------


@dataclass
class ImportReport:
    created: list[tuple[str, int]] = field(default_factory=list)  # plan drafts written: (plan id, version)
    unchanged: list[str] = field(default_factory=list)
    courses: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def read_documents(directory: Path) -> list[tuple[str, object]]:
    """Every `*.yaml` file under `directory`, parsed; a file that cannot be read is a `ContentError`."""
    found = []
    for path in sorted(directory.rglob("*.yaml")):
        try:
            found.append((str(path.relative_to(directory)), load(path.read_text(encoding="utf-8"))))
        except YamlError as problem:
            raise ContentError(str(path.relative_to(directory)), str(problem)) from None
    return found


def import_documents(
    documents: list[tuple[str, object]], plans: PlanRepository, workflow: PlanWorkflow, courses: CourseRepository
) -> ImportReport:
    """Items, then plans, then courses; each plan becomes a draft and nothing is published (CUR-D4). A plan whose latest
    version is a draft is edited in place, one whose latest version is published or retired gets a new draft version, and
    one in review is left alone and reported."""
    report = ImportReport()
    items: dict[str, BuiltItem] = {}
    for name, document in documents:
        if isinstance(document, dict) and "item" in document:
            try:
                built = build_item(document, name)
                items[built.item.item_id] = built
            except ContentError as problem:
                report.errors.append(str(problem))
    for name, document in documents:
        try:
            if isinstance(document, dict) and ("plan" in document or "group" in document):
                if "group" in document:  # a group plan for a live class (CUR-D20): the same workflow, a different content
                    from .group_files import build_group_plan

                    plan_id, content = build_group_plan(document, items, name)
                else:
                    plan_id, content = build_plan(document, items, name)  # type: ignore[assignment]
                latest = (plans.versions(plan_id) or [None])[-1]
                if latest is not None and latest.content == content:
                    report.unchanged.append(plan_id)
                elif latest is not None and latest.status is Status.DRAFT:
                    workflow.edit(plan_id, latest.version, content)
                    report.created.append((plan_id, latest.version))
                elif latest is not None and latest.status is Status.IN_REVIEW:
                    report.errors.append(f"{name}: plan {plan_id} version {latest.version} is in review; send it back first")
                else:
                    draft = workflow.create_draft(plan_id, content)
                    report.created.append((plan_id, draft.version))  # type: ignore[union-attr]
            elif isinstance(document, dict) and "course" in document:
                course = build_course(document, name)
                courses.save(course)
                report.courses.append(course.course_id)
            elif not (isinstance(document, dict) and "item" in document):
                report.errors.append(f"{name}: a content file starts with item, plan, group or course")
        except ContentError as problem:
            report.errors.append(str(problem))
    return report
