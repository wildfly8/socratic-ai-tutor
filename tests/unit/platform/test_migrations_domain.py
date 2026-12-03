"""The names, checksums and plan of per-context migrations, and the check for destructive statements (specs/009-platform PLT-D9)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.platform.domain.migrations import (
    CONTEXT_ORDER,
    Applied,
    MigrationFile,
    Problem,
    approval_of,
    checksum_of,
    destructive,
    parse_name,
    plan,
    strip_sql,
)


def mig(context: str, version: int, sql: str = "SELECT 1;", name: str = "step") -> MigrationFile:
    return MigrationFile.make(context, f"{version:04d}_{name}.sql", sql)


def applied(m: MigrationFile) -> Applied:
    return Applied(m.context, m.version, m.name, m.checksum)


# --- names and checksums ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "expected"), [("0001_family.sql", (1, "family")), ("0042_add_index_2.sql", (42, "add_index_2")), ("9999_x.sql", (9999, "x"))])
def test_a_migration_is_named_with_its_version_and_a_word(name: str, expected: tuple[int, str]) -> None:
    assert parse_name(name) == expected


@pytest.mark.parametrize(
    "bad", ["0000_zero.sql", "001_short.sql", "00001_long.sql", "0001_Upper.sql", "0001-dash.sql", "0001_.sql", "0001_x.txt", "0001_x.sql ", "x0001_x.sql",
            "0001_x.sql.bak", "0001_" + "a" * 65 + ".sql", "", "readme.md"],
)
def test_anything_else_is_not_a_migrations_name(bad: str) -> None:
    with pytest.raises(ValueError, match="^a migration is named NNNN_name.sql, numbered from 0001$"):
        parse_name(bad)


def test_the_checksum_is_the_text_with_unix_line_ends() -> None:
    assert checksum_of("a\nb\n") == checksum_of("a\r\nb\r\n") != checksum_of("a\nb")
    assert len(checksum_of("")) == 64 and checksum_of("é") == checksum_of("é")
    assert checksum_of("x") != checksum_of("y")


def test_a_migration_file_knows_its_checksum_key_and_hides_its_sql() -> None:
    m = mig("family", 3, "CREATE TABLE secret_table (x int);")
    assert m.checksum == checksum_of(m.sql) and m.key == ("family", 3) and m.name == "step"
    assert "secret_table" not in repr(m)
    assert MigrationFile("a", 1, "n", "x", "f" * 64).checksum == "f" * 64  # a given checksum is kept


# --- the plan --------------------------------------------------------------------------------------------------------------


def test_pending_migrations_run_by_context_order_then_version() -> None:
    files = [mig("safety", 2), mig("progress", 1), mig("family", 1), mig("safety", 1), mig("platform", 1), mig("family", 2)]
    result = plan(files, [])
    assert result.problems == ()
    assert [(m.context, m.version) for m in result.pending] == [
        ("platform", 1), ("family", 1), ("family", 2), ("progress", 1), ("safety", 1), ("safety", 2)]
    assert CONTEXT_ORDER[0] == "platform" and "family" in CONTEXT_ORDER and CONTEXT_ORDER.index("family") < CONTEXT_ORDER.index("progress")


def test_a_custom_order_is_followed() -> None:
    files = [mig("b", 1), mig("a", 1)]
    assert [m.context for m in plan(files, [], ("b", "a")).pending] == ["b", "a"]


def test_applied_migrations_are_not_pending_and_a_clean_history_is_no_problem() -> None:
    one, two = mig("family", 1), mig("family", 2)
    result = plan([one, two], [applied(one)])
    assert result.pending == (two,) and result.problems == ()
    assert plan([one, two], [applied(one), applied(two)]) == type(result)((), ())


@pytest.mark.invariant("PLT-P2", "unit")
def test_an_applied_migration_that_changed_is_refused() -> None:
    old = mig("family", 1, "CREATE TABLE a (x int);")
    edited = mig("family", 1, "CREATE TABLE a (x int, y int);")
    assert plan([edited], [applied(old)]).problems == (Problem("changed", "family", 1),)
    assert plan([MigrationFile.make("family", "0001_step.sql", "x\r\ny\r\n")], [applied(MigrationFile.make("family", "0001_step.sql", "x\ny\n"))]).problems == ()


def test_a_renamed_or_vanished_migration_is_refused() -> None:
    one = mig("family", 1)
    assert plan([mig("family", 1, name="other")], [applied(one)]).problems == (Problem("renamed", "family", 1),)
    assert plan([], [applied(one)]).problems == (Problem("missing-file", "family", 1),)


def test_a_gap_a_duplicate_and_an_unknown_context_are_refused() -> None:
    assert plan([mig("family", 1), mig("family", 3)], []).problems == (Problem("gap", "family"),)
    assert plan([mig("family", 2)], []).problems == (Problem("gap", "family"),)  # numbering starts at 1
    assert plan([mig("family", 1), mig("family", 1, name="again")], []).problems == (Problem("duplicate-version", "family", 1),)
    assert plan([mig("elsewhere", 1)], []).problems == (Problem("unknown-context", "elsewhere", 1),)
    assert plan([mig("family", 1), mig("progress", 1)], []).problems == ()


def test_a_migration_older_than_one_that_was_applied_is_out_of_order() -> None:
    one, two, three = mig("family", 1), mig("family", 2), mig("family", 3)
    assert plan([one, two, three], [applied(one), applied(three)]).problems == (Problem("out-of-order", "family", 2),)
    assert plan([one, two, three], [applied(one), applied(two)]).problems == ()


def test_problems_come_sorted_and_name_what_they_are_about() -> None:
    result = plan([mig("family", 1), mig("family", 3), mig("elsewhere", 1)], [])
    assert [p.text() for p in result.problems] == ["gap:family", "unknown-context:elsewhere:1"]
    assert Problem("changed", "family", 1).text() == "changed:family:1" and Problem("gap", "family").text() == "gap:family"


# --- stripping SQL to its code -----------------------------------------------------------------------------------------------


def test_comments_and_strings_and_quoted_identifiers_are_removed() -> None:
    sql = """SELECT 'DROP TABLE x', "DROP TABLE y" -- DROP TABLE z
    /* DROP TABLE w /* nested DROP TABLE v */ still comment DROP TABLE u */ FROM t; E'it\\'s DROP TABLE q' ; 'it''s DROP TABLE p'"""
    assert "DROP" not in strip_sql(sql) and "FROM t;" in strip_sql(sql)


