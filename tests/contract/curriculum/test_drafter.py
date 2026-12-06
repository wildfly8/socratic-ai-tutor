"""The drafting step against recorded replies of synthetic essays (T112, contracts/knowledge-base-importer.md section 8): a draft or a typed
failure for each, no unit lacks `ai-drafted`, the provenance is the importer's, the decoder is total. No live call, no read of `content/`."""

from __future__ import annotations

import ast
import contextlib
import hashlib
import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.curriculum.adapters import drafter as drafter_module
from socratic_ai_tutor.curriculum.adapters.content_files import dump_inquiry, parse_inquiry
from socratic_ai_tutor.curriculum.adapters.drafter import (
    DRAFT_SCHEMA,
    PROMPT_VERSION,
    ROUTE,
    DraftError,
    ModelDrafter,
    RecordingModelPort,
    RecordingRefused,
    ReplayModelPort,
    decode_draft,
    load_prompt,
)
from socratic_ai_tutor.curriculum.application.ports import DraftingFailure, InquiryDraft
from socratic_ai_tutor.curriculum.domain.content import Authorship, DraftRef
from socratic_ai_tutor.platform.contracts import FailureKind, ModelFailure, ModelReply
from tests.contract.curriculum import draft_fixtures as fx

FROZEN_PROMPT_HASH = "d962cb17fc0bc0fe2e0d3900c9ca66b118b1eda38130ecb3e659615c6f13a4ef"
RECORD = {"SOCRATIC_AI_TUTOR_RECORD_DRAFTS": "1"}


def replay() -> ModelDrafter:
    return ModelDrafter(ReplayModelPort(fx.DIRECTORY))


def valid_text() -> str:
    return (fx.REPLIES / "valid.json").read_text(encoding="utf-8")


def valid() -> dict[str, object]:
    loaded = json.loads(valid_text())
    assert isinstance(loaded, dict)
    return loaded


class Fixed:
    def __init__(self, answer: ModelReply | ModelFailure) -> None:
        self.answer, self.calls, self.permits = answer, [], []

    def complete(self, request, *, permit=None):  # type: ignore[no-untyped-def]
        self.calls.append(request)
        self.permits.append(permit)
        return self.answer


def drafted(text: str) -> InquiryDraft | DraftingFailure:
    return ModelDrafter(Fixed(fx.reply(text))).draft(fx.essay("sampling"))


# --- the recorded replies -------------------------------------------------------------------------------------------------------


def test_the_valid_recording_gives_a_draft_whose_every_unit_is_ai_drafted_with_the_call_named() -> None:
    result = replay().draft(fx.essay("sampling"))
    assert isinstance(result, InquiryDraft)
    assert result.content.title == "Why a small sample can speak for many"
    assert len(result.content.claims) == 2 and len(result.content.questions) == 4
    assert {unit.unit_id for unit in result.content.units} == {author.unit_id for author in result.authorship}
    assert all(author.authorship is Authorship.AI_DRAFTED and author.draft_ref == result.draft_ref for author in result.authorship)
    assert result.draft_ref.route == ROUTE and result.draft_ref.config_hash == fx.CONFIG
    assert result.draft_ref.request_hash != "none"


def test_the_draft_carries_no_provenance_and_is_not_for_minors_so_that_the_importer_and_a_reviewer_decide() -> None:
    result = replay().draft(fx.essay("sampling"))
    assert isinstance(result, InquiryDraft)
    assert result.content.source.origin is None and result.content.for_minors is False


@pytest.mark.parametrize(("name", "reason"), [
    ("malformed", "malformed"), ("refusal", "refused"), ("timeout", "model_failure"), ("unrecorded", "no_recording"),
])
def test_each_other_recording_gives_its_typed_failure(name: str, reason: str) -> None:
    assert replay().draft(fx.essay(name)) == DraftingFailure(reason)  # type: ignore[arg-type]


