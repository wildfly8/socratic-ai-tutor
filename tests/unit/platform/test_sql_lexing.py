"""How a migration's SQL is read to find the statements it runs: the exact text `strip_sql` leaves, one lexical rule at a time, and the order of a
plan's problems (specs/009-platform PLT-D9, PLT-D16). A rule that is off by one character hides or shows a statement (`DROP TABLE` after a
comment that ends too late is not found), so each is tried at its edge. Each expected text is worked out by hand from SQL's rules."""

from __future__ import annotations

from socratic_ai_tutor.platform.domain.migrations import Applied, MigrationFile, Problem, destructive, plan, strip_sql


def mig(context: str, version: int, sql: str = "SELECT 1;") -> MigrationFile:
    return MigrationFile.make(context, f"{version:04d}_step.sql", sql)


def applied(m: MigrationFile) -> Applied:
    return Applied(m.context, m.version, m.name, m.checksum)


# --- comments -------------------------------------------------------------------------------------------------------------------------


def test_a_line_comment_ends_at_its_own_line_and_the_next_lines_are_code() -> None:
    assert strip_sql("-- one\nDROP TABLE x;\n-- two\nSELECT 1;\n") == "\nDROP TABLE x;\n\nSELECT 1;\n"
    assert strip_sql("SELECT 1; -- last, no line end") == "SELECT 1; "
    assert strip_sql("--\n--\nA") == "\n\nA"


def test_a_block_comment_ends_at_its_own_close_and_the_text_right_after_it_is_code() -> None:
    assert strip_sql("a /* c */ b") == "a   b"
    assert strip_sql("a /**/ DROP TABLE t;") == "a   DROP TABLE t;"  # an empty comment closes at once
    assert strip_sql("/* a */DROP TABLE t;") == " DROP TABLE t;"  # the character after the close is not swallowed
    assert strip_sql("/* /**/ */ x") == "  x"  # a nested empty comment, then the outer one
    assert strip_sql("/* a /* b */ c */ DROP") == "  DROP"
    assert strip_sql("/* never closed") == " " and strip_sql("/*") == " " and strip_sql("/* a /* b */ c") == " "


# --- strings and quoted identifiers ---------------------------------------------------------------------------------------------------


def test_a_string_ends_at_its_closing_quote_and_a_doubled_quote_is_inside_it() -> None:
    assert strip_sql("x = 'it''s' DROP") == "x =   DROP"
    assert strip_sql("'' DROP TABLE t;") == "  DROP TABLE t;"  # an empty string
    assert strip_sql("'a''' DROP TABLE t;") == "  DROP TABLE t;"  # a string whose last character is a quote
    assert strip_sql("'x'DROP TABLE t;") == " DROP TABLE t;"  # the character after the closing quote is code
    assert strip_sql("'a''b''c' z") == "  z"
    assert strip_sql('"a""b" z') == "  z" and strip_sql('x "DROP TABLE t" y') == "x   y"
    assert strip_sql("'never closed") == " " and strip_sql("'") == " " and strip_sql("'a''") == " "


def test_a_backslash_escapes_only_in_an_escape_string_that_is_an_e_before_the_quote() -> None:
    assert strip_sql("E'a\\'' DROP TABLE t;") == "E  DROP TABLE t;"  # `\'` is inside; the next quote closes
    assert strip_sql("e'a\\'b'; DROP TABLE x;") == "e ; DROP TABLE x;"
    assert strip_sql("E'abc' DROP TABLE t;") == "E  DROP TABLE t;"
    assert strip_sql("E'a\\\\' DROP") == "E  DROP"  # an escaped backslash, then the closing quote
    assert strip_sql("'a\\' DROP TABLE t;") == "  DROP TABLE t;"  # a plain string: the backslash is a character, the quote closes
    assert strip_sql("X'a\\'b'; DROP TABLE x;") == "X b "  # not an escape string: `'a\\'` closes, `b` is code, and the last quote opens a string that never ends
    assert strip_sql("E'a\\") == "E "  # a backslash at the very end of the text