def test_the_body_of_a_dollar_quoted_block_is_code_and_its_delimiters_are_not() -> None:
    sql = "DO $$ BEGIN EXECUTE 'DROP TABLE hidden'; DROP TABLE visible; END $$; CREATE FUNCTION f() AS $body$ SELECT 1 $body$;"
    code = strip_sql(sql)
    assert "DROP TABLE visible" in code and "hidden" not in code and "$" not in code and "SELECT 1" in code


def test_an_unterminated_comment_or_string_ends_the_text_without_raising() -> None:
    assert strip_sql("SELECT 1 /* never closed DROP TABLE x") == "SELECT 1  "
    assert strip_sql("SELECT 'never closed DROP TABLE x") == "SELECT  "
    assert strip_sql("SELECT 1 -- DROP TABLE x") == "SELECT 1 "


# --- destructive statements --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sql", "kinds"),
    [
        ("DROP TABLE family.old;", ("drop-table",)), ("drop  table if exists x", ("drop-table",)), ("DROP SCHEMA x CASCADE", ("drop-schema",)),
        ("ALTER TABLE t DROP COLUMN c", ("drop-column",)), ("TRUNCATE t", ("truncate",)), ("DELETE FROM t WHERE x = 1", ("delete-from",)),
        ("DROP TABLE a; TRUNCATE b; DELETE FROM c", ("delete-from", "drop-table", "truncate")),
        ("DO $$ BEGIN DROP TABLE a; END $$", ("drop-table",)),
    ],
)
def test_statements_that_destroy_data_are_named(sql: str, kinds: tuple[str, ...]) -> None:
    assert destructive(sql) == kinds


