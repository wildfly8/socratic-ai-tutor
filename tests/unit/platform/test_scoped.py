"""PLT-P2 S1, S3, S4, S5: scopes, the row a repository writes, the cache, and the reference model of a child-data table."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.platform.domain.scoped import (
    APP_CHILD,
    APP_GUARDIAN,
    ScopedCache,
    ScopedRows,
    ScopedValue,
    bind_row,
    require_scope,
    scope_setting,
)
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError

A1, A2, B1 = LearnerScope("child-a1"), LearnerScope("child-a2"), LearnerScope("child-b1")
GUARDIAN_A = GuardianScope("guardian-a1", frozenset({"child-a1", "child-a2"}))
GUARDIAN_B = GuardianScope("guardian-b1", frozenset({"child-b1"}))
SECRET_A1 = "the nickname of a1 xylophone"


# --- the setting row-level security reads ----------------------------------------------------------------------------------


def test_the_setting_is_the_childs_for_a_learner_scope_and_the_guardians_for_a_guardian_scope() -> None:
    assert scope_setting(A1) == ("app.child_id", "child-a1") == (APP_CHILD, "child-a1")
    assert scope_setting(GUARDIAN_A) == ("app.guardian_id", "guardian-a1") == (APP_GUARDIAN, "guardian-a1")


@pytest.mark.parametrize("bad", ["child-a1", None, {"child_id": "child-a1"}, ("child-a1",)])
def test_nothing_else_is_a_scope(bad: object) -> None:
    with pytest.raises(ScopeError, match="^a scope is a LearnerScope or a GuardianScope$"):
        scope_setting(bad)  # type: ignore[arg-type]


# --- S1: the row a repository writes ---------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "unit")
def test_the_child_of_a_row_comes_from_the_scope() -> None:
    assert bind_row(A1, {"word": "brave", "box": 2}) == {"word": "brave", "box": 2, "child_id": "child-a1"}
    assert bind_row(A1, {}, child_column="learner_id") == {"learner_id": "child-a1"}


@pytest.mark.invariant("PLT-P2", "unit")
@pytest.mark.parametrize("named", ["child-a1", "child-b1", "child-a2", "", None])
def test_a_payload_that_names_a_child_is_refused_whoever_it_names(named: object) -> None:
    with pytest.raises(ScopeError, match="^a write names its child only through its scope$"):
        bind_row(A1, {"word": "brave", "child_id": named})
    with pytest.raises(ScopeError, match="^a write names its child only through its scope$"):
        bind_row(A1, {"learner_id": named}, child_column="learner_id")


@pytest.mark.parametrize("bad", [GUARDIAN_A, "child-a1", None])
def test_a_write_is_made_under_a_learner_scope(bad: object) -> None:
    with pytest.raises(ScopeError, match="^a write is made under a LearnerScope$"):
        bind_row(bad, {})  # type: ignore[arg-type]


def test_the_row_is_a_new_mapping_and_the_payload_is_untouched() -> None:
    payload = {"word": "brave"}
    row = bind_row(A1, payload)
    row["word"] = "other"
    assert payload == {"word": "brave"}


# --- S4: a value read under another scope ----------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_context_accepts_only_values_read_under_its_own_scope() -> None:
    mine = ScopedValue(A1, "interests of a1")
    also_mine = ScopedValue(A1, 3)
    require_scope(A1, mine, also_mine)
    require_scope(A1)
    with pytest.raises(ScopeError, match="^a value read under another scope$"):
        require_scope(A1, mine, ScopedValue(A2, "interests of a2"))  # a sibling's
    with pytest.raises(ScopeError, match="^a value read under another scope$"):
        require_scope(B1, mine)
    with pytest.raises(ScopeError, match="^a value read under another scope$"):
        require_scope(A1, "a bare value")  # type: ignore[arg-type]


def test_a_scoped_value_never_shows_its_value() -> None:
    value = ScopedValue(A1, SECRET_A1)
    assert SECRET_A1 not in repr(value) and "child-a1" in repr(value) and value.value == SECRET_A1


# --- S3: the cache ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P2", "unit")
def test_siblings_on_one_tablet_never_share_a_cache_entry() -> None:
    cache: ScopedCache[str] = ScopedCache()
    cache.put(A1, "interests", "dinosaurs")
    assert cache.get(A2, "interests") is None and cache.get(B1, "interests") is None and cache.get(A1, "interests") == "dinosaurs"
    cache.put(A2, "interests", "robots")
    assert cache.get(A1, "interests") == "dinosaurs" and cache.get(A2, "interests") == "robots" and len(cache) == 2


def test_a_cache_forgets_one_child_or_everything() -> None:
    cache: ScopedCache[int] = ScopedCache()
    for number, scope in enumerate((A1, A1, A2, B1)):
        cache.put(scope, f"key-{number}", number)
    assert cache.discard(A1) == 2 and cache.get(A1, "key-0") is None and cache.get(A2, "key-2") == 2 and len(cache) == 2
    assert cache.discard(A1) == 0
    cache.clear()
    assert len(cache) == 0 and cache.get(B1, "key-3") is None


@pytest.mark.parametrize("key", ["", "has space", "x" * 101, "a/b"])
def test_a_cache_key_is_a_short_identifier(key: str) -> None:
    cache: ScopedCache[int] = ScopedCache()
    with pytest.raises(ValueError, match="^a cache key is a short identifier$"):
        cache.put(A1, key, 1)
    with pytest.raises(ValueError, match="^a cache key is a short identifier$"):
        cache.get(A1, key)


# --- the table's reference model -------------------------------------------------------------------------------------------


def household_world() -> ScopedRows:
    rows = ScopedRows()
    rows.put(A1, "progress", "brave", "a1 knows brave")
    rows.put(A1, "progress", "apple", "a1 knows apple")
    rows.put(A2, "progress", "brave", "a2 knows brave")
    rows.put(B1, "progress", "kind", "b1 knows kind")
    rows.put(A1, "profile", "nickname", SECRET_A1)
    return rows


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_read_under_a_scope_sees_that_childs_rows_and_no_one_elses() -> None:
    rows = household_world()
    assert rows.read(A1, "progress") == [("apple", "a1 knows apple"), ("brave", "a1 knows brave")]
    assert rows.read(A2, "progress") == [("brave", "a2 knows brave")]
    assert rows.read(B1, "progress") == [("kind", "b1 knows kind")]
    assert rows.read(A2, "profile") == [] and rows.get(A2, "profile", "nickname") is None and rows.get(A1, "profile", "nickname") == SECRET_A1
    assert rows.get(B1, "progress", "brave") is None and rows.owners() == {"child-a1", "child-a2", "child-b1"}


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_write_cannot_land_in_another_childs_rows() -> None:
    rows = ScopedRows()
    for named in ("child-b1", "child-a1", "child-a2"):
        with pytest.raises(ScopeError, match="^a write names its child only through its scope$"):
            rows.put(A1, "progress", "brave", "x", payload={"child_id": named})
    assert rows.owners() == set()
    rows.put(A1, "progress", "brave", "x", payload={"event": "e-1"})
    assert rows.owners() == {"child-a1"} and rows.read(B1, "progress") == []


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_guardian_reads_one_child_of_theirs_never_the_household() -> None:
    rows = household_world()
    assert rows.read_for_guardian(GUARDIAN_A, "child-a1", "progress") == [("apple", "a1 knows apple"), ("brave", "a1 knows brave")]
    assert rows.read_for_guardian(GUARDIAN_A, "child-a2", "progress") == [("brave", "a2 knows brave")]  # the sibling's rows stay apart
    assert rows.read_for_guardian(GUARDIAN_B, "child-b1", "progress") == [("kind", "b1 knows kind")]


@pytest.mark.invariant("PLT-P2", "unit")
@pytest.mark.parametrize(("guardian", "child"), [(GUARDIAN_A, "child-b1"), (GUARDIAN_B, "child-a1"), (GUARDIAN_B, "child-a2"), (GUARDIAN_A, "child-zz")])
def test_a_guardian_cannot_read_a_child_who_is_not_theirs(guardian: GuardianScope, child: str) -> None:
    with pytest.raises(ScopeError, match="^the child is not in this guardian's scope$"):
        household_world().read_for_guardian(guardian, child, "progress")


@pytest.mark.parametrize("build", [lambda r: r.put(A1, "", "k", 1), lambda r: r.put(A1, "kind", "bad key", 1), lambda r: r.put(A1, "k" * 101, "k", 1)])
def test_kinds_and_keys_are_short_identifiers(build: object) -> None:
    with pytest.raises(ValueError, match="is a short identifier$"):
        build(ScopedRows())  # type: ignore[operator]


def test_clearing_the_table_leaves_nothing() -> None:
    rows = household_world()
    rows.clear()
    assert rows.owners() == set() and rows.read(A1, "progress") == []
