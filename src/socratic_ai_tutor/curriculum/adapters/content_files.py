"""The authoring format (`content/inquiries/*.yaml`, specs/003-curriculum CUR-D7, contracts/curriculum-api.md) and its reading as drafts
(FR-CUR-6).

One file per inquiry and per course, told apart by their key (`inquiry` or `course`). An inquiry file holds an inquiry's content
(data-model §2) as block mappings and lists in the YAML subset of `yaml_lite`; it adds three things the content does not hold:
`authorship` (`ai-drafted` for a file the drafting step or an AI assistant's session wrote, as imported; a file without it is a person's),
`person_units` (ids of the units a person wrote or changed in such a file) and `draft_ref` (the model call that proposed the drafted
units: `route`, `config_hash`, `request_hash`; for a draft written by an assistant's session the route is `assistant-session` and the
hashes `none`, CUR-D39). A field a draft leaves out is simply missing (the draft is incomplete and the packet says what); a field of the
wrong type, an unknown field, an id that is not a slug and a form that is not English are refused. Errors name the file and the field and
never quote a value.

A course file lists `inquiries` in order and the extra `prerequisites` as `[first, then]` pairs.

`dump_inquiry` writes the same format: the drafting step's draft files and the proposals written beside a changed draft. Reading what it
writes gives the content and the authorship back.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Callable, Mapping
from datetime import datetime
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import TypeVar

from socratic_ai_tutor.shared.lexicon import TermSpec

from ..application.importer import CourseDocument, InquiryDocument
from ..application.ports import InquiryDraft
from ..domain.content import Authorship, DraftRef, Format, MaterialKind, Provenance, Source, Usage, is_slug, require_slug
from ..domain.course import AddInquiry, AddPrerequisite, Course
from ..domain.inquiry import (
    AssessmentQuestion,
    Claim,
    Concept,
    Fallbacks,
    InquiryContent,
    Material,
    Misconception,
    Option,
    RubricElement,
    TeachingQuestion,
    UnitAuthor,
)
from .yaml_lite import YamlError, load

T = TypeVar("T")
E = TypeVar("E", bound=StrEnum)

INQUIRY_KEYS = frozenset({
    "inquiry", "title", "for_minors", "source", "authorship", "person_units", "draft_ref", "concepts", "claims", "questions", "materials",
    "prerequisites", "fallbacks",
})
PROPOSAL = re.compile(r".+\.proposal-[0-9a-f]{8}\.ya?ml")
_FIELD = re.compile(r"[A-Za-z0-9_.-]{1,40}")


class ContentError(ValueError):
    """A content file is not valid; the message is `<file>: <field>: <reason>`."""

    def __init__(self, where: str, reason: str) -> None:
        super().__init__(f"{where}: {reason}")
        self.where = where
        self.reason = reason


# --- reading helpers ---------------------------------------------------------------------------------------------------------


def _mapping(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise ContentError(where, "is not a mapping")
    return value


def _list(value: object, where: str) -> list[object]:
    if not isinstance(value, list):
        raise ContentError(where, "is not a list")
    return value


def _known(mapping: Mapping[str, object], allowed: frozenset[str], where: str) -> None:
    for key in mapping:
        if key not in allowed:
            shown = key if _FIELD.fullmatch(key) else "?"
            raise ContentError(f"{where}.{shown}", "is not a field of this file")


def _text(mapping: Mapping[str, object], key: str, where: str, *, default: str = "") -> str:
    value = mapping.get(key)
    if value is None:
        return default
    if not isinstance(value, str):
        raise ContentError(f"{where}.{key}", "is not text")
    return value


def _required(mapping: Mapping[str, object], key: str, where: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value:
        raise ContentError(f"{where}.{key}", "is required")
    return value


def _texts(mapping: Mapping[str, object], key: str, where: str) -> tuple[str, ...]:
    value = mapping.get(key)
    if value is None:
        return ()
    items = _list(value, f"{where}.{key}")
    if not all(isinstance(item, str) for item in items):
        raise ContentError(f"{where}.{key}", "is not a list of texts")
    return tuple(str(item) for item in items)


def _items(mapping: Mapping[str, object], key: str, where: str) -> list[dict[str, object]]:
    value = mapping.get(key)
    if value is None:
        return []
    return [_mapping(item, f"{where}.{key}[{index}]") for index, item in enumerate(_list(value, f"{where}.{key}"), start=1)]


def _guarded(where: str, build: Callable[[], T]) -> T:
    try:
        return build()
    except ContentError:
        raise
    except ValueError as problem:
        raise ContentError(where, str(problem)) from None


def _enum(kind: type[E], value: object, where: str, reason: str) -> E:
    """A member of a string enumeration named by a file's value."""
    if isinstance(value, str):
        try:
            return kind(value)
        except ValueError:
            pass
    raise ContentError(where, reason)


