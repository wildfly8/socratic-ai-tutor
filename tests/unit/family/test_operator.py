"""The teacher is a class operator and never a guardian (FAM-D31, FR-FAM-15; task T106): the operator port and its fake, the default-deny
list of what an operator may do, the roster row's three fields, and the rule that an operator's scope reaches no household, guardian
contact, consent evidence, ledger or progress: a runtime test (every service and repository of this context refuses it before reading
anything) and an AST test (no module of this context accepts it as a parameter, and the operator module imports no household,
consent or ledger code)."""

from __future__ import annotations

import ast
import inspect
from dataclasses import fields
from datetime import date
from pathlib import Path

import pytest

from arkacademy.family.application import operator as operator_module
from arkacademy.family.application.consent import ConsentRequest
from arkacademy.family.application.operator import (
    OPERATOR_MAY,
    OPERATOR_MAY_NOT,
    FakeOperatorAuthenticator,
    OperatorAuthenticator,
    operator_may,
)
from arkacademy.family.contracts import ClassEligibility, RosterRow, roster_row
from arkacademy.family.domain.child_gate import SetDailyLimit
from arkacademy.shared.scope import ClassScope, OperatorScope, ScopeError
from tests.fixtures.family.world import World

SRC = Path(__file__).resolve().parents[3] / "src" / "arkacademy" / "family"
OPERATOR = OperatorScope("operator-synthetic-1")
TEACHER = ClassScope("class-synthetic-1", "operator-synthetic-1")


# --- what an operator may do -----------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I3", "unit")
def test_an_operator_may_run_the_class_and_nothing_else_and_an_unknown_action_is_refused() -> None:
    assert frozenset({"pause", "skip", "take-over", "end-class", "remove-child"}) == OPERATOR_MAY
    assert all(operator_may(action) for action in OPERATOR_MAY)
    assert OPERATOR_MAY.isdisjoint(OPERATOR_MAY_NOT)
    for action in OPERATOR_MAY_NOT:
        assert operator_may(action) is False
    assert {"grant-consent", "update-consent", "revoke-consent", "acknowledge-safety", "start-lesson", "read-household",
            "read-guardian-contact", "read-consent-evidence", "read-ledger", "read-progress"} <= OPERATOR_MAY_NOT
    assert operator_may("anything-else") is False and operator_may("") is False  # default deny


def test_the_fake_authenticator_knows_the_operators_it_was_given_and_says_it_is_a_fake() -> None:
    authenticator: OperatorAuthenticator = FakeOperatorAuthenticator({"credential-synthetic-1": "operator-synthetic-1"})
    assert authenticator.authenticate("credential-synthetic-1") == OPERATOR
    assert authenticator.authenticate("credential-unknown") is None and authenticator.authenticate("") is None
    assert FakeOperatorAuthenticator.development_only is True


# --- the roster row --------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAM-I3", "unit")
def test_the_roster_row_has_three_facts_and_a_nickname_and_never_the_reason_a_child_is_not_eligible() -> None:
    assert [f.name for f in fields(RosterRow)] == ["nickname", "present", "eligible", "has_floor"]
    for reason in ("safety-block", "group-scope-missing", "consent-not-granted", "no-class-minutes-left", "in-a-lesson"):
        row = roster_row("Mimi", True, ClassEligibility(False, reason), False)
        assert row == RosterRow("Mimi", True, False, False)
        assert reason not in repr(row)  # the guardian's choice and a safety block are not the teacher's to see
    assert roster_row("Mimi", False, ClassEligibility(True, "eligible"), True) == RosterRow("Mimi", False, True, True)


# --- runtime: nothing of this context accepts an operator's scope --------------------------------------------------------------


def services(world: World) -> list[tuple[str, object, str]]:
    """Every public method of the services that take a guardian's or a child's scope, with a name for the failure message."""
    out = []
    for name, service in (("household", world.household), ("consent", world.consent), ("safety_ack", world.safety_ack)):
        for method, _ in inspect.getmembers(type(service), inspect.isfunction):
            if not method.startswith("_"):
                out.append((f"{name}.{method}", service, method))
    return out


