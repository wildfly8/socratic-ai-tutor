"""The nightly audits of the success criteria (specs/004-family SC-FAM-1, SC-FAM-2, and since FAM-2026-12-02 SC-FAM-4 and SC-FAM-5; T090,
T108) and the audit of the processor registry against the guardians' disclosures (FAM-P2).

Pure functions over what the nightly job reads: the gate's committed changes and the commit times of child-data rows, the
registry's rows and the gates. The readers of the job's own data (commit times in PostgreSQL) are not built; the audits are.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from arkacademy.family.contracts import RegistryRow, entry_hash
from arkacademy.family.domain.child_gate import GROUP_SESSION, ChildGate, Consent


@dataclass(frozen=True)
class GateCommit:
    child_id: str
    seq: int  # the commit order, across the gate and the writers
    consent: str  # the consent status after the change
    epoch: int
    scopes: frozenset[str]


@dataclass(frozen=True)
class ChildWrite:
    child_id: str
    seq: int
    scope: str  # the consent scope the write needed
    epoch: int | None = None  # the epoch the write's lesson started under, for a lesson's writes
    exempt: bool = False  # the closing of a lesson that was open at the revocation, and the purge (FAM-P1 (a))


@dataclass(frozen=True)
class Violation:
    child_id: str
    seq: int
    reason: str  # no-consent, scope-missing or epoch-changed


def audit_cutoff(history: Sequence[GateCommit], writes: Sequence[ChildWrite]) -> tuple[Violation, ...]:
    """SC-FAM-1: every child-data write, but the exempt ones, was committed while the child's consent was granted for its
    scope (and, for a lesson's write, under the epoch the lesson started in): zero violations is the criterion."""
    violations = []
    for write in writes:
        if write.exempt:
            continue
        before = [c for c in history if c.child_id == write.child_id and c.seq < write.seq]
        state = max(before, key=lambda c: c.seq, default=None)
        if state is None or state.consent != "granted":
            violations.append(Violation(write.child_id, write.seq, "no-consent"))
        elif write.scope not in state.scopes:
            violations.append(Violation(write.child_id, write.seq, "scope-missing"))
        elif write.epoch is not None and write.epoch != state.epoch:
            violations.append(Violation(write.child_id, write.seq, "epoch-changed"))
    return tuple(violations)


@dataclass(frozen=True)
class ClassRow:
    """A row of `011`'s class store that names children, as the nightly job reads it (SC-FAM-4): which children, the commit order and,
    for each, the epoch the child joined under. A removal is the one row that is exempt: it names the child that left."""

    child_ids: tuple[str, ...]
    seq: int
    epochs: tuple[int, ...]  # the epoch each named child joined under, in the order of `child_ids`
    removal: bool = False


def class_writes(rows: Sequence[ClassRow]) -> tuple[ChildWrite, ...]:
    """The class store as writes of child data that needed `group_session`: one per child a row names (FAM-D29: every such write
    holds that child's class token), so that `audit_cutoff` judges them as it judges a lesson's."""
    return tuple(
        ChildWrite(child_id, row.seq, GROUP_SESSION, epoch, exempt=row.removal)
        for row in rows for child_id, epoch in zip(row.child_ids, row.epochs, strict=True)
    )


def audit_class_cutoff(history: Sequence[GateCommit], rows: Sequence[ClassRow]) -> tuple[Violation, ...]:
    """SC-FAM-4: zero class-store rows naming a child after that child's `group_session` was removed, consent revoked or deletion
    committed, or under an epoch other than the one the child joined in, except the removal event itself."""
    return audit_cutoff(history, class_writes(rows))


@dataclass(frozen=True)
class RegistryFinding:
    kind: str  # hash-collision, unknown-entry or uncovered
    subject: str  # an entry hash, or a child id: never a guardian's contact or a child's words
    other: str = ""  # for unknown-entry and uncovered: the entry hash concerned


def audit_registry(rows: Sequence[RegistryRow], gates: Sequence[ChildGate]) -> tuple[RegistryFinding, ...]:
    """FAM-P2's registry side, read-only: (1) an entry is identified by the hash of its content, so two rows of different
    content under one hash mean an entry was rewritten or the identity is wrong (`hash-collision`); (2) a consented child's
    disclosure names only entries the registry has (`unknown-entry`); (3) it covers every active entry that the child's scopes
    need, or the guardian is still to be asked (`uncovered`, what `ReconsentService` asks for)."""
    findings: list[RegistryFinding] = []
    by_hash: dict[str, list[RegistryRow]] = {}
    for row in rows:
        by_hash.setdefault(entry_hash(row.entry), []).append(row)
    for digest, group in sorted(by_hash.items()):
        if len({row.entry for row in group}) > 1:
            findings.append(RegistryFinding("hash-collision", digest))
    for gate in sorted(gates, key=lambda g: g.child_id):
        if gate.consent is not Consent.GRANTED:
            continue
        findings += [RegistryFinding("unknown-entry", gate.child_id, digest) for digest in sorted(gate.disclosure - by_hash.keys())]
        needed = {digest for digest, group in by_hash.items() if any(row.active and row.scopes & gate.scopes for row in group)}
        findings += [RegistryFinding("uncovered", gate.child_id, digest) for digest in sorted(needed - gate.disclosure)]
    return tuple(findings)


def audit_class_entries(rows: Sequence[RegistryRow], published: Collection[str] = ()) -> tuple[RegistryFinding, ...]:
    """SC-FAM-5, the registry's side: no entry for a class purpose (a row whose scopes include `group_session`) is active unless the
    owner has published its disclosure. `published` holds the hashes the owner approved (the disclosure shown to guardians is the
    owner's to change, FAM-Q12): none until they decide, so any active class entry is a finding (`class-entry-unpublished`)."""
    return tuple(
        RegistryFinding("class-entry-unpublished", entry_hash(row.entry))
        for row in rows if row.active and GROUP_SESSION in row.scopes and entry_hash(row.entry) not in published
    )
