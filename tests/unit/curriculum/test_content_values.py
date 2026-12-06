"""The values an inquiry is made of, and the licence table (specs/003-curriculum data-model.md §1, FR-CUR-8, CUR-D12, CUR-D39).

A draft may be incomplete, so a value an author or the drafting step may leave out or get wrong is not refused here (the checks of publication say
what is missing); what is refused is what no author can mean. Everything below is invented: there is no learner and no essay in it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.content import (
    ALLOWED_USAGES,
    ASSISTANT_ROUTE,
    IN_HOUSE,
    NO_HASH,
    ORIGIN_SYSTEM,
    PROVIDERS,
    Authorship,
    DraftRef,
    Format,
    MaterialKind,
    Provenance,
    QuestionUsage,
    Source,
    Usage,
    is_slug,
    is_unit_id,
    is_utc,
    provenance_ok,
    require_slug,
    require_text,
)
from socratic_ai_tutor.curriculum.domain.licence import COMMERCIAL, NONCOMMERCIAL, OWNED, admits

GOOD_HASH = "sha256:" + sha256_hex("an essay body")
WHEN = datetime(2026, 11, 2, 18, 4, tzinfo=UTC)


def provenance(**changes: object) -> Provenance:
    fields: dict[str, object] = {"system": "onto-kb", "document_id": "doc-1", "name": "essay.md", "modified_at": WHEN, "content_hash": GOOD_HASH}
    fields.update(changes)
    return Provenance(**fields)  # type: ignore[arg-type]


# --- ids -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["a", "0", "c1", "a-b", "a.b", "a_b", "q1.2", "x" * 100, "9lives"])
def test_a_slug_starts_with_a_lower_case_letter_or_digit_and_goes_on_with_letters_digits_dot_underscore_and_hyphen(value: str) -> None:
    assert is_slug(value) and require_slug(value) == value


@pytest.mark.parametrize("value", ["", "A", "a b", "-a", ".a", "_a", "a/b", "aé", "x" * 101, "a\n", " a", None, 3, b"a", ["a"]])
def test_what_is_not_a_slug(value: object) -> None:
    assert not is_slug(value)
    with pytest.raises(ValueError, match="slug"):
        require_slug(value, "a claim id")


def test_the_message_of_a_refused_slug_names_what_was_being_checked() -> None:
    with pytest.raises(ValueError, match="a claim id is a slug"):
        require_slug("Bad", "a claim id")


@pytest.mark.parametrize("value", ["title", "fallback.frame", "q1.l2", "q1.option.o1", "claim.c1", "misconception.c1.m1", "x" * 300, "structure"])
def test_a_unit_id_is_a_slug_that_may_be_up_to_300_characters_long(value: str) -> None:
    assert is_unit_id(value)


@pytest.mark.parametrize("value", ["", "Title", "a b", "x" * 301, "-x", None, 5])
def test_what_is_not_a_unit_id(value: object) -> None:
    assert not is_unit_id(value)


def test_a_text_may_be_empty_a_draft_that_lacks_it_is_incomplete_not_malformed() -> None:
    assert require_text("") == "" and require_text("words") == "words"
    for bad in (None, 3, b"x", ["x"]):
        with pytest.raises(ValueError, match="a note is a string"):
            require_text(bad, "a note")


def test_a_utc_time_is_a_datetime_with_a_zero_offset() -> None:
    assert is_utc(WHEN) and is_utc(datetime(2026, 1, 1, tzinfo=timezone(timedelta(0))))
    assert not is_utc(datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=1))))
    assert not is_utc(datetime(2026, 1, 1))  # naive
    assert not is_utc("2026-01-01T00:00:00Z") and not is_utc(None)


# --- enumerations --------------------------------------------------------------------------------------------------------------------


def test_the_enumerations_have_the_values_the_files_and_the_stores_use() -> None:
    assert [a.value for a in Authorship] == ["ai-drafted", "person"]
    assert [u.value for u in Usage] == ["scaffold", "explanation", "assessment"]
    assert [u.value for u in QuestionUsage] == ["teaching", "assessment"]
    assert [f.value for f in Format] == ["explain", "choice"]
    assert [k.value for k in MaterialKind] == ["excerpt", "example", "analogy", "counter_example"]


def test_retrieval_allows_the_scaffold_before_the_explanation_and_never_the_assessment() -> None:
    assert ALLOWED_USAGES == {"pre": (Usage.SCAFFOLD,), "explain": (Usage.SCAFFOLD, Usage.EXPLANATION)}
    assert all(Usage.ASSESSMENT not in usages for usages in ALLOWED_USAGES.values())
    assert set(ALLOWED_USAGES) == {"pre", "explain"}


# --- the draft reference (CUR-D31, CUR-D39) ------------------------------------------------------------------------------------------


def test_a_reference_to_a_model_call_holds_a_route_and_two_hashes() -> None:
    ref = DraftRef("curriculum.draft", "c" * 64, "r" * 64)
    assert (ref.route, ref.config_hash, ref.request_hash) == ("curriculum.draft", "c" * 64, "r" * 64)
    assert DraftRef("curriculum.draft", "config-1", "request-1") == DraftRef("curriculum.draft", "config-1", "request-1")


def test_a_draft_written_in_an_assistants_session_names_no_recorded_call() -> None:
    ref = DraftRef(ASSISTANT_ROUTE, NO_HASH, NO_HASH)
    assert (ref.route, ref.config_hash, ref.request_hash) == ("assistant-session", "none", "none")


@pytest.mark.parametrize("fields", [
    ("", "a", "b"), ("r", "", "b"), ("r", "a", ""), ("  ", "a", "b"), ("r", " ", "b"), ("r", "a", "\n"), (None, "a", "b"), ("r", 1, "b"), ("r", "a", None),
])
def test_a_reference_is_three_non_empty_strings(fields: tuple[object, ...]) -> None:
    with pytest.raises(ValueError, match="three non-empty strings"):
        DraftRef(*fields)  # type: ignore[arg-type]


@pytest.mark.parametrize("hashes", [("none", "x"), ("x", "none"), ("none", "none")])
def test_none_is_not_a_hash_of_a_model_call(hashes: tuple[str, str]) -> None:
    with pytest.raises(ValueError, match="assistant-session route only"):
        DraftRef("curriculum.draft", *hashes)


@pytest.mark.parametrize("hashes", [("a", "none"), ("none", "b"), ("a", "b"), ("None", "none"), ("none", "NONE")])
def test_the_assistant_route_takes_the_hashes_none_and_no_others(hashes: tuple[str, str]) -> None:
    with pytest.raises(ValueError, match="both hashes are none"):
        DraftRef(ASSISTANT_ROUTE, *hashes)


def test_a_draft_reference_is_immutable_and_hashable() -> None:
    ref = DraftRef("curriculum.draft", "a", "b")
    with pytest.raises(AttributeError):
        ref.route = "other"  # type: ignore[misc]
    assert len({ref, DraftRef("curriculum.draft", "a", "b")}) == 1


# --- provenance (CUR-D30, WF10) ------------------------------------------------------------------------------------------------------


def test_a_provenance_holds_the_file_id_the_name_the_modified_time_and_the_hash_of_the_body() -> None:
    value = provenance()
    assert (value.system, value.document_id, value.name, value.modified_at, value.content_hash) == ("onto-kb", "doc-1", "essay.md", WHEN, GOOD_HASH)
    assert provenance_ok(value) and ORIGIN_SYSTEM == "onto-kb"


def test_a_provenance_that_is_not_well_formed_can_still_be_held_by_a_draft_but_does_not_pass_wf10() -> None:
    for changes in ({"system": "other"}, {"document_id": " "}, {"name": ""}, {"modified_at": datetime(2026, 11, 2, 18, 4, tzinfo=timezone(timedelta(hours=2)))},
                    {"content_hash": ""}, {"content_hash": "sha256:short"}, {"content_hash": GOOD_HASH.upper()}, {"content_hash": GOOD_HASH + "0"}):
        assert not provenance_ok(provenance(**changes)), changes


def test_a_draft_may_leave_the_hash_for_the_importer_to_complete() -> None:
    assert provenance(content_hash="").content_hash == "" and not provenance_ok(provenance(content_hash=""))


def test_a_missing_provenance_does_not_pass_wf10() -> None:
    assert not provenance_ok(None)


@pytest.mark.parametrize("changes", [{"system": 1}, {"document_id": None}, {"name": 2}, {"content_hash": None}, {"modified_at": "2026-11-02"}, {"modified_at": None}])
def test_what_no_author_can_mean_is_refused(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        provenance(**changes)


# --- the source (CUR-D12) ----------------------------------------------------------------------------------------------------------


def test_a_source_is_the_products_own_and_the_licence_a_text() -> None:
    assert PROVIDERS == {IN_HOUSE} == {"in-house"}
    source = Source("in-house", "in-house", provenance())
    assert (source.provider, source.licence, source.origin) == ("in-house", "in-house", provenance())
    assert Source("in-house", "").origin is None  # an empty licence is held; it admits nothing


@pytest.mark.parametrize("provider", ["", "partner", "In-House", None, 3])
def test_a_provider_that_is_not_the_products_own_is_refused(provider: object) -> None:
    with pytest.raises(ValueError, match="provider is in-house"):
        Source(provider, "in-house")  # type: ignore[arg-type]


def test_the_licence_must_be_text_and_the_origin_a_provenance() -> None:
    with pytest.raises(ValueError, match="a licence is a string"):
        Source("in-house", None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="origin is a Provenance"):
        Source("in-house", "in-house", {"document_id": "x"})  # type: ignore[arg-type]


# --- the licence table (S4) ----------------------------------------------------------------------------------------------------------


def test_the_products_own_licence_admits_commercial_and_noncommercial_use() -> None:
    assert {"in-house"} == OWNED and (COMMERCIAL, NONCOMMERCIAL) == ("commercial", "noncommercial")
    assert admits("in-house", COMMERCIAL) and admits("in-house", NONCOMMERCIAL)


@pytest.mark.parametrize("licence", ["", "CC-BY-4.0", "In-House", "in-house ", "partner", "all-rights-reserved"])
def test_a_licence_that_is_not_in_the_table_admits_nothing(licence: str) -> None:
    assert not admits(licence, COMMERCIAL) and not admits(licence, NONCOMMERCIAL)


@pytest.mark.parametrize("use", ["", "Commercial", "research", "any", None])
def test_a_use_that_is_not_in_the_table_is_admitted_by_no_licence(use: object) -> None:
    assert not admits("in-house", use)  # type: ignore[arg-type]
