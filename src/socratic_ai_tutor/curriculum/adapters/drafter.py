"""The drafting step (specs/003-curriculum T112, FR-CUR-16, CUR-D31, contracts/knowledge-base-importer.md section 5).

`ModelDrafter` proposes an inquiry content from one essay through a `SyncModelPort` on the route `curriculum.draft`: a versioned system
prompt (`prompts/<version>.md`), the essay body in the user turn and the JSON schema of a draft. The route carries no learner data, so no
`permit` is given. The reply's text is untrusted input (constitution IV): `decode_draft` is a **total** function of it, a content or a
`DraftError` that names a field and never quotes a value, and the drafter turns every refusal into a typed `DraftingFailure`. The model
cannot name a reviewer, an approval, a status, an authorship, a source or `for_minors`: the schema has no such field and the decoder
refuses one. The drafter marks every unit `ai-drafted` with the call's `DraftRef`; the importer, not the drafter, sets the provenance.

This module imports nothing of the workflow, the approval, the importer or the file adapters: the drafting step has no path to approval
(an import-linter contract of `009-platform` and `tests/unit/curriculum/test_architecture.py` hold it). It is not imported by `cli.py`.

`ReplayModelPort` and `RecordingModelPort` are the record and replay of the contract. They write and read the platform's recording file
(`<request hash>.json`, format `socratic_ai_tutor.model-recording/1`, no prompt in it), so the platform's own replay reads the same files.
Recording happens only when `SOCRATIC_AI_TUTOR_RECORD_DRAFTS=1` is set; a live call never happens in CI.
"""

from __future__ import annotations

import json
import os
import unicodedata
from collections.abc import Callable, Mapping
from functools import partial
from importlib import resources
from pathlib import Path
from types import MappingProxyType
from typing import Any, TypeVar

from socratic_ai_tutor.platform.contracts import FailureKind, ModelFailure, ModelReply, ModelRequest, SyncModelPort, Usage
from socratic_ai_tutor.platform.contracts.model import Permit, request_hash
from socratic_ai_tutor.shared.lexicon import TermSpec

from ..application.ports import DraftingFailure, DraftingReason, InquiryDraft, KbText
from ..domain.content import IN_HOUSE, DraftRef, Format, MaterialKind, Source
from ..domain.content import Usage as AssetUsage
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
    ai_drafted,
)

ROUTE = "curriculum.draft"
ROUTE_MODEL = "claude-opus-5-5"
ROUTE_OPTIONS: Mapping[str, object] = MappingProxyType({
    # What the composition root gives the platform gateway for this route: `RouteSpec.of(entry, ROUTE, ROUTE_MODEL, **ROUTE_OPTIONS)` (009
    # T150, PLT-D13). The route carries no learner data (`learner_data` False: no permit is asked, the essays are the owner's own content),
    # so it needs no consent scope, but it still sends to a processor entry whose hash it carries; that entry, the retention terms and the
    # answer to CUR-Q15 / PLT-Q18 (may essay text go to the provider) are the owner's, so no entry is declared here and no composition root
    # builds this route yet: the drafter runs on recordings until then.
    "effort": "high", "structured": True, "learner_data": False, "purpose": "research", "fallbacks": False, "cache": True,
    "max_tokens": 16_000, "timeout_s": 180.0, "connect_timeout_s": 5.0,
})
PROMPT_VERSION = "draft_inquiry_v1"
RECORD_VARIABLE = "SOCRATIC_AI_TUTOR_RECORD_DRAFTS"
RECORDING_FORMAT = "socratic_ai_tutor.model-recording/1"
ESSAY_OPEN, ESSAY_CLOSE = "<essay>", "</essay>"
MAX_ESSAY_CHARS = 150_000

T = TypeVar("T")


def _strings(description: str) -> dict[str, object]:
    return {"type": "string", "description": description}


def _list(items: Mapping[str, object]) -> dict[str, object]:
    return {"type": "array", "items": dict(items)}


def _object(properties: Mapping[str, object], required: tuple[str, ...] = ()) -> dict[str, object]:
    return {"type": "object", "properties": dict(properties), "required": list(required), "additionalProperties": False}