def test_a_quote_at_the_start_of_the_text_has_nothing_before_it_to_make_it_an_escape_string() -> None:
    # the last character of the text is an e, which a careless look behind the first character would find
    assert strip_sql("'x\\' DROP TABLE t;e") == "  DROP TABLE t;e"


def test_a_double_quoted_identifier_has_no_escapes_whatever_comes_before_it() -> None:
    assert strip_sql('SELECT e"a\\" FROM t; DROP TABLE x;') == "SELECT e  FROM t; DROP TABLE x;"
    assert strip_sql('SELECT E"a\\" FROM t; DROP TABLE x;') == "SELECT E  FROM t; DROP TABLE x;"


# --- dollar-quoted bodies ---------------------------------------------------------------------------------------------------------------


def test_what_follows_a_do_block_is_code_and_so_is_what_follows_a_function_body() -> None:
    assert destructive("DO $$ BEGIN NULL; END $$; DROP TABLE t;") == ("drop-table",)
    assert destructive("DO $a$ BEGIN NULL; END $a$; DO $b$ BEGIN NULL; END $b$; DELETE FROM t;") == ("delete-from",)
    assert destructive("CREATE FUNCTION f() AS $$ SELECT 1 $$ LANGUAGE sql; DO $$ BEGIN NULL; END $$; TRUNCATE t;") == ("truncate",)


def test_a_do_block_with_a_language_or_after_other_statements_still_runs_when_applied() -> None:
    assert destructive("DO LANGUAGE plpgsql $$ BEGIN DROP TABLE t; END $$;") == ("drop-table",)
    assert destructive("SELECT 1; SELECT 2; DO $$ BEGIN DROP TABLE t; END $$;") == ("drop-table",)
    assert destructive("SELECT 1; SELECT 2; CREATE FUNCTION f() AS $$ DROP TABLE t $$ LANGUAGE sql;") == ()
    assert destructive("do $$ begin delete from t; end $$;") == ("delete-from",)


def test_an_execute_that_ends_a_statement_runs_the_text_it_is_given() -> None:
    assert destructive("DO $$ BEGIN EXECUTE $q$ DROP TABLE t $q$; END $$;") == ("drop-table",)
    assert destructive("SELECT 1; SELECT 2; DO $$ BEGIN PERFORM 1; EXECUTE $q$ TRUNCATE t $q$; END $$;") == ("truncate",)


# --- a plan's problems and its notion of the newest migration --------------------------------------------------------------------------


def test_the_newest_applied_version_is_the_highest_whatever_the_order_of_the_history() -> None:
    one, two, three = mig("family", 1), mig("family", 2), mig("family", 3)
    assert plan([one, two, three], [applied(three), applied(one)]).problems == (Problem("out-of-order", "family", 2),)
    assert plan([one, two, three], [applied(two), applied(three), applied(one)]).problems == ()


def test_a_context_with_no_history_has_nothing_to_be_older_than() -> None:
    zero = MigrationFile("family", 0, "step", "SELECT 1;")  # not a name `parse_name` accepts: only the plan's own rules are in question
    assert plan([zero], []).problems == (Problem("gap", "family"),)  # and not also out of order


def test_problems_of_one_kind_come_in_the_order_of_their_versions() -> None:
    files = [mig("family", n, f"SELECT {n};") for n in range(1, 8)]
    history = [Applied("family", n, "step", "0" * 64) for n in range(1, 8)]  # every checksum is wrong
    result = plan(files, history)
    assert [p.text() for p in result.problems] == [f"changed:family:{n}" for n in range(1, 8)]
    other = plan(files, history[::-1])
    assert [p.text() for p in other.problems] == [f"changed:family:{n}" for n in range(1, 8)]
