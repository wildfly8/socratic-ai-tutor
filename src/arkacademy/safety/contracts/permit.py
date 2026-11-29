"""The processor and the permit a call that sends a child's words out of the service carries (`004-family` FAM-P2, FAM-D11).

`ProcessorEntry` and `ProcessorPermit` are `family.contracts`' own types since INTEGRATION 1 (2026-11-29): the stand-ins this module
carried (the shape `006-voice` uses) are gone, and the gate token satisfies `ProcessorPermit` as it is. A guard with no permit sends
nothing: a classifier that needs a processor the guardian did not accept does not run.
"""

from __future__ import annotations

from arkacademy.family.contracts import ProcessorEntry, ProcessorPermit

__all__ = ["ProcessorEntry", "ProcessorPermit"]
