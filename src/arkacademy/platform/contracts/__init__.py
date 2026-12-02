"""What the platform context offers other contexts: the only module other contexts may import from it (constitution, Dependency Rules).

- the outbox relay: `OutboxRow`, `OutboxHandler`, `RetryLater`, `GiveUp`, `outbox_ddl`, `outbox_grants` (`contracts.outbox`);
- the model gateway: `ModelRequest`, `ModelReply`, `ModelFailure`, `FailureKind`, `ModelPort`, `SyncModelPort`, `Permit`
  (`contracts.model`);
- the cost export: `CostExport`, `CostLine` (`contracts.costs`);
- scheduled jobs: `Job`, `Every`, `Daily`, `Weekly` (`contracts.jobs`; a body raises `GiveUp` or `RetryLater` as an outbox handler does);
- telemetry: `TelemetryPort`, `TelemetryAttributes`, `NullTelemetry` and the registries of keys and names (`contracts.telemetry`);
- learner isolation: `bind_row`, `ScopedValue`, `ScopedCache`, `scoped_transaction`, `assert_rls_enforced` (`contracts.scope`);
- the processor registry's startup check: `ProcessorDeclaration` (`contracts.processors`);
- (PLT-2026-12-02) the room transport port and its latency budget (`contracts.room`), the group prompt (`contracts.class_prompt`), class
  timers and their jobs
  (`contracts.class_timers`), and the teacher console's backend and operator authenticator (`contracts.console`); import these modules,
  not the package's names.

Composition roots wire the implementations (`platform.application`, `platform.adapters`, `platform.model_gateway`); a context depends on
these names only.
"""

from .costs import CostExport, CostLine
from .jobs import Daily, Every, Job, Schedule, Weekly
from .model import FailureKind, ModelFailure, ModelPort, ModelReply, ModelRequest, Permit, PromptBlock, SyncModelPort, Usage
from .outbox import GiveUp, OutboxHandler, OutboxRow, OutboxSource, RetryLater, RetryPolicy, outbox_ddl, outbox_grants
from .processors import ProcessorDeclaration, StartupCheckFailed
from .scope import (
    ScopedCache,
    ScopedValue,
    assert_rls_enforced,
    bind_row,
    require_scope,
    scope_setting,
    scoped_transaction,
)
from .telemetry import Level, NullTelemetry, TelemetryAttributes, TelemetryPort, TelemetryRefused

__all__ = [
    "CostExport", "CostLine", "Daily", "Every", "FailureKind", "GiveUp", "Job", "Level", "ModelFailure", "ModelPort", "ModelReply",
    "ModelRequest", "NullTelemetry", "OutboxHandler", "OutboxRow", "OutboxSource", "Permit", "ProcessorDeclaration", "PromptBlock",
    "RetryLater", "RetryPolicy", "Schedule", "ScopedCache", "ScopedValue", "StartupCheckFailed", "SyncModelPort", "TelemetryAttributes",
    "TelemetryPort", "TelemetryRefused", "Usage", "Weekly", "assert_rls_enforced", "bind_row", "outbox_ddl", "outbox_grants",
    "require_scope", "scope_setting", "scoped_transaction",
]