def _identified(item: dict[str, object], where: str) -> tuple[str, str]:
    """The id of an element and the place it is named in errors: `claims.c1`."""
    identity = _required(item, "id", where)
    return identity, f"{where}.{identity}"


# --- an inquiry file ---------------------------------------------------------------------------------------------------------


def _spec(value: object, where: str) -> TermSpec:
    mapping = _mapping(value, where)
    _known(mapping, frozenset({"forms", "allow_patterns"}), where)
    forms = _texts(mapping, "forms", where)
    allow = _texts(mapping, "allow_patterns", where)
    return _guarded(where, lambda: TermSpec(forms, allow))


def _specs(mapping: Mapping[str, object], key: str, where: str) -> tuple[TermSpec, ...]:
    items = _list(mapping.get(key, []), f"{where}.{key}")
    return tuple(_spec(item, f"{where}.{key}[{index}]") for index, item in enumerate(items, start=1))


def _time(value: object, where: str) -> datetime:
    if not isinstance(value, str):
        raise ContentError(where, "is not a time")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise ContentError(where, "is not an ISO 8601 time") from None


def _source(document: Mapping[str, object], name: str) -> Source:
    where = f"{name}.source"
    if "source" not in document:
        raise ContentError(where, "is required")
    mapping = _mapping(document["source"], where)
    _known(mapping, frozenset({"provider", "licence", "origin"}), where)
    origin = None
    if mapping.get("origin") is not None:
        raw = _mapping(mapping["origin"], f"{where}.origin")
        _known(raw, frozenset({"system", "document_id", "name", "modified_at", "content_hash"}), f"{where}.origin")
        origin = _guarded(f"{where}.origin", lambda: Provenance(
            _text(raw, "system", f"{where}.origin"), _text(raw, "document_id", f"{where}.origin"), _text(raw, "name", f"{where}.origin"),
            _time(raw.get("modified_at"), f"{where}.origin.modified_at"), _text(raw, "content_hash", f"{where}.origin"),
        ))
    return _guarded(where, lambda: Source(_text(mapping, "provider", where), _text(mapping, "licence", where), origin))


def _concepts(document: Mapping[str, object], name: str) -> tuple[Concept, ...]:
    found = []
    for item in _items(document, "concepts", name):
        _known(item, frozenset({"id", "label"}), f"{name}.concepts")
        identity, where = _identified(item, f"{name}.concepts")
        found.append(_guarded(where, partial(Concept, identity, _text(item, "label", where))))
    return tuple(found)


def _claim(item: dict[str, object], name: str) -> Claim:
    _known(item, frozenset({"id", "concepts", "statement", "rubric", "concealed", "misconceptions"}), f"{name}.claims")
    identity, where = _identified(item, f"{name}.claims")
    rubric = []
    for element in _items(item, "rubric", where):
        _known(element, frozenset({"id", "description", "accepts"}), f"{where}.rubric")
        element_id, element_where = _identified(element, f"{where}.rubric")
        accepts = _specs(element, "accepts", element_where)
        rubric.append(_guarded(element_where, partial(RubricElement, element_id, _text(element, "description", element_where), accepts)))
    misconceptions = []
    for entry in _items(item, "misconceptions", where):
        _known(entry, frozenset({"id", "description", "trigger", "probe", "challenge"}), f"{where}.misconceptions")
        misconception_id, m_where = _identified(entry, f"{where}.misconceptions")
        trigger = _spec(entry["trigger"], f"{m_where}.trigger") if entry.get("trigger") is not None else None
        misconceptions.append(_guarded(m_where, partial(
            Misconception, misconception_id, _text(entry, "description", m_where), trigger, _text(entry, "probe", m_where),
            _text(entry, "challenge", m_where),
        )))
    concealed = _specs(item, "concealed", where)
    return _guarded(where, lambda: Claim(
        identity, _texts(item, "concepts", where), _text(item, "statement", where), tuple(rubric), concealed, tuple(misconceptions)))