_TERM = _object({"forms": _list({"type": "string"}), "allow_patterns": _list({"type": "string"})}, ("forms",))
_ID = {"type": "string", "description": "a slug: lower-case letters, digits, dot, underscore, hyphen"}
DRAFT_SCHEMA: dict[str, object] = _object({
    "title": _strings("a short title"),
    "concepts": _list(_object({"id": _ID, "label": _strings("a few words")}, ("id", "label"))),
    "claims": _list(_object({
        "id": _ID,
        "concepts": _list({"type": "string"}),
        "statement": _strings("what the claim says"),
        "rubric": _list(_object({"id": _ID, "description": _strings("what the learner's words must cover"), "accepts": _list(_TERM)},
                                ("id", "description", "accepts"))),
        "concealed": _list(_TERM),
        "misconceptions": _list(_object({
            "id": _ID, "description": _strings("the error"), "trigger": _TERM, "probe": _strings("a question"),
            "challenge": _strings("a counter-example"),
        }, ("id", "description", "trigger", "probe", "challenge"))),
    }, ("id", "concepts", "statement", "rubric", "concealed"))),
    "questions": _list(_object({
        "id": _ID,
        "claim": _ID,
        "usage": {"type": "string", "enum": ["teaching", "assessment"]},
        "text": _strings("the question"),
        "ladder": _object({name: {"type": "string"} for name in ("l1", "l2", "l3", "l4")}, ("l1", "l2", "l3", "l4")),
        "explanation": {"type": "string"},
        "acknowledge": {"type": "string"},
        "redirect": {"type": "string"},
        "format": {"type": "string", "enum": ["explain", "choice"]},
        "options": _list(_object({"id": _ID, "text": {"type": "string"}, "correct": {"type": "boolean"}}, ("id", "text", "correct"))),
    }, ("id", "claim", "usage", "text"))),
    "materials": _list(_object({
        "id": _ID,
        "question": _ID,
        "usage": {"type": "string", "enum": ["scaffold", "explanation"]},
        "kind": {"type": "string", "enum": [kind.value for kind in MaterialKind]},
        "text": {"type": "string"},
        "locator": {"type": "string"},
    }, ("id", "question", "usage", "kind", "text"))),
    "prerequisites": _list({"type": "string"}),
    "fallbacks": _object({name: {"type": "string"} for name in ("frame", "probe", "summarise", "wrap_up", "re_engage")}),
}, ("title", "concepts", "claims", "questions"))
"""The JSON schema of a draft, given as `schema` of the request. Every object is closed: a reply with another field is refused."""


def load_prompt(version: str = PROMPT_VERSION) -> str:
    """The system prompt of a version, from the adapters' `prompts/` folder. A version with no file is a configuration error."""
    if not version.replace("_", "").isalnum():
        raise ValueError("a prompt version is letters, digits and underscores")
    return resources.files(__package__).joinpath("prompts", f"{version}.md").read_text(encoding="utf-8")


# --- the total decoder --------------------------------------------------------------------------------------------------------


class DraftError(ValueError):
    """A reply that is not a draft: `where` names the field (`claims[2].rubric[1].accepts`) and `reason` what is wrong; never a value."""

    def __init__(self, where: str, reason: str) -> None:
        super().__init__(f"{where}: {reason}")
        self.where = where
        self.reason = reason


def _no_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    found: dict[str, object] = {}
    for key, value in pairs:
        if key in found:
            raise DraftError("reply", "names a field twice")
        found[key] = value
    return found