@pytest.mark.parametrize(("kind", "reason"), [
    (FailureKind.NOT_RECORDED, "no_recording"), (FailureKind.REFUSED, "refused"), (FailureKind.TRUNCATED, "too_long"),
    (FailureKind.BAD_REPLY, "malformed"), (FailureKind.TIMEOUT, "model_failure"), (FailureKind.UNAVAILABLE, "model_failure"),
    (FailureKind.RATE_LIMITED, "model_failure"), (FailureKind.NOT_PERMITTED, "model_failure"), (FailureKind.AUTH, "model_failure"),
    (FailureKind.REJECTED, "model_failure"), (FailureKind.GEO_MISMATCH, "model_failure"), (FailureKind.UNKNOWN_ROUTE, "model_failure"),
    (FailureKind.INTERNAL, "model_failure"),
])
def test_every_failure_kind_maps_to_a_reason(kind: FailureKind, reason: str) -> None:
    model = Fixed(ModelFailure(kind, ROUTE))
    assert ModelDrafter(model).draft(fx.essay("sampling")) == DraftingFailure(reason)  # type: ignore[arg-type]


@pytest.mark.parametrize(("stop", "reason"), [("refusal", "refused"), ("max_tokens", "too_long")])
def test_a_reply_that_says_it_was_refused_or_cut_is_not_used(stop: str, reason: str) -> None:
    assert ModelDrafter(Fixed(fx.reply(valid_text(), stop))).draft(fx.essay("sampling")) == DraftingFailure(reason)  # type: ignore[arg-type]


def test_a_reply_without_a_usable_configuration_hash_names_no_call() -> None:
    for config in ("", "none"):
        answer = ModelReply(valid_text(), "claude-opus-5-5", fx.reply("x").usage, "end_turn", ROUTE, config)
        assert ModelDrafter(Fixed(answer)).draft(fx.essay("sampling")) == DraftingFailure("model_failure")


def test_an_essay_too_long_to_send_is_too_long_and_no_call_is_made() -> None:
    model = Fixed(fx.reply(valid_text()))
    big = fx.essay("sampling")
    big = type(big)(big.document, "x" * (drafter_module.MAX_ESSAY_CHARS + 1), big.content_hash)
    assert ModelDrafter(model).draft(big) == DraftingFailure("too_long") and model.calls == []


def test_the_request_is_on_the_draft_route_with_the_prompt_the_essay_and_the_schema_and_no_permit() -> None:
    model = Fixed(fx.reply(valid_text()))
    drafter = ModelDrafter(model)
    drafter.draft(fx.essay("sampling"))
    (request,) = model.calls
    assert request.route == "curriculum.draft" and model.permits == [None]
    assert request.system_blocks[0].text == load_prompt() and request.schema == DRAFT_SCHEMA
    assert fx.essay("sampling").body in request.user and drafter.prompt_version == PROMPT_VERSION


def test_the_prompt_is_frozen_per_version() -> None:
    digest = hashlib.sha256(load_prompt().encode()).hexdigest()
    assert digest == FROZEN_PROMPT_HASH, "the prompt changed: make a new version file, bump PROMPT_VERSION and freeze its hash"


def test_an_unknown_prompt_version_is_a_configuration_error() -> None:
    with pytest.raises(FileNotFoundError):
        load_prompt("draft_inquiry_v0")
    with pytest.raises(ValueError, match="prompt version"):
        load_prompt("../x")


def test_the_schema_closes_every_object_and_names_no_authority() -> None:
    def objects(node: object) -> list[dict[str, object]]:
        found: list[dict[str, object]] = []
        if isinstance(node, dict):
            if node.get("type") == "object":
                found.append(node)
            for value in node.values():
                found += objects(value)
        elif isinstance(node, list):
            for value in node:
                found += objects(value)
        return found

    assert all(item["additionalProperties"] is False for item in objects(DRAFT_SCHEMA))
    names = json.dumps(DRAFT_SCHEMA)
    for forbidden in ("reviewer", "approv", "status", "authorship", "draft_ref", "for_minors", "source", "publish"):
        assert forbidden not in names
    assert len(names) <= 20_000


# --- the decoder ----------------------------------------------------------------------------------------------------------------


def test_what_the_decoder_accepts_can_be_written_as_an_inquiry_file_and_read_back() -> None:
    content = decode_draft(valid_text())
    result = replay().draft(fx.essay("sampling"))
    assert isinstance(result, InquiryDraft)
    text = dump_inquiry(content, "sampling", result.authorship, result.draft_ref)
    assert parse_inquiry(text, "sampling.yaml").content == content