def _question(item: dict[str, object], name: str) -> TeachingQuestion | AssessmentQuestion:
    where = f"{name}.questions"
    identity, here = _identified(item, where)
    usage = item.get("usage")
    claim = _required(item, "claim", here)
    if usage == "teaching":
        _known(item, frozenset({"id", "claim", "usage", "text", "ladder", "explanation", "acknowledge", "redirect"}), where)
        ladder = _mapping(item.get("ladder", {}), f"{here}.ladder")
        _known(ladder, frozenset({"l1", "l2", "l3", "l4"}), f"{here}.ladder")
        return _guarded(here, lambda: TeachingQuestion(
            identity, claim, _text(item, "text", here), _text(ladder, "l1", f"{here}.ladder"), _text(ladder, "l2", f"{here}.ladder"),
            _text(ladder, "l3", f"{here}.ladder"), _text(ladder, "l4", f"{here}.ladder"), _text(item, "explanation", here),
            _text(item, "acknowledge", here), _text(item, "redirect", here)))
    if usage == "assessment":
        _known(item, frozenset({"id", "claim", "usage", "format", "text", "options"}), where)
        fmt = _enum(Format, item.get("format"), f"{here}.format", "is explain or choice")
        options = []
        for option in _items(item, "options", here):
            _known(option, frozenset({"id", "text", "correct"}), f"{here}.options")
            option_id, o_where = _identified(option, f"{here}.options")
            correct = option.get("correct")
            if not isinstance(correct, bool):
                raise ContentError(f"{o_where}.correct", "is true or false")
            options.append(_guarded(o_where, partial(Option, option_id, _text(option, "text", o_where), correct)))
        return _guarded(here, lambda: AssessmentQuestion(identity, claim, fmt, _text(item, "text", here), tuple(options)))
    raise ContentError(f"{here}.usage", "is teaching or assessment")


def _material(item: dict[str, object], name: str) -> Material:
    _known(item, frozenset({"id", "question", "usage", "kind", "text", "locator"}), f"{name}.materials")
    identity, where = _identified(item, f"{name}.materials")
    usage = _enum(Usage, item.get("usage"), f"{where}.usage", "is scaffold or explanation")
    kind = _enum(MaterialKind, item.get("kind"), f"{where}.kind", "is excerpt, example, analogy or counter_example")
    locator = item.get("locator")
    if locator is not None and not isinstance(locator, str):
        raise ContentError(f"{where}.locator", "is not text")
    return _guarded(where, lambda: Material(identity, _required(item, "question", where), usage, kind, _text(item, "text", where), locator))


def _fallbacks(document: Mapping[str, object], name: str) -> Fallbacks:
    where = f"{name}.fallbacks"
    mapping = _mapping(document.get("fallbacks", {}), where)
    _known(mapping, frozenset({"frame", "probe", "summarise", "wrap_up", "re_engage"}), where)
    return _guarded(where, lambda: Fallbacks(**{key: _text(mapping, key, where) for key in mapping}))


def _draft_ref(document: Mapping[str, object], name: str) -> DraftRef | None:
    if document.get("draft_ref") is None:
        return None
    where = f"{name}.draft_ref"
    mapping = _mapping(document["draft_ref"], where)
    _known(mapping, frozenset({"route", "config_hash", "request_hash"}), where)
    return _guarded(where, lambda: DraftRef(
        _text(mapping, "route", where), _text(mapping, "config_hash", where), _text(mapping, "request_hash", where)))


def _for_minors(document: Mapping[str, object], name: str) -> bool | None:
    value = document.get("for_minors")
    if value is None:
        return None
    if not isinstance(value, bool):
        raise ContentError(f"{name}.for_minors", "is true or false")
    return value


