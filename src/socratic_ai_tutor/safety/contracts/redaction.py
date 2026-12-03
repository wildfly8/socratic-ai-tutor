"""Deterministic redaction, for `006-voice` at the edge and for the input guard (specs/005-safety FR-SAF-2, SAF-D5, SAF-D12).

```python
class Redaction(Protocol):
    def redact(self, text: str) -> RedactedText: ...
```

The gateway runs in its own process, so the rules themselves are published, not only their type: `default_redaction()` is the
policy's English and Korean personal-information patterns (addresses, phone numbers, emails, full names, resident
registration numbers, apartment and road-name addresses, kindergarten and school names), local and deterministic.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Protocol

from socratic_ai_tutor.shared.childdata import RedactedText

from ..domain.policy import GuardPolicy, default_policy
from ..domain.redaction import redact


class Redaction(Protocol):
    def redact(self, text: str) -> RedactedText: ...


class DeterministicRedaction:
    def __init__(self, policy: GuardPolicy) -> None:
        self._policy = policy

    def redact(self, text: str) -> RedactedText:
        """The text with its personal information replaced by placeholders. Blank text, which a `RedactedText` cannot
        hold, is refused with `ValueError`; use `redact_text` where a plain string is wanted."""
        return RedactedText(redact(text, self._policy).text)


@lru_cache(maxsize=1)
def default_redaction() -> DeterministicRedaction:
    return DeterministicRedaction(default_policy())


def redact_text(text: str) -> str:
    """The same rules, as a plain string in and out (total), for a caller that wraps the result itself."""
    return redact(text, default_redaction()._policy).text


__all__ = ["DeterministicRedaction", "RedactedText", "Redaction", "default_redaction", "redact_text"]