def test_a_missing_field_is_a_missing_field_and_not_a_failure() -> None:
    content = decode_draft(json.dumps({"title": "T", "concepts": [{"id": "a", "label": "A"}]}))
    assert content.claims == () and content.questions == () and content.fallbacks.frame == ""
    assert decode_draft("{}").title == ""
    assert decode_draft('{"title": null, "claims": null}').claims == ()


@pytest.mark.parametrize("field", ["reviewer", "approved", "status", "authorship", "draft_ref", "for_minors", "source", "person_units"])
def test_the_model_cannot_name_a_reviewer_an_approval_a_status_or_any_such_field(field: str) -> None:
    data = valid()
    data[field] = True
    with pytest.raises(DraftError) as raised:
        decode_draft(json.dumps(data))
    assert raised.value.where == "reply"
    nested = valid()
    nested["claims"][0][field] = "x"  # type: ignore[index]
    with pytest.raises(DraftError):
        decode_draft(json.dumps(nested))


def edit(path: tuple[object, ...], value: object) -> str:
    data = valid()
    node: object = data
    for step in path[:-1]:
        node = node[step]  # type: ignore[index]
    node[path[-1]] = value  # type: ignore[index]
    return json.dumps(data)


@pytest.mark.parametrize(("text", "where"), [
    ("", "reply"), ("[]", "reply"), ("3", "reply"), ("null", "reply"), ('{"a": 1, "a": 2}', "reply"), ("{'a': 1}", "reply"),
    ("[" * 100_000, "reply"), ('{"title": "\\ud800"}', "reply.title"), ('{"title": "a\\u0000b"}', "reply.title"),
    (edit(("title",), 3), "reply.title"),
    (edit(("claims",), {}), "reply.claims"),
    (edit(("claims", 0, "id"), "Not A Slug"), "reply.claims.?"),
    (edit(("claims", 0, "id"), None), "reply.claims[1].id"),
    (edit(("claims", 0, "concealed"), [{"forms": []}]), "reply.claims.chance-selection.concealed[1]"),
    (edit(("claims", 0, "concealed"), [{"forms": ["\ud55c\uae00"]}]), "reply.claims.chance-selection.concealed[1]"),
    (edit(("claims", 0, "concealed"), [{"forms": [3]}]), "reply.claims.chance-selection.concealed[1].forms"),
    (edit(("questions", 0, "usage"), "quiz"), "reply.questions.q-chance.usage"),
    (edit(("questions", 2, "format"), "essay"), "reply.questions.a-choice.format"),
    (edit(("questions", 2, "options", 0, "correct"), "yes"), "reply.questions.a-choice.options.o1.correct"),
    (edit(("questions", 0, "format"), "explain"), "reply.questions.q-chance"),
    (edit(("questions", 2, "ladder"), {"l1": "x", "l2": "y", "l3": "z", "l4": "w"}), "reply.questions.a-choice"),
    (edit(("questions", 0, "ladder", "l5"), "x"), "reply.questions.q-chance.ladder"),
    (edit(("materials", 0, "kind"), "poem"), "reply.materials.m-magazine"),
    (edit(("materials", 0, "locator"), 4), "reply.materials.m-magazine.locator"),
    (edit(("fallbacks", "frame"), 4), "reply.fallbacks.frame"),
    (edit(("fallbacks", "extra"), "x"), "reply.fallbacks"),
    (edit(("prerequisites",), ["Bad Id"]), "reply"),
])
def test_a_reply_outside_the_contract_is_refused_naming_the_field(text: str, where: str) -> None:
    with pytest.raises(DraftError) as raised:
        decode_draft(text)
    assert raised.value.where == where
    assert drafted(text) == DraftingFailure("malformed")


def test_a_refusal_never_quotes_a_value() -> None:
    with pytest.raises(DraftError) as raised:
        decode_draft(edit(("claims", 0, "id"), "SECRET Value"))
    assert "SECRET" not in str(raised.value)


@settings(max_examples=300, deadline=None)
@given(st.text())
def test_the_decoder_is_total_on_any_text(text: str) -> None:
    with contextlib.suppress(DraftError):
        decode_draft(text)