def parse_inquiry(text: str, name: str) -> InquiryDocument:
    """An inquiry file's text as an `InquiryDocument`; `name` is the file's name, for errors."""
    try:
        loaded = load(text)
    except YamlError as problem:
        raise ContentError(name, str(problem)) from None
    document = _mapping(loaded, name)
    _known(document, INQUIRY_KEYS, name)
    inquiry_id = _required(document, "inquiry", name)
    _guarded(f"{name}.inquiry", lambda: require_slug(inquiry_id, "an inquiry id"))
    content = _guarded(name, lambda: InquiryContent(
        title=_text(document, "title", name),
        for_minors=_for_minors(document, name),
        source=_source(document, name),
        concepts=_concepts(document, name),
        claims=tuple(_claim(item, name) for item in _items(document, "claims", name)),
        questions=tuple(_question(item, name) for item in _items(document, "questions", name)),
        materials=tuple(_material(item, name) for item in _items(document, "materials", name)),
        prerequisites=_texts(document, "prerequisites", name),
        fallbacks=_fallbacks(document, name),
    ))
    draft_ref = _draft_ref(document, name)
    mark = document.get("authorship")
    if mark is not None and mark not in (Authorship.AI_DRAFTED.value, Authorship.PERSON.value):
        raise ContentError(f"{name}.authorship", "is ai-drafted or person")
    persons = frozenset(_texts(document, "person_units", name))
    known = {unit.unit_id for unit in content.units}
    if any(unit_id not in known for unit_id in persons):
        raise ContentError(f"{name}.person_units", "names a unit that the inquiry does not have")
    drafted = mark == Authorship.AI_DRAFTED.value
    if drafted and draft_ref is None:
        raise ContentError(f"{name}.draft_ref", "is required when the file is ai-drafted")
    authorship = tuple(
        UnitAuthor(unit.unit_id, Authorship.AI_DRAFTED, draft_ref)
        if drafted and unit.unit_id not in persons else UnitAuthor(unit.unit_id, Authorship.PERSON)
        for unit in content.units
    )
    return InquiryDocument(name, inquiry_id, content, authorship, draft_ref)


# --- a course file -----------------------------------------------------------------------------------------------------------


def parse_course(text: str, name: str) -> CourseDocument:
    try:
        loaded = load(text)
    except YamlError as problem:
        raise ContentError(name, str(problem)) from None
    document = _mapping(loaded, name)
    _known(document, frozenset({"course", "inquiries", "prerequisites"}), name)
    course_id = _required(document, "course", name)
    pairs = []
    for index, pair in enumerate(_list(document.get("prerequisites", []), f"{name}.prerequisites"), start=1):
        items = _list(pair, f"{name}.prerequisites[{index}]")
        if len(items) != 2 or not all(isinstance(item, str) for item in items):
            raise ContentError(f"{name}.prerequisites[{index}]", "is not a pair [first, then]")
        pairs.append((str(items[0]), str(items[1])))
    inquiries = _texts(document, "inquiries", name)

    def checked() -> CourseDocument:
        Course(course_id)  # the ids are what the course aggregate takes: a bad one is a file error, not an exception in the import
        for member in inquiries:
            AddInquiry(member, 0)
        for first, then in pairs:
            AddPrerequisite(first, then)
        return CourseDocument(name, course_id, inquiries, tuple(pairs))

    return _guarded(name, checked)


# --- a directory -------------------------------------------------------------------------------------------------------------


def read_file(path: Path) -> InquiryDocument | CourseDocument:
    """One authoring file, inquiry or course by its key."""
    if path.is_symlink() or not path.is_file():
        raise ContentError(path.name, "is not a regular file")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise ContentError(path.name, "cannot be read as UTF-8 text") from None
    try:
        loaded = load(text)
    except YamlError as problem:
        raise ContentError(path.name, str(problem)) from None
    if isinstance(loaded, dict) and "inquiry" in loaded and "course" not in loaded:
        return parse_inquiry(text, path.name)
    if isinstance(loaded, dict) and "course" in loaded and "inquiry" not in loaded:
        return parse_course(text, path.name)
    raise ContentError(path.name, "is neither an inquiry file nor a course file")


def read_documents(location: Path) -> tuple[list[InquiryDocument], list[CourseDocument], list[str]]:
    """The inquiry and course files of a directory (or the one file given), sorted by name, and the names of the proposal files skipped:
    a proposal is imported only when it is named on its own."""
    if location.is_file():
        found = [read_file(location)]
        skipped: list[str] = []
    else:
        names = sorted(path.name for path in location.iterdir() if path.suffix in (".yaml", ".yml"))
        skipped = [name for name in names if PROPOSAL.fullmatch(name)]
        found = [read_file(location / name) for name in names if name not in skipped]
    inquiries = [document for document in found if isinstance(document, InquiryDocument)]
    courses = [document for document in found if isinstance(document, CourseDocument)]
    seen: set[str] = set()
    for inquiry in inquiries:
        if inquiry.inquiry_id in seen:
            raise ContentError(inquiry.name, "names an inquiry that another file names too")
        seen.add(inquiry.inquiry_id)
    return inquiries, courses, skipped


# --- writing -----------------------------------------------------------------------------------------------------------------


