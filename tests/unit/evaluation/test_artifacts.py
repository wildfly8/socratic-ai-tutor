"""EVL-I1 (unit): a referenced version never changes. The concrete cases of specs/007-evaluation invariants.md."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.evaluation.domain.artifacts import (
    Artifact,
    ArtifactKind,
    ArtifactRef,
    ArtifactStatus,
    Edit,
    Freeze,
)
from socratic_ai_tutor.evaluation.domain.canonical import canonical_json, sha256_hex
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.shared.result import Rejection
from tests.unit.evaluation.builders import accepted, apply_all, frozen, rubric_content

REF = ArtifactRef(ArtifactKind.SUITE, "mvp", 1)


def draft(content=None, ref: ArtifactRef = REF) -> Artifact:
    state = Artifact.rehydrate(accepted(Artifact.draft(ref, content if content is not None else {"scenarios": []})))
    assert state is not None
    return state


def test_a_draft_is_created_with_its_content_and_no_hash() -> None:
    state = draft({"b": 1, "a": 2})
    assert (state.ref, state.status, state.frozen_hash, state.forked_from) == (REF, ArtifactStatus.DRAFT, None, None)
    assert state.content == '{"a":2,"b":1}' and state.value == {"a": 2, "b": 1}


def test_the_draft_event_names_the_version_and_carries_the_content() -> None:
    (event,) = accepted(Artifact.draft(REF, {"a": 1}))
    assert event == Event("ArtifactDrafted", {"kind": "suite", "artifact_id": "mvp", "version": 1, "content": {"a": 1}, "forked_from": None})


@pytest.mark.invariant("EVL-I1", "unit")
def test_editing_a_draft_changes_its_content() -> None:
    state = draft({"a": 1})
    edited = apply_all(state, accepted(state.decide(Edit({"a": 2}))))
    assert edited.content == '{"a":2}' and edited.status is ArtifactStatus.DRAFT and edited.frozen_hash is None


@pytest.mark.invariant("EVL-I1", "unit")
def test_freezing_sets_the_hash_of_the_content() -> None:
    state = draft({"a": 1})
    (event,) = accepted(state.decide(Freeze()))
    assert event == Event("ArtifactFrozen", {"hash": sha256_hex('{"a":1}')})
    done = state.evolve(event)
    assert done.status is ArtifactStatus.FROZEN and done.frozen_hash == sha256_hex(done.content) and done.content == state.content


@pytest.mark.invariant("EVL-I1", "unit")
def test_editing_a_frozen_suite_is_refused() -> None:
    state = frozen(ArtifactKind.SUITE, "mvp", 1, {"a": 1})
    assert state.decide(Edit({"a": 2})) == Rejection("frozen", "a frozen version is never edited; fork a new draft")


@pytest.mark.invariant("EVL-I1", "unit")
def test_editing_only_the_anchors_of_a_frozen_rubric_is_refused_too() -> None:
    state = frozen(ArtifactKind.RUBRIC, "rubric", 1, rubric_content(anchors="v1"))
    refused = state.decide(Edit(rubric_content(anchors="v2")))
    assert isinstance(refused, Rejection) and refused.code == "frozen"


@pytest.mark.invariant("EVL-I1", "unit")
def test_freezing_twice_is_a_no_op() -> None:
    state = frozen(ArtifactKind.SUITE, "mvp", 1, {"a": 1})
    assert state.decide(Freeze()) == ()


@pytest.mark.invariant("EVL-I1", "unit")
def test_a_fork_gets_a_new_draft_version_with_the_same_content() -> None:
    source = frozen(ArtifactKind.RUBRIC, "rubric", 1, rubric_content())
    forked = Artifact.rehydrate(accepted(source.fork(2)))
    assert forked is not None
    assert forked.ref == ArtifactRef(ArtifactKind.RUBRIC, "rubric", 2)
    assert (forked.status, forked.frozen_hash, forked.forked_from, forked.content) == (ArtifactStatus.DRAFT, None, 1, source.content)
    assert source.status is ArtifactStatus.FROZEN and source.ref.version == 1  # the source is untouched


@pytest.mark.invariant("EVL-I1", "unit")
@pytest.mark.parametrize("version", [1, 0, -3, True, "2", None])
def test_a_fork_is_a_later_version(version) -> None:
    source = frozen(ArtifactKind.SUITE, "mvp", 1, {"a": 1})
    assert source.fork(version) == Rejection("not_later", "a fork is a later version")


def test_the_content_must_be_plain_json_and_not_huge() -> None:
    assert Artifact.draft(REF, {"a": {1}}) == Rejection("not_json", "the content is plain JSON")
    state = draft()
    assert state.decide(Edit({"a": {1}})) == Rejection("not_json", "the content is plain JSON")
    big = {"text": "x" * 2_000_000}
    assert Artifact.draft(REF, big) == Rejection("too_large", "the content is at most 2,000,000 characters")
    assert state.decide(Edit(big)) == Rejection("too_large", "the content is at most 2,000,000 characters")
    just_fits = {"t": "x" * (2_000_000 - len('{"t":""}'))}
    assert len(canonical_json(just_fits)) == 2_000_000 and isinstance(Artifact.draft(REF, just_fits), tuple)


def test_a_log_rehydrates_to_the_state_it_was_made_by() -> None:
    state = draft({"a": 1})
    log = list(accepted(Artifact.draft(REF, {"a": 1})))
    log += accepted(state.decide(Edit({"a": 2})))
    state = apply_all(state, log[1:])
    log += accepted(state.decide(Freeze()))
    assert Artifact.rehydrate(log) == apply_all(state, log[-1:])
    assert Artifact.rehydrate([]) is None


def test_a_corrupt_log_is_refused_loudly() -> None:
    draft_event = accepted(Artifact.draft(REF, {"a": 1}))[0]
    with pytest.raises(ValueError, match="^an artifact log starts with its draft$"):
        Artifact.rehydrate([Event("ArtifactEdited", {"content": {}})])
    with pytest.raises(ValueError, match="^the frozen hash is not the hash of the content: the log is corrupt$"):
        Artifact.rehydrate([draft_event, Event("ArtifactFrozen", {"hash": "0" * 64})])
    with pytest.raises(ValueError, match="^an artifact log holds drafts, edits and freezes$"):
        Artifact.rehydrate([draft_event, Event("SomethingElse", {})])


def test_a_ref_is_validated_and_names_its_stream() -> None:
    assert REF.stream_id == "suite:mvp:1"
    assert ArtifactRef.from_data(REF.to_data()) == REF
    with pytest.raises(ValueError, match="^an artifact has a kind$"):
        ArtifactRef("suite", "mvp", 1)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^an artifact id is a short identifier$"):
        ArtifactRef(ArtifactKind.SUITE, "bad id", 1)
    for version in (0, True, "1"):
        with pytest.raises(ValueError, match="^a version is a positive integer$"):
            ArtifactRef(ArtifactKind.SUITE, "mvp", version)  # type: ignore[arg-type]
    assert ArtifactRef(ArtifactKind.SUITE, "a", 1) < ArtifactRef(ArtifactKind.SUITE, "a", 2)