@settings(max_examples=200, deadline=None)
@given(st.recursive(st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=8),
                    lambda learners: st.lists(learners, max_size=4) | st.dictionaries(st.sampled_from(
                        ["title", "concepts", "claims", "id", "label", "usage", "questions", "forms", "fallbacks", "x"]), learners, max_size=4),
                    max_leaves=25))
def test_the_decoder_is_total_on_any_json_value(value: object) -> None:
    with contextlib.suppress(DraftError):
        decode_draft(json.dumps(value))


@settings(max_examples=150, deadline=None)
@given(st.text(max_size=40))
def test_a_text_the_decoder_accepts_survives_the_authoring_file(text: str) -> None:
    data = valid()
    data["title"] = text
    try:
        content = decode_draft(json.dumps(data))
    except DraftError:
        return
    result = replay().draft(fx.essay("sampling"))
    assert isinstance(result, InquiryDraft)
    ref = DraftRef(ROUTE, "c", "r")
    authorship = result.authorship
    assert parse_inquiry(dump_inquiry(content, "t", authorship, ref), "t.yaml").content == content


# --- record and replay ----------------------------------------------------------------------------------------------------------


def test_the_committed_recordings_are_what_the_generator_makes(tmp_path: Path) -> None:
    fx.make(tmp_path)
    made = {path.name: path.read_text(encoding="utf-8") for path in tmp_path.glob("*.json")}
    kept = {path.name: path.read_text(encoding="utf-8") for path in fx.DIRECTORY.glob("*.json")}
    assert made == kept and len(kept) == 4, "regenerate: PYTHONPATH=. python -m tests.contract.curriculum.draft_fixtures"


def test_recording_is_off_unless_switched_on(tmp_path: Path) -> None:
    for environ in ({}, {"SOCRATIC_AI_TUTOR_RECORD_DRAFTS": "0"}, {"SOCRATIC_AI_TUTOR_RECORD_DRAFTS": "true"}):
        with pytest.raises(RecordingRefused):
            RecordingModelPort(Fixed(fx.reply("x")), tmp_path, environ)
    RecordingModelPort(Fixed(fx.reply("x")), tmp_path, RECORD)


def test_a_recording_holds_the_reply_and_no_prompt(tmp_path: Path) -> None:
    port = RecordingModelPort(Fixed(fx.reply(valid_text())), tmp_path, RECORD)
    ModelDrafter(port).draft(fx.essay("sampling"))
    (path,) = tmp_path.glob("*.json")
    text = path.read_text(encoding="utf-8")
    assert fx.essay("sampling").body not in text and load_prompt()[:80] not in text


def test_a_replay_answers_only_what_was_recorded_and_notes_what_it_missed(tmp_path: Path) -> None:
    port = ReplayModelPort(fx.DIRECTORY)
    ModelDrafter(port).draft(fx.essay("unrecorded"))
    assert len(port.missed) == 1
    broken = tmp_path / ("0" * 64 + ".json")
    broken.write_text("not json", encoding="utf-8")
    assert isinstance(ReplayModelPort(tmp_path).complete(ModelDrafter(port).request_for(fx.essay("sampling")), permit=None), ModelFailure)  # type: ignore[arg-type]


def test_the_recordings_are_readable_by_the_platforms_own_replay() -> None:
    from socratic_ai_tutor.platform.adapters.model_recordings import load_recordings

    assert len(load_recordings(fx.DIRECTORY)) == 4


def test_the_drafter_module_has_no_path_to_the_workflow_the_approval_or_the_files() -> None:
    tree = ast.parse(Path(drafter_module.__file__).read_text(encoding="utf-8"))
    imported = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)} | {
        alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    for name in imported:
        assert not any(part in name for part in ("workflow", "importer", "content_files", "memory", "reviewers", "approval")), name


def test_the_command_line_and_the_importer_do_not_import_the_drafter() -> None:
    root = Path(drafter_module.__file__).parent.parent
    for name in ("adapters/cli.py", "application/importer.py", "adapters/content_files.py"):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        modules = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names}
        assert not any(module.endswith("drafter") for module in modules) and "drafter" not in imported, name