def _quote(text: str) -> str:
    """A double-quoted scalar in the subset `yaml_lite` reads: only `\\`, `"`, newline, tab and carriage return are escaped."""
    if any(unicodedata.category(char) in ("Cc", "Cs") and char not in "\n\t\r" for char in text):
        raise ValueError("a text holds a control character that the authoring format cannot carry")
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")
    return f'"{escaped}"'


def _flow(items: tuple[str, ...]) -> str:
    return "[" + ", ".join(_quote(item) for item in items) + "]"


def _spec_lines(spec: TermSpec, indent: str, lead: str) -> list[str]:
    lines = [f"{indent}{lead}forms: {_flow(spec.forms)}"]
    if spec.allow_patterns:
        lines.append(f"{indent}{' ' * len(lead)}allow_patterns: {_flow(spec.allow_patterns)}")
    return lines


def dump_inquiry(
    content: InquiryContent, inquiry_id: str, authorship: tuple[UnitAuthor, ...], draft_ref: DraftRef | None = None, header: str = "",
) -> str:
    """The text of an inquiry file for `content`: the same format `parse_inquiry` reads, with the authorship marks of `authorship`."""
    drafted = [author for author in authorship if author.authorship is Authorship.AI_DRAFTED]
    persons = sorted(author.unit_id for author in authorship if author.authorship is Authorship.PERSON)
    if drafted and draft_ref is None:
        raise ValueError("a file with drafted units needs the draft reference")
    out = [f"# {line}" if line else "#" for line in header.splitlines()]
    out += [f"inquiry: {inquiry_id}", f"title: {_quote(content.title)}"]
    if content.for_minors is not None:
        out.append(f"for_minors: {'true' if content.for_minors else 'false'}")
    out += ["source:", f"  provider: {_quote(content.source.provider)}", f"  licence: {_quote(content.source.licence)}"]
    origin = content.source.origin
    if origin is not None:
        out += [
            "  origin:", f"    system: {_quote(origin.system)}", f"    document_id: {_quote(origin.document_id)}",
            f"    name: {_quote(origin.name)}", f"    modified_at: {_quote(origin.modified_at.isoformat())}",
            f"    content_hash: {_quote(origin.content_hash)}",
        ]
    if drafted:
        out.append("authorship: ai-drafted")
        if persons:
            out += ["person_units:", *[f"  - {_quote(unit_id)}" for unit_id in persons]]
        assert draft_ref is not None
        out += ["draft_ref:", f"  route: {_quote(draft_ref.route)}", f"  config_hash: {_quote(draft_ref.config_hash)}",
                f"  request_hash: {_quote(draft_ref.request_hash)}"]
    out.append("concepts:")
    for concept in content.concepts:
        out += [f"  - id: {concept.concept_id}", f"    label: {_quote(concept.label)}"]
    out.append("claims:")
    for claim in content.claims:
        out += [
            f"  - id: {claim.claim_id}", f"    concepts: {_flow(claim.concepts)}", f"    statement: {_quote(claim.statement)}",
            "    rubric:",
        ]
        for element in claim.rubric:
            out += [f"      - id: {element.element_id}", f"        description: {_quote(element.description)}", "        accepts:"]
            for spec in element.accepts:
                out += _spec_lines(spec, "          ", "- ")
        out.append("    concealed:")
        for spec in claim.concealed:
            out += _spec_lines(spec, "      ", "- ")
        out.append("    misconceptions:")
        for misconception in claim.misconceptions:
            out += [f"      - id: {misconception.misconception_id}", f"        description: {_quote(misconception.description)}"]
            if misconception.trigger is not None:
                out.append("        trigger:")
                out += _spec_lines(misconception.trigger, "          ", "")
            out += [f"        probe: {_quote(misconception.probe)}", f"        challenge: {_quote(misconception.challenge)}"]
    out.append("questions:")
    for question in content.questions:
        if isinstance(question, TeachingQuestion):
            out += [
                f"  - id: {question.question_id}", f"    claim: {question.claim_id}", "    usage: teaching",
                f"    text: {_quote(question.text)}", "    ladder:", f"      l1: {_quote(question.l1)}", f"      l2: {_quote(question.l2)}",
                f"      l3: {_quote(question.l3)}", f"      l4: {_quote(question.l4)}", f"    explanation: {_quote(question.explanation)}",
                f"    acknowledge: {_quote(question.acknowledge)}", f"    redirect: {_quote(question.redirect)}",
            ]
        else:
            out += [
                f"  - id: {question.question_id}", f"    claim: {question.claim_id}", "    usage: assessment",
                f"    format: {question.format.value}", f"    text: {_quote(question.text)}",
            ]
            if question.options:
                out.append("    options:")
                for option in question.options:
                    out += [
                        f"      - id: {option.option_id}", f"        text: {_quote(option.text)}",
                        f"        correct: {'true' if option.correct else 'false'}",
                    ]
    out.append("materials:")
    for material in content.materials:
        out += [
            f"  - id: {material.material_id}", f"    question: {material.question_id}", f"    usage: {material.usage.value}",
            f"    kind: {material.kind.value}",
        ]
        if material.locator is not None:
            out.append(f"    locator: {_quote(material.locator)}")
        out.append(f"    text: {_quote(material.text)}")
    out.append(f"prerequisites: {_flow(content.prerequisites)}")
    out.append("fallbacks:")
    out += [f"  {key}: {_quote(value)}" for key, value in content.fallbacks.items()]
    return "\n".join(out) + "\n"


