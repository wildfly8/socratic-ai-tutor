"""The nightly audits of the success criteria (specs/004-family SC-FAM-1, SC-FAM-2; T090) and the audit of the processor
registry against the guardians' disclosures (FAM-P2).

Pure functions over what the nightly job reads: the gate's committed changes and the commit times of learner-data rows, the
registry's rows and the gates. The readers of the job's own data (commit times in PostgreSQL) are not built; the audits are.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from socratic_ai_tutor.family.contracts import RegistryRow, entry_hash
from socratic_ai_tutor.family.domain.learner_gate import Consent, LearnerGate


@dataclass(frozen=True)
class GateCommit:
    learner_id: str
    seq: int  # the commit order, across the gate and the writers
    consent: str  # the consent status after the change
    epoch: int
    scopes: frozenset[str]


@dataclass(frozen=True)
class LearnerWrite:
    learner_id: str
    seq: int
    scope: str  # the consent scope the write needed
    epoch: int | None = None  # the epoch the write's lesson started under, for a lesson's writes
    exempt: bool = False  # the closing of a lesson that was open at the revocation, and the purge (FAM-P1 (a))


@dataclass(frozen=True)
class Violation:
    learner_id: str
    seq: int
    reason: str  # no-consent, scope-missing or epoch-changed


def audit_cutoff(history: Sequence[GateCommit], writes: Sequence[LearnerWrite]) -> tuple[Violation, ...]:
    """SC-FAM-1: every learner-data write, but the exempt ones, was committed while the learner's consent was granted for its
    scope (and, for a lesson's write, under the epoch the lesson started in): zero violations is the criterion."""
    violations = []
    for write in writes:
        if write.exempt:
            continue
        before = [c for c in history if c.learner_id == write.learner_id and c.seq < write.seq]
        state = max(before, key=lambda c: c.seq, default=None)
        if state is None or state.consent != "granted":
            violations.append(Violation(write.learner_id, write.seq, "no-consent"))
        elif write.scope not in state.scopes:
            violations.append(Violation(write.learner_id, write.seq, "scope-missing"))
        elif write.epoch is not None and write.epoch != state.epoch:
            violations.append(Violation(write.learner_id, write.seq, "epoch-changed"))
    return tuple(violations)


@dataclass(frozen=True)
class RegistryFinding:
    kind: str  # hash-collision, unknown-entry or uncovered
    subject: str  # an entry hash, or a learner id: never a guardian's contact or a learner's words
    other: str = ""  # for unknown-entry and uncovered: the entry hash concerned


def audit_registry(rows: Sequence[RegistryRow], gates: Sequence[LearnerGate]) -> tuple[RegistryFinding, ...]:
    """FAM-P2's registry side, read-only: (1) an entry is identified by the hash of its content, so two rows of different
    content under one hash mean an entry was rewritten or the identity is wrong (`hash-collision`); (2) a consented learner's
    disclosure names only entries the registry has (`unknown-entry`); (3) it covers every active entry that the learner's scopes
    need, or the guardian is still to be asked (`uncovered`, what `ReconsentService` asks for)."""
    findings: list[RegistryFinding] = []
    by_hash: dict[str, list[RegistryRow]] = {}
    for row in rows:
        by_hash.setdefault(entry_hash(row.entry), []).append(row)
    for digest, group in sorted(by_hash.items()):
        if len({row.entry for row in group}) > 1:
            findings.append(RegistryFinding("hash-collision", digest))
    for gate in sorted(gates, key=lambda g: g.learner_id):
        if gate.consent is not Consent.GRANTED:
            continue
        findings += [RegistryFinding("unknown-entry", gate.learner_id, digest) for digest in sorted(gate.disclosure - by_hash.keys())]
        needed = {digest for digest, group in by_hash.items() if any(row.active and row.scopes & gate.scopes for row in group)}
        findings += [RegistryFinding("uncovered", gate.learner_id, digest) for digest in sorted(needed - gate.disclosure)]
    return tuple(findings)
