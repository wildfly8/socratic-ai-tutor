"""PLT-P2 S8: the migration lint for class tables (specs/009-platform PLT-D30, PLT-D17, T066): a table with a `class_id` and no child column
is locked to its class (`app.class_id`); one with a child column too is child data and needs the child policy."""

from __future__ import annotations

import pytest

from arkacademy.platform.domain.rls import (
    CLASS_COLUMN,
    Finding,
    PolicyFacts,
    TableFacts,
    errors_of,
    is_child_data,
    is_class_data,
    lint_tables,
    other_settings,
    policy_is_class_scoped,
)

BY_CLASS = PolicyFacts("by_class", "all", frozenset(), False, (), True)
BY_CHILD = PolicyFacts("by_child", "all", frozenset(), True)
OPEN = PolicyFacts("open", "all", frozenset(), False)
REVIEW_READ = PolicyFacts("review", "select", frozenset({"arkacademy_reviewer"}), False)


def table(name: str, columns: set[str], *, enabled: bool = False, forced: bool = False, policies: tuple[PolicyFacts, ...] = ()) -> TableFacts:
    schema, _, short = name.partition(".")
    return TableFacts(schema, short, frozenset(columns), enabled, forced, policies)


def lint(*tables: TableFacts) -> tuple[Finding, ...]:
    return lint_tables(tables, {})


def test_what_makes_a_class_table() -> None:
    assert CLASS_COLUMN == "class_id"
    assert is_class_data(table("f.t", {"class_id", "kind"})) and not is_class_data(table("f.t", {"kind"}))
    assert not is_class_data(table("f.t", {"class_id", "child_id"})) and is_child_data(table("f.t", {"class_id", "child_id"}))
    assert not is_class_data(table("f.t", {"class_id", "learner_id"})) and not is_class_data(table("f.t", {"class_id", "guardian_id"}))


def test_a_policy_is_tied_to_a_class_when_every_expression_reads_the_class_setting() -> None:
    expr = "(class_id = current_setting('app.class_id'::text, true))"
    assert policy_is_class_scoped(expr, expr) and policy_is_class_scoped(expr, None) and policy_is_class_scoped(None, expr)
    assert not policy_is_class_scoped(None, None)
    assert not policy_is_class_scoped(expr, "true") and not policy_is_class_scoped("true", expr)
    assert not policy_is_class_scoped("(child_id = current_setting('app.child_id'::text, true))", None)


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_class_table_falls_short_in_the_way_it_does() -> None:
    columns = {"class_id", "kind"}
    assert lint(table("f.none", columns)) == (Finding("f.none", "rls-not-enabled"),)
    assert lint(table("f.t", columns, policies=(BY_CLASS,))) == (Finding("f.t", "rls-not-enabled"),)
    assert lint(table("f.u", columns, enabled=True, policies=(BY_CLASS,))) == (Finding("f.u", "rls-not-forced"),)
    assert lint(table("f.v", columns, forced=True, policies=(BY_CLASS,))) == (Finding("f.v", "rls-not-enabled"),)
    assert lint(table("f.w", columns, enabled=True, forced=True)) == (Finding("f.w", "no-policy"),)
    assert lint(table("f.ok", columns, enabled=True, forced=True, policies=(BY_CLASS,))) == ()


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_policy_that_opens_every_row_does_not_protect_a_class_table() -> None:
    columns = {"class_id"}
    assert lint(table("f.t", columns, enabled=True, forced=True, policies=(OPEN,))) == (
        Finding("f.t", "open-policy:open"), Finding("f.t", "no-policy"))
    assert lint(table("f.u", columns, enabled=True, forced=True, policies=(BY_CLASS, OPEN))) == (Finding("f.u", "open-policy:open"),)
    # a policy tied to a child on a class table is not a class's protection either
    assert lint(table("f.v", columns, enabled=True, forced=True, policies=(BY_CHILD,))) == (
        Finding("f.v", "open-policy:by_child"), Finding("f.v", "no-policy"))
    # a cross-child role may read, never write, without a class tie
    assert lint(table("f.w", columns, enabled=True, forced=True, policies=(BY_CLASS, REVIEW_READ))) == ()
    assert lint(table("f.x", columns, enabled=True, forced=True,
                      policies=(BY_CLASS, PolicyFacts("w", "update", frozenset({"arkacademy_reviewer"}), False)))) == (Finding("f.x", "open-policy:w"),)


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_class_table_that_names_a_child_needs_the_child_policy_and_a_class_policy_alone_does_not_protect_it() -> None:
    columns = {"class_id", "child_id"}
    assert lint(table("f.m", columns, enabled=True, forced=True, policies=(BY_CLASS,))) == (
        Finding("f.m", "open-policy:by_class"), Finding("f.m", "no-policy"))
    assert lint(table("f.n", columns, enabled=True, forced=True, policies=(BY_CHILD,))) == ()
    assert lint(table("f.o", columns, enabled=True, forced=True, policies=(BY_CHILD, BY_CLASS))) == (Finding("f.o", "open-policy:by_class"),)
    assert lint(table("f.p", columns)) == (Finding("f.p", "rls-not-enabled"),)


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_policy_on_a_child_table_that_reads_the_class_setting_is_a_notice() -> None:
    reads_both = PolicyFacts("both", "all", frozenset(), True, ("app.class_id",))
    found = lint(table("f.t", {"class_id", "child_id"}, enabled=True, forced=True, policies=(reads_both,)))
    assert found == (Finding("f.t", "setting-bypass:both"),) and errors_of(found) == ()
    assert other_settings("(class_id = current_setting('app.class_id', true))", None) == ("app.class_id",)


def test_on_a_class_table_the_class_setting_is_the_protection_and_another_setting_is_a_notice() -> None:
    by_class = PolicyFacts("by_class", "all", frozenset(), False, ("app.class_id",), True)
    with_role = PolicyFacts("with_role", "all", frozenset(), False, ("app.class_id", "app.role"), True)
    assert lint(table("f.t", {"class_id"}, enabled=True, forced=True, policies=(by_class,))) == ()
    found = lint(table("f.u", {"class_id"}, enabled=True, forced=True, policies=(with_role,)))
    assert found == (Finding("f.u", "setting-bypass:with_role"),) and errors_of(found) == ()


def test_a_class_table_is_never_exempt() -> None:
    assert lint_tables([table("f.t", {"class_id"})], {"f.t": "a reason"}) == (Finding("f.t", "rls-not-enabled"),)