# --- completing the provenance of a file -------------------------------------------------------------------------------------


def _same_time(written: str, moment: datetime) -> bool:
    """Whether a scalar of a file (`"2026-10-05T05:18:37.492Z"`) is the instant `moment`."""
    try:
        return datetime.fromisoformat(written.strip().strip("\"'")) == moment
    except ValueError:
        return False


def stamp_origin(text: str, origin: Provenance, name: str = "the file") -> str:
    """The text of an inquiry file with the `name`, `modified_at` and `content_hash` of its `source.origin` replaced by those of `origin`
    and nothing else changed (comments and layout stay). The `document_id` is the file's own: the caller took `origin` from the essay it
    names."""
    lines = text.split("\n")
    start = next((index for index, line in enumerate(lines) if line.rstrip() == "  origin:"), None)
    if start is None:
        raise ContentError(f"{name}.source.origin", "is required")
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end].startswith("    ")):
        end += 1
    values = {"name": origin.name, "modified_at": origin.modified_at.isoformat(), "content_hash": origin.content_hash}
    done: set[str] = set()
    for index in range(start + 1, end):
        match = re.fullmatch(r"    (name|modified_at|content_hash):(.*)", lines[index])
        if match is None or match[1] in done:
            continue
        done.add(match[1])
        if match[1] == "modified_at" and _same_time(match[2], origin.modified_at):
            continue  # the same instant written another way (`Z` for `+00:00`): the file's own spelling stays
        lines[index] = f"    {match[1]}: {_quote(values[match[1]])}"
    if done != set(values):
        raise ContentError(f"{name}.source.origin", "lacks name, modified_at or content_hash")
    return "\n".join(lines)


# --- the drafting step's output directory ------------------------------------------------------------------------------------


class DirectorySink:
    """Writes the draft files of the drafting step into a directory (`content/inquiries/drafts/`): `<inquiry id>.yaml` for a first draft,
    `<inquiry id>.proposal-<8 hex>.yaml` for a proposal beside it. A file that exists is never overwritten."""

    def __init__(self, directory: Path) -> None:
        self._directory = Path(directory)

    def exists(self, name: str) -> bool:
        return (self._directory / name).exists()

    def write(self, inquiry_id: str, draft: InquiryDraft, proposal_of: str | None = None) -> str:
        if not is_slug(inquiry_id) or (proposal_of is not None and re.fullmatch(r"[0-9a-f]{8}", proposal_of) is None):
            raise ValueError("a draft file is named by an inquiry slug and, for a proposal, eight hexadecimal digits")
        name = f"{inquiry_id}.yaml" if proposal_of is None else f"{inquiry_id}.proposal-{proposal_of}.yaml"
        if proposal_of is None:
            header = "DRAFT written by the drafting step (authorship ai-drafted): not reviewed, not approved, not published."
        else:
            header = (f"PROPOSAL for {inquiry_id}: the essay changed; compare with {inquiry_id}.yaml. Nothing was replaced; "
                      "import this file by its own name to use it.")
        text = dump_inquiry(draft.content, inquiry_id, draft.authorship, draft.draft_ref, header)
        self._directory.mkdir(parents=True, exist_ok=True)
        with (self._directory / name).open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return name


def write_atomically(path: Path, text: str) -> None:
    """Replace a file's text through a temporary file in the same directory, so that a reader never sees a half-written file."""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temporary, path)