@pytest.mark.parametrize(
    "sql",
    [
        # found by the integration run on the outcomes migration (PLT-2026-11-29): what a stored function does later is not what the
        # migration does, and a trigger that refuses a truncation is the opposite of one
        "CREATE TRIGGER no_truncate BEFORE TRUNCATE ON outcomes.log FOR EACH STATEMENT EXECUTE FUNCTION outcomes.refuse()",
        "CREATE TRIGGER t AFTER TRUNCATE ON x FOR EACH STATEMENT EXECUTE FUNCTION f()",
        "CREATE FUNCTION purge(c text) RETURNS void LANGUAGE plpgsql AS $$ BEGIN DELETE FROM t WHERE c = c; TRUNCATE u; DROP TABLE v; END $$;",
        "CREATE OR REPLACE PROCEDURE p() LANGUAGE sql AS $body$ DELETE FROM t $body$;",
        "COMMENT ON TABLE t IS $c$ DELETE FROM x; TRUNCATE y $c$;",
        "CREATE FUNCTION a() RETURNS int AS $x$ SELECT 1 $x$ LANGUAGE sql; CREATE TABLE ok (n int);",
    ],
)
def test_what_a_function_does_later_and_a_trigger_that_refuses_are_not_what_the_migration_does(sql: str) -> None:
    assert destructive(sql) == ()


@pytest.mark.parametrize(
    ("sql", "kinds"),
    [
        ("DO $$ BEGIN TRUNCATE t; END $$", ("truncate",)),
        ("DO $$ BEGIN IF true THEN TRUNCATE t; END IF; END $$", ("truncate",)),
        ("DO $$ BEGIN PERFORM 1; EXECUTE $q$ DROP TABLE x $q$; END $$", ("drop-table",)),
        ("CREATE FUNCTION f() RETURNS void AS $$ SELECT 1 $$ LANGUAGE sql; DELETE FROM t", ("delete-from",)),
        ("CREATE FUNCTION f() RETURNS void AS $$ DELETE FROM t $$ LANGUAGE sql; DO $$ BEGIN DELETE FROM u; END $$", ("delete-from",)),
        ("COMMENT ON TABLE t IS $c$ x $c$; TRUNCATE t;", ("truncate",)),
        ("select 1; truncate t", ("truncate",)),
    ],
)
def test_what_runs_when_the_migration_is_applied_is_still_found_in_do_blocks_and_around_function_definitions(sql: str, kinds: tuple[str, ...]) -> None:
    assert destructive(sql) == kinds


def test_strip_sql_can_leave_out_the_bodies_that_are_only_stored() -> None:
    sql = "CREATE FUNCTION f() AS $b$ DROP TABLE stored $b$; DO $$ BEGIN DROP TABLE run; EXECUTE $q$ DROP TABLE dynamic $q$; END $$;"
    kept = strip_sql(sql, skip_definitions=True)
    assert "stored" not in kept and "DROP TABLE run" in kept and "DROP TABLE dynamic" in kept and "$" not in kept
    assert "stored" in strip_sql(sql)  # by default every body is code
    assert strip_sql("SELECT $a$ never closed", skip_definitions=True) == "SELECT  "


@pytest.mark.parametrize(
    "sql",
    ["CREATE TABLE t (drop_table int)", "DROP TRIGGER IF EXISTS x ON t", "DROP POLICY p ON t", "DROP INDEX i", "DROP FUNCTION f()", "ALTER TABLE t ADD COLUMN c int",
     "-- DROP TABLE x", "SELECT 'TRUNCATE'", "INSERT INTO t VALUES ('DELETE FROM x')", "CREATE TABLE IF NOT EXISTS t (c int)", "SELECT 1 /* TRUNCATE */"],
)
def test_additive_statements_and_words_in_comments_and_strings_are_not_destructive(sql: str) -> None:
    assert destructive(sql) == ()


@pytest.mark.parametrize(
    ("sql", "label"),
    [("-- destructive-approved: FAM-2026-12-01\nDROP TABLE x;", "FAM-2026-12-01"), ("DROP TABLE x;\n--destructive-approved:   PLT-2026-11-28b  \n", "PLT-2026-11-28b"),
     ("-- destructive-approved: fam-2026-12-01\n", None), ("-- destructive-approved: FAM-2026-12\n", None), ("-- not destructive-approved: FAM-2026-12-01\n", None),
     ("/* destructive-approved: FAM-2026-12-01 */", None), ("DROP TABLE x;", None), ("  -- destructive-approved: FAM-2026-12-01", None)],
)
def test_a_dated_amendment_label_approves_destructive_statements(sql: str, label: str | None) -> None:
    assert approval_of(sql) == label