@pytest.mark.invariant("FAM-I3", "unit")
@pytest.mark.parametrize("scope", [OPERATOR, TEACHER], ids=["operator", "class"])
def test_no_service_of_the_context_reads_or_changes_anything_under_an_operators_scope(scope) -> None:
    world = World()
    guardian, (child,) = world.family()
    world.consent.grant(guardian, child, world.request())
    started = len(world.db.identities)
    tried = 0
    for _label, service, method in services(world):
        function = getattr(service, method)
        parameters = [p for p in inspect.signature(function).parameters if p != "self"]
        if "scope" not in parameters:
            continue
        args = {"scope": scope, "child_id": child, "cause_event_id": "cause-synthetic-1", "request": world.request(),
                "profile": None, "nickname": None, "age_band": 5, "interests": None, "contact": None, "channel": "sms"}
        call = {name: args[name] for name in parameters if name in args}
        with pytest.raises((ScopeError, AttributeError, TypeError, ValueError)):
            function(**call)
        tried += 1
    assert tried >= 8, "the test no longer reaches the services' scoped methods"
    assert [s for s, _ in world.db.identities[started:] if s is scope] == [], "a transaction began in an operator's scope"
    with pytest.raises(ScopeError, match="^a class operator's scope reaches no child's record$"):
        world.db.begin(scope=scope)
    assert world.gate(child).consent.value == "granted" and world.gate(child).blocks == frozenset()


@pytest.mark.invariant("FAM-I3", "unit")
@pytest.mark.parametrize("scope", [OPERATOR, TEACHER], ids=["operator", "class"])
def test_the_gate_and_the_stores_refuse_an_operators_scope_where_a_guardians_is_asked_for(scope) -> None:
    world = World()
    guardian, (child,) = world.family()
    world.consent.grant(guardian, child, world.request())
    with pytest.raises(ValueError, match="^a limit change carries a guardian scope$"):
        SetDailyLimit(scope, 1200, date(2027, 1, 18))  # type: ignore[arg-type]
    for call in (lambda: world.consent.revoke(scope, child), lambda: world.consent.delete(scope, child),  # type: ignore[arg-type]
                 lambda: world.consent.grant(scope, child, ConsentRequest(frozenset({"core"}), frozenset(), "v"))):  # type: ignore[arg-type]
        with pytest.raises((AttributeError, ScopeError)):
            call()
    assert world.gate(child).consent.value == "granted"


# --- AST: no module of the context takes an operator's scope, and the operator module reaches no household ------------------------


def modules() -> list[Path]:
    return sorted(p for p in SRC.rglob("*.py") if "__pycache__" not in p.parts)


def annotation_names(node: ast.AST | None) -> set[str]:
    return set() if node is None else {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}


@pytest.mark.invariant("FAM-I3", "unit")
def test_no_function_of_the_context_takes_an_operators_or_a_class_scope_as_a_parameter_and_none_but_the_operator_module_names_one() -> None:
    allowed = {SRC / "application" / "operator.py"}
    for path in modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for arg in [*node.args.args, *node.args.kwonlyargs, *node.args.posonlyargs]:
                    assert not annotation_names(arg.annotation) & {"OperatorScope", "ClassScope"}, (
                        f"{path.name}: {node.name} takes an operator's scope")
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        mentions = (names | imported) & {"OperatorScope", "ClassScope"}
        if mentions:
            assert path in allowed or path.name in ("memory.py", "pg_family.py", "scope.py"), (
                f"{path.name} names {sorted(mentions)}: only the operator module (and the refusals in the two databases) may")


@pytest.mark.invariant("FAM-I3", "unit")
def test_the_operator_module_imports_no_household_consent_gate_or_ledger_code() -> None:
    tree = ast.parse(Path(operator_module.__file__).read_text(encoding="utf-8"))
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported = {m for m in imported if not m.startswith("mutmut")}  # a mutation run instruments the module with its own trampoline
    assert imported <= {"__future__", "collections.abc", "types", "typing", "arkacademy.shared.ids", "arkacademy.shared.scope"}, imported
    forbidden = ("household", "consent", "child_gate", "ports", "gate_service", "purge", "safety_ack", "memory", "pg_family")
    assert not [m for m in imported if any(word in m for word in forbidden)]
