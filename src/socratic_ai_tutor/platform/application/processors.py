"""The processor registry and the check of every outbound adapter at startup (specs/009-platform T015, FR-PLT-12, PLT-D13;
`004-family` FAM-D11, FAM-P2).

The registry is the set of processors, with their country or region, endpoints, purpose and data categories, that a guardian can be
shown and accept: immutable, content-addressed entries (`family.contracts.ProcessorEntry`, identified by `entry_hash`) written by
reviewed migrations. This module is its in-memory form, loaded at startup (`adapters.pg_registry`), and the startup check. An adapter
declares the entry it is configured for and what it will actually call (`ProcessorDeclaration`); `ensure_startup` stops the process
(`StartupCheckFailed`) if a declared entry is not in the registry, is retired, or does not match the endpoints and the region the adapter
is configured with: a partner that moves its processing, or a configuration that was changed, can never send a learner's data to a
place no guardian was shown.

The semantics of the entries are `004-family`'s (their types and `entry_hash` are imported from its contracts, not copied).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from socratic_ai_tutor.family.contracts import ProcessorEntry, RegistryRow, entry_hash
from socratic_ai_tutor.platform.domain.telemetry import Level

from .telemetry import Telemetry

__all__ = ["Problem", "ProcessorDeclaration", "Registry", "RegistryCorrupt", "StartupCheckFailed", "check_declarations", "ensure_startup"]


class RegistryCorrupt(Exception):
    """The registry holds two rows with one hash, or a row whose hash is not the hash of its content."""


@dataclass(frozen=True)
class ProcessorDeclaration:
    """What an outbound adapter says about itself at startup: the entry it was built for and where it is configured to send."""

    entry: ProcessorEntry
    endpoints: tuple[str, ...]  # the hosts it will call
    region: str  # the region it will use


class Registry:
    """The registry's rows (`family.contracts.ProcessorRegistry`): immutable once built; a changed entry is a different row."""

    def __init__(self, rows: Iterable[RegistryRow]) -> None:
        by_hash: dict[str, RegistryRow] = {}
        for row in rows:
            digest = entry_hash(row.entry)
            if digest in by_hash:
                raise RegistryCorrupt("an entry is in the registry once")
            by_hash[digest] = row
        self._by_hash = by_hash
        self._rows = tuple(by_hash.values())

    def rows(self) -> tuple[RegistryRow, ...]:
        return self._rows

    def get(self, digest: str) -> RegistryRow | None:
        return self._by_hash.get(digest)

    def required_for(self, scopes: frozenset[str]) -> frozenset[str]:
        """The hashes of the active entries that the consent `scopes` need: what a guardian's disclosure must cover (FAM-D11)."""
        return frozenset(digest for digest, row in self._by_hash.items() if row.active and not row.scopes.isdisjoint(scopes))


@dataclass(frozen=True)
class Problem:
    code: str  # unknown-entry, retired-entry, endpoint-mismatch, region-mismatch
    processor: str


def check_declarations(registry: Registry, declarations: Iterable[ProcessorDeclaration]) -> tuple[Problem, ...]:
    """What is wrong with the adapters' declarations, in the order given: an entry the registry does not have, a retired one, endpoints
    that are not all the entry's, a region that is not the entry's."""
    problems: list[Problem] = []
    for declaration in declarations:
        entry = declaration.entry
        row = registry.get(entry_hash(entry))
        if row is None:
            problems.append(Problem("unknown-entry", entry.processor))
            continue
        if not row.active:
            problems.append(Problem("retired-entry", entry.processor))
        configured = set(declaration.endpoints)
        if not configured or not configured <= set(entry.endpoints):
            problems.append(Problem("endpoint-mismatch", entry.processor))
        if declaration.region != entry.region:
            problems.append(Problem("region-mismatch", entry.processor))
    return tuple(problems)


class StartupCheckFailed(Exception):
    """An outbound adapter is not what the registry says it is; the process must not start. `problems` name the processors."""

    def __init__(self, problems: Iterable[Problem]) -> None:
        self.problems = tuple(problems)
        super().__init__("processor check failed: " + ", ".join(f"{p.code}:{p.processor}" for p in self.problems))


def ensure_startup(registry: Registry, declarations: Iterable[ProcessorDeclaration], telemetry: Telemetry | None = None) -> None:
    """The startup check of FAM-P2 S5 for every adapter at once: returns when all declarations match the registry, raises otherwise."""
    declared = tuple(declarations)
    problems = check_declarations(registry, declared)
    if problems:
        if telemetry is not None:
            telemetry.log(Level.ERROR, "startup.check_failed", telemetry.attrs(count=len(problems)))
        raise StartupCheckFailed(problems)
    if telemetry is not None:
        telemetry.log(Level.INFO, "startup.check_passed", telemetry.attrs(count=len(declared)))
