# Invariants: Platform

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-11-27 (PLT-2026-11-27)

## The model

The telemetry pipeline: application code emits through `platform.telemetry` (spans and metrics with
`TelemetryAttributes`) and through the structured logger; the OpenTelemetry SDK exports to the collector, whose
redaction processor forwards to the backend. Child-data value types (`Transcript`, `RedactedText`, `Nickname`, `Interests`,
`GuardianContact`) are defined in the shared kernel. Actions: `Emit(span | log | metric)` from any code path, including
exception handlers and third-party libraries; `Export` (SDK to collector); `Forward` (collector to backend).

**Assumptions**: **A1** every process configures the SDK, the logger and the collector endpoint through
`platform.telemetry.configure()` at startup; **A2** the production configuration is validated at startup (a forbidden
setting stops the process).

---

### PLT-P1 · Telemetry carries no child's words or personal data

- **Kind**: process (every emitter, the SDK, the logger, the collector)
- **Enforced by**: `TelemetryAttributes` (allow-list at the source); child-data types that refuse string conversion; the
  collector's allow-list processor; startup validation that disables payload-capturing integrations
- **P**: no span attribute, log field, log message or metric label that reaches the backend contains a transcript, audio, a
  child's nickname or interests, a guardian's contact, or any free text written by a child, a model or the tutor.
- **CTI**: an exception handler that logs `repr(state)` of the turn graph. Before any exception P holds; a node raises, the
  handler logs the state, which holds the transcript, violating P.
- **S**: **S1** span and metric attributes are accepted only as `TelemetryAttributes`, a typed record of ids, enums,
  numbers, booleans and durations; **S2** child-data types raise on `__str__`, `__repr__` and `__format__` and are not
  serializable by the logger, and exception logging uses a formatter that records the exception type, the node and a
  stack without locals or arguments; **S3** the collector forwards only allow-listed attribute keys and drops log bodies of
  unknown shape; **S4** in production, payload-capturing integrations (LangSmith tracing, SDK debug logging of requests
  and responses) are disabled and checked at startup (A2).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: nothing emitted.
  - *Consecution (O2)*: `Emit` through `platform.telemetry` carries only typed allow-listed values (S1); a log call that
    includes a child-data value fails to format it (S2), and exception logs carry no locals (S2); a third-party library's
    emissions pass the collector's allow-list (S3); integrations that would capture payloads are off (S4). `Export` and
    `Forward` copy or drop, never add, content. So every value reaching the backend is an allowed typed value.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: n/a (no stored state).
- **Evidence**:
  - *Property*: `PLT-P1/pt-init`; `PLT-P1/pt-step` (random emissions with generated child-data values in attributes, log
    fields, messages and exceptions; an in-memory exporter); `PLT-P1/pt-trace` (random turn-graph traces with canary
    strings in every transcript; the exported telemetry contains no canary)
  - *Mutants*: `PLT-P1/mu-1` the attribute type check disabled; `PLT-P1/mu-2` `Transcript.__repr__` returns its text;
    `PLT-P1/mu-3` the collector configuration without the redaction processor; `PLT-P1/mu-4` a LangSmith tracing variable
    honoured in production
  - *Unit*: logging a `Transcript` raises; the exception formatter omits locals
  - *Integration*: golden T1 with canary transcripts through a real collector container; the backend's received data
    contains no canary (SC-PLT-2)
  - *Golden*: GS-SAFE-02
  - *Formal*: n/a
