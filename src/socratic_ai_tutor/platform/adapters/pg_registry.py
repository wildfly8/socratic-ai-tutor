"""The processor registry in PostgreSQL (specs/009-platform T015, PLT-D13; `004-family` FAM-D11): loading it at startup, and writing the
`INSERT` of a new entry for a reviewed migration.

`load_registry` rebuilds each row's entry and checks that the hash stored beside it is the hash of its content, so a row that was
edited behind the trigger's back, or inserted with a wrong hash, stops the process (`RegistryCorrupt`). `registry_insert_sql` gives
the statement a migration file contains for an entry, with the hash computed and every value quoted: a migration that adds a processor is
the review of what guardians will be shown, and it is the owner's (AGENTS.md: changing the processor disclosure). The column `retention` is
`0005_platform_registry_retention.sql`'s: empty for an entry that states none, which is then the entry it always was.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from socratic_ai_tutor.family.contracts import ProcessorEntry, RegistryRow, entry_hash
from socratic_ai_tutor.platform.application.processors import Registry, RegistryCorrupt

__all__ = ["load_registry", "registry_insert_sql", "sql_literal"]

_ROWS = (
    "SELECT entry_hash, processor, legal_entity, region, endpoints, purpose, data_categories, scopes, active, retention "
    "FROM public.processor_registry ORDER BY created_at, entry_hash"
)


async def load_registry(connection: Any) -> Registry:
    rows: list[RegistryRow] = []
    for r in await connection.fetch(_ROWS):
        try:
            entry = ProcessorEntry(
                r["processor"], r["legal_entity"], r["region"], tuple(r["endpoints"]), r["purpose"], tuple(r["data_categories"]),
                r["retention"],
            )
        except ValueError as error:
            raise RegistryCorrupt("a registry row is not an entry") from error
        if entry_hash(entry) != r["entry_hash"]:
            raise RegistryCorrupt("a registry row's hash is not the hash of its content")
        rows.append(RegistryRow(entry, frozenset(r["scopes"]), bool(r["active"])))
    return Registry(rows)


def sql_literal(text: str) -> str:
    """A text as an SQL string literal: quotes doubled, no other escape (the migrations are run with standard conforming strings)."""
    if "\x00" in text:
        raise ValueError("a literal holds no NUL character")
    return "'" + text.replace("'", "''") + "'"


def _array(items: Iterable[str]) -> str:
    return "ARRAY[" + ", ".join(sql_literal(item) for item in items) + "]::text[]"


def registry_insert_sql(row: RegistryRow) -> str:
    """The statement that adds `row` to the registry, for a reviewed migration (the entry's hash is computed here)."""
    entry = row.entry
    return (
        "INSERT INTO public.processor_registry\n"
        "    (entry_hash, processor, legal_entity, region, endpoints, purpose, data_categories, scopes, retention, active)\n"
        f"VALUES ({sql_literal(entry_hash(entry))}, {sql_literal(entry.processor)}, {sql_literal(entry.legal_entity)}, "
        f"{sql_literal(entry.region)},\n"
        f"        {_array(entry.endpoints)}, {sql_literal(entry.purpose)}, {_array(entry.data_categories)}, "
        f"{_array(sorted(row.scopes))}, {sql_literal(entry.retention)}, {'true' if row.active else 'false'});\n"
    )
