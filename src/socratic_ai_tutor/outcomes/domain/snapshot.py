"""The snapshot: an immutable, content-addressed export of the pilot's data from which the decision is computed (specs/008-outcomes
OUT-I5 S1, A2; FR-OUT-8).

`Snapshot.build` puts every table in canonical order and names the snapshot by the hash of its content (the protocol it belongs to
and the tables), so the same data in any order has the same name and a stored snapshot can be verified against its name. The time
it was taken is a note, not part of the content. Once written, a snapshot is never changed: later data (a late survey response)
goes into a later snapshot and cannot change a decision that names this one.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import datetime

from .canonical import canonical, digest
from .rows import SnapshotTables


def _sorted(tables: SnapshotTables) -> SnapshotTables:
    return SnapshotTables(**{f.name: tuple(sorted(getattr(tables, f.name), key=canonical)) for f in dataclasses.fields(tables)})


@dataclass(frozen=True)
class Snapshot:
    protocol_hash: str
    taken_at: datetime
    tables: SnapshotTables
    hash: str

    @staticmethod
    def content_hash(protocol_hash: str, tables: SnapshotTables) -> str:
        return digest({"protocol_hash": protocol_hash, "tables": tables})

    @staticmethod
    def build(protocol_hash: str, taken_at: datetime, tables: SnapshotTables) -> Snapshot:
        ordered = _sorted(tables)
        return Snapshot(protocol_hash, taken_at, ordered, Snapshot.content_hash(protocol_hash, ordered))

    def verify(self) -> bool:
        """Whether the snapshot is what its name says it is (A2)."""
        return self.hash == Snapshot.content_hash(self.protocol_hash, self.tables)
