"""The processor registry and the startup check of every outbound adapter (specs/009-platform T015, FR-PLT-12, PLT-D13; 004 FAM-P2)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.family.contracts import EndpointMismatch, ProcessorEntry, RegistryRow, entry_hash, verify_startup
from socratic_ai_tutor.platform.adapters.exporters import InMemoryExporter
from socratic_ai_tutor.platform.adapters.pg_registry import registry_insert_sql, sql_literal
from socratic_ai_tutor.platform.application.model_gateway import Routes, RouteSpec
from socratic_ai_tutor.platform.application.processors import (
    Problem,
    ProcessorDeclaration,
    Registry,
    RegistryCorrupt,
    StartupCheckFailed,
    check_declarations,
    ensure_startup,
)
from socratic_ai_tutor.platform.application.telemetry import Telemetry
from socratic_ai_tutor.shared.clock import ManualClock

CLAUDE = ProcessorEntry("claude-api", "Anthropic, PBC", "us", ("api.anthropic.com",), "the tutor's replies", ("redacted transcript", "tutor draft"))
SPEECH = ProcessorEntry("speech-platform", "Speech Vendor", "eu-central", ("stt.speech-platform.example", "tts.speech-platform.example"),
                        "recognition and synthesis", ("learner speech audio",))
RETIRED = ProcessorEntry("old-speech", "Somebody", "us", ("old.example",), "recognition", ("learner speech audio",))
ROWS = (RegistryRow(CLAUDE, frozenset({"core"})), RegistryRow(SPEECH, frozenset({"core", "audio"})), RegistryRow(RETIRED, frozenset({"core"}), active=False))


def declaration(entry: ProcessorEntry, **changes: object) -> ProcessorDeclaration:
    fields: dict[str, object] = {"entry": entry, "endpoints": entry.endpoints, "region": entry.region}
    return ProcessorDeclaration(**{**fields, **changes})  # type: ignore[arg-type]


# --- the registry -----------------------------------------------------------------------------------------------------------


def test_the_registry_holds_its_rows_and_finds_an_entry_by_the_hash_of_its_content() -> None:
    registry = Registry(ROWS)
    assert registry.rows() == ROWS and registry.get(entry_hash(CLAUDE)) == ROWS[0] and registry.get("0" * 64) is None
    assert Registry([]).rows() == ()


def test_the_registry_says_which_entries_a_consent_needs_and_never_a_retired_one() -> None:
    registry = Registry(ROWS)
    assert registry.required_for(frozenset({"core"})) == {entry_hash(CLAUDE), entry_hash(SPEECH)}
    assert registry.required_for(frozenset({"audio"})) == {entry_hash(SPEECH)}
    assert registry.required_for(frozenset({"core", "audio"})) == {entry_hash(CLAUDE), entry_hash(SPEECH)}
    assert registry.required_for(frozenset({"research"})) == frozenset() and registry.required_for(frozenset()) == frozenset()


def test_an_entry_is_in_the_registry_once_and_a_changed_entry_is_another_row() -> None:
    with pytest.raises(RegistryCorrupt, match="^an entry is in the registry once$"):
        Registry([ROWS[0], RegistryRow(CLAUDE, frozenset({"audio"}))])
    moved = ProcessorEntry("claude-api", "Anthropic, PBC", "global", CLAUDE.endpoints, CLAUDE.purpose, CLAUDE.data_categories)
    assert entry_hash(moved) != entry_hash(CLAUDE) and len(Registry([ROWS[0], RegistryRow(moved, frozenset({"core"}))]).rows()) == 2


# --- the startup check -----------------------------------------------------------------------------------------------------


@pytest.mark.invariant("PLT-P1", "unit")
def test_a_declaration_that_matches_an_active_entry_passes() -> None:
    registry = Registry(ROWS)
    assert check_declarations(registry, [declaration(CLAUDE), declaration(SPEECH), declaration(SPEECH, endpoints=(SPEECH.endpoints[0],))]) == ()
    ensure_startup(registry, [declaration(CLAUDE), declaration(SPEECH)])


@pytest.mark.invariant("PLT-P1", "unit")
@pytest.mark.parametrize(
    ("changes", "code"),
    [({"endpoints": ("api.anthropic.com", "elsewhere.example")}, "endpoint-mismatch"), ({"endpoints": ("elsewhere.example",)}, "endpoint-mismatch"),
     ({"endpoints": ()}, "endpoint-mismatch"), ({"region": "global"}, "region-mismatch"), ({"region": ""}, "region-mismatch")],
)
def test_an_adapter_configured_for_another_endpoint_or_region_than_its_entry_stops_the_process(changes: dict[str, object], code: str) -> None:
    registry = Registry(ROWS)
    assert check_declarations(registry, [declaration(CLAUDE, **changes)]) == (Problem(code, "claude-api"),)
    with pytest.raises(StartupCheckFailed) as raised:
        ensure_startup(registry, [declaration(SPEECH), declaration(CLAUDE, **changes)])
    assert raised.value.problems == (Problem(code, "claude-api"),) and str(raised.value) == f"processor check failed: {code}:claude-api"


@pytest.mark.invariant("PLT-P1", "unit")
def test_an_entry_the_registry_does_not_have_or_has_retired_stops_the_process() -> None:
    registry = Registry(ROWS)
    moved = ProcessorEntry("claude-api", "Anthropic, PBC", "global", CLAUDE.endpoints, CLAUDE.purpose, CLAUDE.data_categories)
    unknown = ProcessorEntry("new-vendor", "Somebody", "us", ("new.example",), "x", ("y",))
    assert check_declarations(registry, [declaration(moved), declaration(unknown), declaration(RETIRED)]) == (
        Problem("unknown-entry", "claude-api"), Problem("unknown-entry", "new-vendor"), Problem("retired-entry", "old-speech"))
    with pytest.raises(StartupCheckFailed, match="^processor check failed: unknown-entry:claude-api, unknown-entry:new-vendor, retired-entry:old-speech$"):
        ensure_startup(registry, [declaration(moved), declaration(unknown), declaration(RETIRED)])


def test_one_declaration_can_have_several_problems_and_none_stops_the_others_being_checked() -> None:
    registry = Registry(ROWS)
    problems = check_declarations(registry, [declaration(RETIRED, endpoints=("elsewhere.example",), region="global"), declaration(CLAUDE, region="global")])
    assert problems == (Problem("retired-entry", "old-speech"), Problem("endpoint-mismatch", "old-speech"), Problem("region-mismatch", "old-speech"),
                        Problem("region-mismatch", "claude-api"))


@given(st.lists(st.sampled_from(["api.anthropic.com", "other.example", "third.example"]), max_size=3), st.sampled_from(["us", "global", "eu-central"]))
def test_the_check_agrees_with_the_family_contracts_verify_startup(endpoints: list[str], region: str) -> None:
    problems = check_declarations(Registry(ROWS), [declaration(CLAUDE, endpoints=tuple(endpoints), region=region)])
    try:
        verify_startup(CLAUDE, endpoints=endpoints, region=region)
    except EndpointMismatch:
        assert problems
    else:
        assert problems == ()


def test_the_startup_check_says_how_many_adapters_it_checked_or_how_many_problems_it_found() -> None:
    exporter = InMemoryExporter()
    telemetry = Telemetry(exporter, ManualClock(), strict=True)
    registry = Registry(ROWS)
    ensure_startup(registry, [declaration(CLAUDE), declaration(SPEECH)], telemetry)
    with pytest.raises(StartupCheckFailed):
        ensure_startup(registry, [declaration(CLAUDE, region="global")], telemetry)
    assert [(f["name"], f["level"], f["attributes"]) for f in exporter.forms()] == [
        ("startup.check_passed", "info", {"count": 2}), ("startup.check_failed", "error", {"count": 1})]


def test_the_gateway_declares_every_route_to_the_startup_check() -> None:
    routes = Routes([RouteSpec.of(CLAUDE, "tutoring.realize", "claude-opus-5-5"), RouteSpec.of(CLAUDE, "safety.input_classifier", "claude-haiku-5-5", structured=True)])
    declarations = routes.declarations()
    assert len(declarations) == 2 and all(d.entry == CLAUDE and d.endpoints == ("api.anthropic.com",) and d.region == "us" for d in declarations)
    ensure_startup(Registry(ROWS), declarations)
    with pytest.raises(StartupCheckFailed):
        ensure_startup(Registry([ROWS[1]]), declarations)  # the registry does not have the entry the gateway sends to


# --- the INSERT of a reviewed migration ---------------------------------------------------------------------------------------


def test_a_text_becomes_a_sql_literal_with_its_quotes_doubled() -> None:
    assert sql_literal("plain") == "'plain'" and sql_literal("it's") == "'it''s'" and sql_literal("") == "''" and sql_literal("яблоко") == "'яблоко'"
    assert sql_literal("a'; DROP TABLE x; --") == "'a''; DROP TABLE x; --'"
    with pytest.raises(ValueError, match="^a literal holds no NUL character$"):
        sql_literal("a\x00b")


def test_the_insert_for_an_entry_carries_its_hash_and_every_value_quoted() -> None:
    entry = ProcessorEntry("ven'dor", "Legal, Inc", "us", ("a.example", "b.example"), "it's a purpose", ("audio", "text"))
    sql = registry_insert_sql(RegistryRow(entry, frozenset({"core", "audio"}), active=False))
    assert sql.startswith("INSERT INTO public.processor_registry") and entry_hash(entry) in sql and "'ven''dor'" in sql and "'it''s a purpose'" in sql
    assert "ARRAY['a.example', 'b.example']::text[]" in sql and "ARRAY['audio', 'core']::text[]" in sql and sql.rstrip().endswith("false);")
    assert registry_insert_sql(ROWS[0]).rstrip().endswith("true);")
