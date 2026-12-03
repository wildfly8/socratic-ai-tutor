"""The processor and the permit a call that sends a child's words out of the service carries (`004-family` FAM-P2, FAM-D11).

`ProcessorEntry` and `ProcessorPermit` are `family.contracts`' own types. The permit is asked **with a purpose**:
`permits(entry, purpose)` (FAM-P2, `009` PLT-D4: a consent scope covers a purpose, not a processor alone), so a lesson's classifier
call asks under `lesson`. The gate token satisfies it as it is. `permitted` is the one place this context asks: it reads the permit
as the purpose-taking Protocol the model gateway asks (`platform.contracts.Permit`), and a permit that raises does not permit (fail
closed). A guard with no permit sends nothing: a classifier that needs a processor the guardian did not accept does not run
(SAF-D17).
"""

from __future__ import annotations

from socratic_ai_tutor.family.contracts import ProcessorEntry, ProcessorPermit

__all__ = ["ContentOnlyPermit", "ProcessorEntry", "ProcessorPermit", "permitted"]


def permitted(permit: ProcessorPermit | None, entry: ProcessorEntry, purpose: str) -> bool:
    """Whether `permit` covers `entry` for `purpose`: no permit, a refusal, a non-boolean answer and a raised exception are each a no."""
    if permit is None:
        return False
    try:
        return permit.permits(entry, purpose) is True
    except Exception:  # noqa: BLE001  (a permit that fails does not permit: nothing is sent)
        return False


class ContentOnlyPermit:
    """The permit of a call that carries no child's data: a text that educators wrote and a person approved is content, not a child's words,
    so the processor disclosure of a guardian does not apply (FAM-P2 is about a child's data), whatever the purpose. Used only to
    pre-approve authored content."""

    def permits(self, entry: ProcessorEntry, purpose: str) -> bool:
        return True