def _object_of(value: object, where: str, allowed: frozenset[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DraftError(where, "is not an object")
    for key in value:
        if key not in allowed:
            raise DraftError(where, "has a field the schema does not name")
    return value


def _array(parent: Mapping[str, Any], key: str, where: str) -> list[Any]:
    value = parent.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise DraftError(f"{where}.{key}", "is not a list")
    return value


def _clean(value: str, where: str) -> str:
    for char in value:
        if unicodedata.category(char) in ("Cc", "Cs") and char not in "\n\t\r":
            raise DraftError(where, "holds a control character")
    return unicodedata.normalize("NFC", value)


def _text(parent: Mapping[str, Any], key: str, where: str) -> str:
    value = parent.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DraftError(f"{where}.{key}", "is not text")
    return _clean(value, f"{where}.{key}")


def _strs(parent: Mapping[str, Any], key: str, where: str) -> tuple[str, ...]:
    return tuple(_clean(item, f"{where}.{key}") if isinstance(item, str) else _bad(f"{where}.{key}", "is not a list of texts")
                 for item in _array(parent, key, where))


def _bad(where: str, reason: str) -> Any:
    raise DraftError(where, reason)


def _guard(where: str, build: Callable[[], T]) -> T:
    try:
        return build()
    except DraftError:
        raise
    except ValueError as problem:
        raise DraftError(where, str(problem)) from None


def _term(value: object, where: str) -> TermSpec:
    item = _object_of(value, where, frozenset({"forms", "allow_patterns"}))
    forms, allow = _strs(item, "forms", where), _strs(item, "allow_patterns", where)
    return _guard(where, lambda: TermSpec(forms, allow))


def _terms(parent: Mapping[str, Any], key: str, where: str) -> tuple[TermSpec, ...]:
    return tuple(_term(item, f"{where}.{key}[{n}]") for n, item in enumerate(_array(parent, key, where), start=1))


def _items(parent: Mapping[str, Any], key: str, where: str, allowed: frozenset[str]) -> list[tuple[dict[str, Any], str]]:
    found = []
    for n, raw in enumerate(_array(parent, key, where), start=1):
        item = _object_of(raw, f"{where}.{key}[{n}]", allowed)
        identity = item.get("id")
        found.append((item, f"{where}.{key}[{n}]" if not isinstance(identity, str) else f"{where}.{key}.{_shown(identity)}"))
    return found


def _shown(identity: str) -> str:
    return identity if identity and len(identity) <= 100 and all(c.isalnum() or c in "._-" for c in identity) else "?"


def _identity(item: Mapping[str, Any], where: str) -> str:
    identity = item.get("id")
    if not isinstance(identity, str) or not identity:
        raise DraftError(f"{where}.id", "is required")
    return identity


def _claim(item: dict[str, Any], where: str) -> Claim:
    rubric = []
    for element, here in _items(item, "rubric", where, frozenset({"id", "description", "accepts"})):
        accepts = _terms(element, "accepts", here)
        rubric.append(_guard(here, partial(RubricElement, _identity(element, here), _text(element, "description", here), accepts)))
    misconceptions = []
    for entry, here in _items(item, "misconceptions", where, frozenset({"id", "description", "trigger", "probe", "challenge"})):
        trigger = _term(entry["trigger"], f"{here}.trigger") if entry.get("trigger") is not None else None
        misconceptions.append(_guard(here, partial(
            Misconception, _identity(entry, here), _text(entry, "description", here), trigger, _text(entry, "probe", here),
            _text(entry, "challenge", here))))
    concealed = _terms(item, "concealed", where)
    return _guard(where, partial(Claim, _identity(item, where), _strs(item, "concepts", where), _text(item, "statement", where),
                                 tuple(rubric), concealed, tuple(misconceptions)))


_QUESTION_KEYS = frozenset({"id", "claim", "usage", "text", "ladder", "explanation", "acknowledge", "redirect", "format", "options"})


def _question(item: dict[str, Any], where: str) -> TeachingQuestion | AssessmentQuestion:
    identity, claim, usage = _identity(item, where), _text(item, "claim", where), item.get("usage")
    if usage == "teaching":
        if item.get("format") is not None or item.get("options") is not None:
            raise DraftError(where, "is a teaching question with a format or options")
        ladder = _object_of(item.get("ladder") or {}, f"{where}.ladder", frozenset({"l1", "l2", "l3", "l4"}))
        l1, l2, l3, l4 = (_text(ladder, name, f"{where}.ladder") for name in ("l1", "l2", "l3", "l4"))
        return _guard(where, partial(
            TeachingQuestion, identity, claim, _text(item, "text", where), l1, l2, l3, l4, _text(item, "explanation", where),
            _text(item, "acknowledge", where), _text(item, "redirect", where)))
    if usage == "assessment":
        if item.get("ladder") is not None or any(item.get(key) is not None for key in ("explanation", "acknowledge", "redirect")):
            raise DraftError(where, "is an assessment question with teaching texts")
        try:
            fmt = Format(str(item.get("format")))
        except ValueError:
            raise DraftError(f"{where}.format", "is explain or choice") from None
        options = []
        for option, here in _items(item, "options", where, frozenset({"id", "text", "correct"})):
            correct = option.get("correct")
            if not isinstance(correct, bool):
                raise DraftError(f"{here}.correct", "is true or false")
            options.append(_guard(here, partial(Option, _identity(option, here), _text(option, "text", here), correct)))
        return _guard(where, partial(AssessmentQuestion, identity, claim, fmt, _text(item, "text", where), tuple(options)))
    raise DraftError(f"{where}.usage", "is teaching or assessment")


def _material(item: dict[str, Any], where: str) -> Material:
    try:
        usage, kind = AssetUsage(str(item.get("usage"))), MaterialKind(str(item.get("kind")))
    except ValueError:
        raise DraftError(where, "has a usage or kind that is not one of the schema's") from None
    locator = item.get("locator")
    if locator is not None and not isinstance(locator, str):
        raise DraftError(f"{where}.locator", "is not text")
    return _guard(where, partial(
        Material, _identity(item, where), _text(item, "question", where), usage, kind, _text(item, "text", where),
        None if locator is None else _clean(locator, f"{where}.locator")))


_TOP = frozenset({"title", "concepts", "claims", "questions", "materials", "prerequisites", "fallbacks"})


def decode_draft(text: str) -> InquiryContent:
    """The inquiry content a model's reply holds, with a placeholder source (the importer sets the real one) and `for_minors` false (a
    reviewer's decision, CUR-D34). A field the reply leaves out is missing: the draft is incomplete and its packet says what. Total: for
    every string it returns a content or raises `DraftError`, never anything else."""
    try:
        if not isinstance(text, str):
            raise DraftError("reply", "is not text")
        try:
            data = json.loads(text, object_pairs_hook=_no_duplicates)
        except (ValueError, RecursionError):
            raise DraftError("reply", "is not JSON") from None
        top = _object_of(data, "reply", _TOP)
        concepts = []
        for item, where in _items(top, "concepts", "reply", frozenset({"id", "label"})):
            concepts.append(_guard(where, partial(Concept, _identity(item, where), _text(item, "label", where))))
        claims = [_claim(item, where) for item, where in _items(top, "claims", "reply", frozenset(
            {"id", "concepts", "statement", "rubric", "concealed", "misconceptions"}))]
        questions = [_question(item, where) for item, where in _items(top, "questions", "reply", _QUESTION_KEYS)]
        materials = [_material(item, where) for item, where in _items(top, "materials", "reply", frozenset(
            {"id", "question", "usage", "kind", "text", "locator"}))]
        names = frozenset({"frame", "probe", "summarise", "wrap_up", "re_engage"})
        fallbacks = _object_of(top.get("fallbacks") or {}, "reply.fallbacks", names)
        return _guard("reply", lambda: InquiryContent(
            _text(top, "title", "reply"), False, Source(IN_HOUSE, IN_HOUSE), tuple(concepts), tuple(claims), tuple(questions),
            tuple(materials), _strs(top, "prerequisites", "reply"),
            Fallbacks(**{name: _text(fallbacks, name, "reply.fallbacks") for name in fallbacks})))
    except DraftError:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, UnicodeError):
        raise DraftError("reply", "is not a draft") from None


# --- the drafter ----------------------------------------------------------------------------------------------------------------

_KINDS: dict[FailureKind, DraftingReason] = {
    FailureKind.NOT_RECORDED: "no_recording",
    FailureKind.REFUSED: "refused",
    FailureKind.TRUNCATED: "too_long",
    FailureKind.BAD_REPLY: "malformed",
}


class ModelDrafter:
    """The `InquiryDrafter` over a `SyncModelPort`: one call per essay, a draft or a typed failure, never an exception."""

    def __init__(self, model: SyncModelPort, prompt_version: str = PROMPT_VERSION) -> None:
        self._model = model
        self._version = prompt_version
        self._prompt = load_prompt(prompt_version)

    @property
    def prompt_version(self) -> str:
        return self._version

    def request_for(self, essay: KbText) -> ModelRequest | None:
        """The request for an essay, or None when the essay is too long to send."""
        if len(essay.body) > MAX_ESSAY_CHARS:
            return None
        return ModelRequest(ROUTE, self._prompt, f"{ESSAY_OPEN}\n{essay.body}\n{ESSAY_CLOSE}", DRAFT_SCHEMA)

    def draft(self, essay: KbText) -> InquiryDraft | DraftingFailure:
        request = self.request_for(essay)
        if request is None:
            return DraftingFailure("too_long")
        reply = self._model.complete(request)
        if isinstance(reply, ModelFailure):
            return DraftingFailure(_KINDS.get(reply.kind, "model_failure"))
        if reply.stop_reason == "refusal":
            return DraftingFailure("refused")
        if reply.stop_reason == "max_tokens":
            return DraftingFailure("too_long")
        try:
            content = decode_draft(reply.text)
            ref = DraftRef(request.route, reply.config_hash, request_hash(request))
        except DraftError:
            return DraftingFailure("malformed")
        except ValueError:
            return DraftingFailure("model_failure")  # a reply with no usable configuration hash names no call
        return InquiryDraft(content, ai_drafted(content, ref), ref)


# --- record and replay ----------------------------------------------------------------------------------------------------------


def recording_to_dict(key: str, route: str, result: ModelReply | ModelFailure) -> dict[str, Any]:
    if isinstance(result, ModelReply):
        usage = result.usage
        body: dict[str, Any] = {
            "kind": "reply", "text": result.text, "model": result.model, "stop_reason": result.stop_reason,
            "config_hash": result.config_hash, "fallback_used": result.fallback_used, "inference_geo": result.inference_geo,
            "usage": {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                      "cache_read_tokens": usage.cache_read_tokens, "cache_write_tokens": usage.cache_write_tokens},
        }
    else:
        body = {"kind": "failure", "failure": result.kind.value, "config_hash": result.config_hash, "http_status": result.http_status,
                "retry_after_s": result.retry_after_s, "error_type": result.error_type}
    return {"format": RECORDING_FORMAT, "request_hash": key, "route": route, "result": body}


def recording_from_dict(data: object) -> ModelReply | ModelFailure:
    """The result a recording file holds; `ValueError` when it is not a recording."""
    try:
        if not isinstance(data, dict) or data.get("format") != RECORDING_FORMAT:
            raise ValueError
        route, body = data["route"], data["result"]
        if body["kind"] == "reply":
            usage = body["usage"]
            return ModelReply(body["text"], body["model"], Usage(usage["input_tokens"], usage["output_tokens"],
                              usage["cache_read_tokens"], usage["cache_write_tokens"]), body["stop_reason"], route, body["config_hash"],
                              body["fallback_used"], body["inference_geo"])
        if body["kind"] == "failure":
            return ModelFailure(FailureKind(body["failure"]), route, body["config_hash"], body["http_status"], body["retry_after_s"],
                                body["error_type"])
        raise ValueError
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("not a model recording") from error


class RecordingRefused(Exception):
    """Recording was asked for without being switched on."""


class ReplayModelPort:
    """Answers a request with the result recorded for its hash, and with `NOT_RECORDED` for any other; never calls a model."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self.missed: list[str] = []

    def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure:
        key = request_hash(request)
        try:
            return recording_from_dict(json.loads((self._directory / f"{key}.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            self.missed.append(key)
            return ModelFailure(FailureKind.NOT_RECORDED, request.route)


class RecordingModelPort:
    """Wraps a port and writes each result as `<request hash>.json` in a directory. Built only when `SOCRATIC_AI_TUTOR_RECORD_DRAFTS` is
    `1` in `environ` (default: the process environment): recording is on the owner's word when the wrapped port is live."""

    def __init__(self, inner: SyncModelPort, directory: Path, environ: Mapping[str, str] | None = None) -> None:
        if (os.environ if environ is None else environ).get(RECORD_VARIABLE) != "1":
            raise RecordingRefused(f"recording is off: set {RECORD_VARIABLE}=1 to record")
        self._inner, self._directory = inner, directory

    def complete(self, request: ModelRequest, *, permit: Permit | None = None) -> ModelReply | ModelFailure:
        result = self._inner.complete(request, permit=permit)
        key = request_hash(request)
        self._directory.mkdir(parents=True, exist_ok=True)
        text = json.dumps(recording_to_dict(key, request.route, result), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        (self._directory / f"{key}.json").write_text(text, encoding="utf-8")
        return result
