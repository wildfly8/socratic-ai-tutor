"""The processor and the permit a call that sends a child's words out of the service carries (`004-family` FAM-P2, FAM-D11).

`ProcessorEntry` and `ProcessorPermit` are `family.contracts`' own types since INTEGRATION 1 (2026-11-29): the stand-ins this module
carried (the shape `006-voice` uses) are gone, and the gate token satisfies `ProcessorPermit` as it is. A guard with no permit sends
nothing: a classifier that needs a processor the guardian did not accept does not run.
"""

from __future__ import annotations

from arkacademy.family.contracts import ProcessorEntry, ProcessorPermit

__all__ = ["ContentOnlyPermit", "ProcessorEntry", "ProcessorPermit"]


class ContentOnlyPermit:
    """The permit of a call that carries no child's data: a text that educators wrote and a person approved is content, not a child's words,
    so the processor disclosure of a guardian does not apply (FAM-P2 is about a child's data). Used only to pre-approve authored content."""

    def permits(self, entry: ProcessorEntry) -> bool:
        return True
