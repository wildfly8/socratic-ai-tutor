"""PLT-P2 S2: the lint that refuses a learner-data table without forced row-level security and a policy tied to the learner, and that lets
only the cross-learner roles read or delete without that tie (specs/009-platform PLT-D12, PLT-D17)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.platform.domain.rls import (
    KNOWN_GAPS,
    SCOPE_COLUMNS,
    Finding,
    PolicyFacts,
    TableFacts,
    errors_of,
    is_learner_data,
    lint_tables,
    other_settings,
    policy_is_scoped,
)
from socratic_ai_tutor.platform.domain.roles import CROSS_LEARNER

SCOPED = PolicyFacts("by_learner", "all", frozenset(), True)
OPEN_FOR_ALL = PolicyFacts("open", "all", frozenset(), False)


def table(name: str, columns: set[str], *, enabled: bool = False, forced: bool = False, policies: tuple[PolicyFacts, ...] = ()) -> TableFacts:
    schema, _, short = name.partition(".")
    return TableFacts(schema, short, frozenset(columns), enabled, forced, policies)


def protected(name: str, columns: set[str]) -> TableFacts:
    return table(name, columns, enabled=True, forced=True, policies=(SCOPED,))


def test_the_columns_that_make_a_table_learner_data() -> None:
    assert {"learner_id", "guardian_id"} == SCOPE_COLUMNS
    assert is_learner_data(table("a.t", {"learner_id"})) and is_learner_data(table("a.t", {"x", "learner_id"})) and is_learner_data(table("a.t", {"guardian_id"}))
    assert not is_learner_data(table("a.t", {"incident_id", "household_id", "learner"}))


@pytest.mark.invariant("PLT-P2", "unit")
@pytest.mark.parametrize("column", sorted(SCOPE_COLUMNS))
def test_a_learner_data_table_without_a_policy_is_refused_in_the_way_it_falls_short(column: str) -> None:
    columns = {column, "value"}
    assert lint_tables([table("a.none", columns)], {}) == (Finding("a.none", "rls-not-enabled"),)
    assert lint_tables([table("a.none", columns, policies=(SCOPED,))], {}) == (Finding("a.none", "rls-not-enabled"),)  # a policy is no use unless enabled
    assert lint_tables([table("a.unforced", columns, enabled=True, policies=(SCOPED,))], {}) == (Finding("a.unforced", "rls-not-forced"),)
    assert lint_tables([table("a.open", columns, enabled=True, forced=True)], {}) == (Finding("a.open", "no-policy"),)
    assert lint_tables([table("a.forced_only", columns, forced=True)], {}) == (Finding("a.forced_only", "rls-not-enabled"),)
    assert lint_tables([protected("a.ok", columns)], {}) == ()


def test_a_table_that_names_no_learner_needs_nothing() -> None:
    assert lint_tables([table("a.t", {"id", "text_hash"}), table("b.u", {"incident_id"}, enabled=True)], {}) == ()


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_policy_that_opens_every_row_does_not_protect_a_table() -> None:
    columns = {"learner_id", "note"}
    only_open = table("a.t", columns, enabled=True, forced=True, policies=(OPEN_FOR_ALL,))
    assert lint_tables([only_open], {}) == (Finding("a.t", "open-policy:open"), Finding("a.t", "no-policy"))
    beside = table("a.t", columns, enabled=True, forced=True, policies=(SCOPED, OPEN_FOR_ALL))
    assert lint_tables([beside], {}) == (Finding("a.t", "open-policy:open"),)  # a scoped policy does not excuse an open one
    assert not only_open.protected and not beside.protected and protected("a.t", columns).protected


@pytest.mark.invariant("PLT-P2", "unit")
@pytest.mark.parametrize("role", sorted(CROSS_LEARNER))
def test_a_cross_learner_role_may_read_or_delete_without_a_scope_and_nothing_else(role: str) -> None:
    columns = {"learner_id"}
    for command in ("select", "delete"):
        allowed = PolicyFacts("across_learners", command, frozenset({role}), False)
        assert lint_tables([table("a.t", columns, enabled=True, forced=True, policies=(SCOPED, allowed))], {}) == ()
    for command in ("all", "insert", "update"):  # a cross-learner role never writes across learners
        refused = PolicyFacts("across_learners", command, frozenset({role}), False)
        assert lint_tables([table("a.t", columns, enabled=True, forced=True, policies=(SCOPED, refused))], {}) == (Finding("a.t", "open-policy:across_learners"),)


@pytest.mark.invariant("PLT-P2", "unit")
@pytest.mark.parametrize("roles", [frozenset(), frozenset({"socratic_ai_tutor_app"}), frozenset({"socratic_ai_tutor_notifier", "socratic_ai_tutor_app"}), frozenset({"somebody_else"})])
def test_any_other_role_or_public_has_no_unscoped_policy_for_reading_either(roles: frozenset[str]) -> None:
    open_read = PolicyFacts("open_read", "select", roles, False)
    assert lint_tables([table("a.t", {"learner_id"}, enabled=True, forced=True, policies=(SCOPED, open_read))], {}) == (Finding("a.t", "open-policy:open_read"),)


def test_the_cross_learner_policy_alone_leaves_the_table_without_a_scoped_policy() -> None:
    only = table("a.t", {"learner_id"}, enabled=True, forced=True, policies=(PolicyFacts("across", "select", frozenset({"socratic_ai_tutor_purge"}), False),))
    assert lint_tables([only], {}) == (Finding("a.t", "no-policy"),)


def test_findings_come_in_table_order_and_errors_are_told_from_notices() -> None:
    tables = [table("z.late", {"learner_id"}), table("a.early", {"learner_id"}), protected("m.fine", {"learner_id"})]
    findings = lint_tables(tables, {"m.fine": "owed"})
    assert findings == (Finding("a.early", "rls-not-enabled"), Finding("m.fine", "stale-exemption"), Finding("z.late", "rls-not-enabled"))
    assert errors_of(findings) == (findings[0], findings[2])
    assert [f.is_error for f in findings] == [True, False, True]


@pytest.mark.invariant("PLT-P2", "unit")
def test_a_known_gap_is_let_through_until_the_table_is_protected_and_then_it_is_a_notice() -> None:
    gap = {"family.learners": "004 owes it"}
    assert lint_tables([table("family.learners", {"learner_id"})], gap) == ()
    assert lint_tables([table("family.learners", {"learner_id"}, enabled=True)], gap) == ()
    assert lint_tables([table("family.learners", {"learner_id"}, enabled=True, forced=True, policies=(OPEN_FOR_ALL,))], gap) == ()
    assert lint_tables([protected("family.learners", {"learner_id"})], gap) == (Finding("family.learners", "stale-exemption"),)
    assert lint_tables([table("family.households", {"household_id"})], {"family.households": "wrong"}) == (Finding("family.households", "stale-exemption"),)
    assert lint_tables([table("family.other", {"learner_id"})], gap) == (Finding("family.other", "rls-not-enabled"),)  # a new table is not exempt


def test_no_table_is_exempt_by_default_so_every_learner_data_table_must_be_protected() -> None:
    assert dict(KNOWN_GAPS) == {}  # the ten tables of 004-family that were listed are locked by its migration (T046)
    for name, column in (("family.learner_gate", "learner_id"), ("family.learners", "learner_id"), ("progress.evidence", "learner_id")):
        assert lint_tables([table(name, {column})]) == (Finding(name, "rls-not-enabled"),)  # the default argument exempts nothing
        assert lint_tables([protected(name, {column})]) == ()


def test_a_table_knows_its_name_and_whether_it_is_protected() -> None:
    facts = protected("a.t", {"learner_id"})
    assert facts.name == "a.t" and facts.protected and facts.violations() == ()
    for broken in (table("a.t", set(), enabled=True, forced=True), table("a.t", set(), enabled=True, policies=(SCOPED,)), table("a.t", set(), forced=True, policies=(SCOPED,))):
        assert not broken.protected


# --- reading a policy's expressions -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("using", "check", "scoped"),
    [("(learner_id = current_setting('app.learner_id'::text, true))", None, True),
     ("(learner_id = current_setting('app.learner_id'::text, true))", "(learner_id = current_setting('app.learner_id'::text, true))", True),
     (None, "(learner_id = current_setting('app.learner_id'::text, true))", True),
     ("(guardian_id = current_setting('app.guardian_id'::text, true))", None, True),
     ("true", None, False), (None, None, False), ("(learner_id IS NOT NULL)", "true", False),
     ("(learner_id = current_setting('app.learner_id'::text, true))", "true", False),  # the check must be tied too
     ("(learner_id = current_setting('app.other'::text, true))", None, False)],
)
def test_a_policy_is_tied_to_a_scope_when_every_expression_mentions_the_learners_or_the_guardians_setting(using: str | None, check: str | None, scoped: bool) -> None:
    assert policy_is_scoped(using, check) is scoped


def test_a_policy_applies_to_a_known_command() -> None:
    for command in ("all", "select", "insert", "update", "delete"):
        assert PolicyFacts("p", command).command == command
    with pytest.raises(ValueError, match="^a policy applies to all, select, insert, update or delete$"):
        PolicyFacts("p", "truncate")


# --- a setting other than the scope's -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("using", "check", "expected"),
    [
        ("(learner_id = current_setting('app.learner_id'::text, true))", None, ()),
        ("(learner_id = current_setting('app.learner_id'::text, true)) OR (current_setting('app.role'::text, true) = 'ops'::text)", None, ("app.role",)),
        ("(current_setting('app.role', true) = 'ops')", "(current_setting('app.tenant', true) = 'x')", ("app.role", "app.tenant")),
        ("(NULLIF(current_setting('app.guardian_id', true), '') = ANY (guardian_ids))", None, ()),
        ("(true)", None, ()), (None, None, ()),
        ("(current_setting( 'app.role' , true) = 'ops')", None, ("app.role",)),
        ("(current_setting('search_path') = 'x')", None, ()),  # not an application setting
    ],
)
def test_the_settings_a_policy_reads_beyond_the_learners_and_the_guardians(using: str | None, check: str | None, expected: tuple[str, ...]) -> None:
    assert other_settings(using, check) == expected


@pytest.mark.invariant("PLT-P2", "unit")
def test_rows_a_statement_can_open_by_setting_something_are_a_notice_and_never_an_error() -> None:
    by_role = PolicyFacts("visible", "all", frozenset(), True, ("app.role",))
    ours = table("outcomes.ledger", {"learner_id"}, enabled=True, forced=True, policies=(by_role,))
    assert ours.setting_bypasses() == ("visible",) and ours.protected  # tied to the scope as well: not refused
    findings = lint_tables([ours, protected("outcomes.fine", {"learner_id"})], {})
    assert findings == (Finding("outcomes.ledger", "setting-bypass:visible"),)
    assert errors_of(findings) == () and not findings[0].is_error
    refused = table("outcomes.bad", {"learner_id"}, enabled=True, forced=True, policies=(PolicyFacts("p", "all", frozenset(), False, ("app.role",)),))
    assert [f.code for f in lint_tables([refused], {})] == ["setting-bypass:p", "open-policy:p", "no-policy"]  # and it does not excuse an open policy
    assert lint_tables([table("a.plain", {"note"}, policies=(by_role,))], {}) == ()  # only learner data is looked at
    assert lint_tables([ours], {"outcomes.ledger": "owed"}) == (Finding("outcomes.ledger", "setting-bypass:visible"), Finding("outcomes.ledger", "stale-exemption"))
