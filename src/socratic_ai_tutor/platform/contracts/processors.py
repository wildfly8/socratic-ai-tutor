"""The processor registry's startup check as other contexts use it (specs/009-platform FR-PLT-12, PLT-D13; `004-family` FAM-P2).

Every outbound adapter (speech, notifications, vision, the model gateway) is built for one entry of the registry and is configured with
the hosts it calls and the region it uses. At startup the composition root collects a `ProcessorDeclaration` from each and the
platform's `ensure_startup` stops the process if one is not what the registry says it is. The entry types and `entry_hash` are
`family.contracts`'s.
"""

from __future__ import annotations

from socratic_ai_tutor.platform.application.processors import Problem, ProcessorDeclaration, StartupCheckFailed

__all__ = ["Problem", "ProcessorDeclaration", "StartupCheckFailed"]
