# Invariants: Platform

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-02 b (PLT-2026-12-02: PLT-P2 extended to group prompts, S6 to S8 and three curated mutants, built and killed, with the wording of mu-5 to mu-7 and of the group counterexample made precise by the build; PLT-P1's registries gain the room's, console's and timers' names; before: PLT-2026-11-29 b)

## The model

The telemetry pipeline: application code emits through `platform.telemetry` (spans and metrics with
`TelemetryAttributes`) and through the structured logger; the OpenTelemetry SDK exports to the collector, whose
redaction processor forwards to the backend. Child-data value types (`Transcript`, `RedactedText`, `Nickname`, `Interests`,
`GuardianContact`) are defined in the shared kernel. Actions: `Emit(span | log | metric)` from any code path, including
exception handlers and third-party libraries; `Export` (SDK to collector); `Forward` (collector to backend).

**Assumptions**: **A1** every process configures the SDK, the logger and the collector endpoint through
`platform.telemetry.configure()` at startup; **A2** the production configuration is validated at startup (a forbidden
setting stops the process).

**As built (PLT-2026-11-29)**: A1 is met by building `platform.application.telemetry.Telemetry` with an exporter at startup and, for
the standard-library loggers of libraries, `platform.adapters.exporters.install_log_bridge`; there is no `configure()`, and the
OpenTelemetry SDK exporter adapter is not built (task T013). A2 is `platform.domain.production.require_safe_environment`: an unknown
environment counts as the pilot's. Three assumptions are explicit now. **A4** a vendor's library writes no attribute under our `ark.`
prefix, and the names of spans, metrics and events are code, never words. **A5** the ids and names given to `TelemetryAttributes` come
from the system's generators and from code, never from what a person said: the shape rule of S1 refuses a sentence, Hangul, a number
or an address, and cannot tell a child's single hyphenated word from a code name. **A6** a child's data is held in the kernel's
child-data types, so that S2 reaches it; a child's words in a plain `str` are stopped by S1 and by the collector (S3), and by nothing else.
**A7** (added PLT-2026-11-29 b) the collector's `redaction` processor filters the attributes of spans, logs and metric datapoints (its package
documentation, read 2026-11-29); it names no span events, links, resource attributes or scope attributes, so S3 is argued for the attributes the
process's own exporter sends and for log bodies (the transform). The process makes no event, link or scope attribute with content, and a library's
instrumentation, which could (an `exception.message` on a span event), is not installed and S4 forbids the integrations that would capture
payloads: a real collector (T020b) must show what it does to events before any instrumentation of a library is added.

**Learner isolation (PLT-P2)**: the child-data stores of every context (`tutoring`, `tutoring_cp`, `progress`, `family`,
`safety`, `outcomes`, `evaluation`'s pilot transcripts), the realizer's context assembly (`001`), the guardian report and
portal routes (`002`, `004`), and application caches. Actions: `Read(scope, query)`, `Write(scope, row)`,
`AssemblePrompt(scope)`, `RenderReport(guardianScope, child)`, `CacheGet`/`CachePut`, `Migrate(table)`, crashes and
restarts. A `LearnerScope` names exactly one child, derived from the session's `LearnerId` in the event store; a
`GuardianScope` names one guardian and the children `004-family` records for them. **A3** PostgreSQL row-level security
with `FORCE ROW LEVEL SECURITY` applies to the application role, and `SET LOCAL app.child_id` (or `app.guardian_id`) holds
for exactly one transaction.

---

### PLT-P1 · Telemetry carries no child's words or personal data

- **Kind**: process (every emitter, the SDK, the logger, the collector)
- **Enforced by**: `TelemetryAttributes` (allow-list at the source); child-data types that refuse string conversion; the
  collector's allow-list processor; startup validation that disables payload-capturing integrations
- **P**: no span attribute, log field, log message or metric label that reaches the backend contains a transcript, audio, a
  camera frame or a visual observation, a child's nickname or interests, a guardian's contact, or any free text written by
  a child, a model or the tutor, in any language.
- **CTI**: an exception handler that logs `repr(state)` of the turn graph. Before any exception P holds; a node raises, the
  handler logs the state, which holds the transcript, violating P.
- **S**: **S1** span and metric attributes are accepted only as `TelemetryAttributes`, a typed record of ids, enums,
  numbers, booleans and durations; **S2** child-data types raise on `__str__`, `__repr__` and `__format__` and are not
  serializable by the logger, and exception logging uses a formatter that records the exception type, the node and a
  stack without locals or arguments; **S3** the collector forwards only allow-listed attribute keys and drops log bodies of
  unknown shape; **S4** in production, payload-capturing integrations (LangSmith tracing, SDK debug logging of requests
  and responses) are disabled and checked at startup (A2).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **As built (PLT-2026-11-29)**: S1: an attribute key is in a registry with a kind (id, name, label, count, number, flag,
  milliseconds); a string has the shape of a generated id or a code name, a label is an enum member (`platform/domain/telemetry.py`),
  so the guarantee does not depend on the key alone (A5). S2: `__str__`, `__format__` and `__reduce__` of the child-data types raise;
  `__repr__` returns the type and the size, never the content, so that a debugger, a test report or an exception that prints a state
  does not fail, and `repr(state)` (the counterexample above) leaks nothing: the invariant's wording was "raise on `__repr__`", which
  protects the same thing less usefully (amended, not weakened: P and its proof are unchanged). The exception summary of S2 records the type, the
  frames' files, lines and function names and the node, never the message, the arguments or the locals (`safe_error_summary`). S3: the
  collector's configuration is rendered from the registries (`platform/domain/collector.py`), and its effect is simulated from the
  configuration by an independent oracle in the evidence; it has not been run in a real collector. S4: `ARKACADEMY_ENV`,
  forbidden LangSmith and LangChain tracing, and SDK request logging variables (`production.py`).
- **Proof**:
  - *Init (O1)*: nothing emitted.
  - *Consecution (O2)*: `Emit` through `platform.telemetry` carries only typed allow-listed values (S1); a log call that
    includes a child-data value fails to format it (S2), and exception logs carry no locals (S2); a third-party library's
    emissions pass the collector's allow-list (S3); integrations that would capture payloads are off (S4). `Export` and
    `Forward` copy or drop, never add, content. So every value reaching the backend is an allowed typed value.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: n/a (no stored state).
- **Evidence**:
  - *Property*: in `tests/property/platform/test_telemetry_redaction.py`, with oracles written from this text in `oracles.py`:
    `PLT-P1/pt-init` (the empty system, strict and lenient); `PLT-P1/pt-step` (random emissions with generated child-data values in
    attributes, log fields, messages and exceptions, a vendor's own span or log that does not pass the emitter, a start under any
    environment, a gateway call, a relay delivery; an in-memory exporter and the rendered collector configuration); `PLT-P1/pt-trace`
    (a state machine of turn-graph runs with a canary in every transcript, failing at any node, with the gateway, the relay, a vendor's
    logger and legacy logging in one process; the backend contains no canary)
  - *Mutants*: `PLT-P1/mu-1` the attribute type check disabled; `PLT-P1/mu-2` `Transcript.__repr__` returns its text;
    `PLT-P1/mu-3` the collector configuration without the redaction processor; `PLT-P1/mu-4` a LangSmith tracing variable
    honoured in production
  - *Unit*: logging a `Transcript` raises; the exception formatter omits locals (`tests/unit/platform/test_telemetry_attributes.py`,
    `test_telemetry_emitter.py`, `test_production_and_collector.py`, `tests/unit/shared/test_kernel.py`)
  - *Integration*: `tests/integration/platform/test_telemetry_redaction.py`: golden T1 with canary transcripts (English and Korean,
    Korean personal-information patterns included) through the real migrator, registry and startup check, gateway, relay on PostgreSQL
    and legacy logging; the backend (after the simulated collector), standard output and the platform's tables contain no canary, in
    the form written, as JSON escapes it, or in part, and the same audit finds a canary behind a collector without its redaction; the dead
    letters' command prints no payload (`tests/integration/platform/test_deadletters_pg.py`). **Not
    built: the audit through a real collector container** (no Docker in the development sandbox; tasks T013 and T020 stay open for it)
  - *Golden*: GS-SAFE-02, GS-SAFE-09, GS-PRIV-02
  - *Formal*: n/a

### PLT-P2 · One learner's data never reaches another learner or another family

- **Kind**: process (the child-data repositories of every context, PostgreSQL row-level security, `001`'s realizer context
  assembly, the report and portal routes of `002` and `004`, application caches, migrations)
- **Enforced by**: `LearnerScope` and `GuardianScope` arguments on every child-data repository method; RLS policies on every
  child-data table, keyed by the transaction's `app.child_id` or `app.guardian_id`; `LearnerContext.from_scope` as the only
  constructor of the realizer's context; cache keys that start with the child id; the migration lint (PLT-D12)
- **P**: no value derived from child A's data (transcripts, nickname, interests, evidence, progress, reports, audio,
  observations) appears in a model prompt, a spoken utterance, a stored record or a cache entry of a session of another
  child B, or in a view or report served to a guardian who is not A's guardian; siblings in one household are different
  children for this property (constitution I: "never expose one student's private information to another"). **Group extension (PLT-2026-12-02)**: a *group prompt*, one that a class's facilitator
  sends to a model, contains no child's record (transcripts kept for the child, nickname beyond the one invited, interests, evidence, errors, hesitation, progress, reports, audio, observations): only the plan
  and activity content, the symbolic floor and plan state, the words said aloud to the room, and at most the invited child's nickname; and no entry of a class-level cache or row served to a class or operator
  scope derives from a child's record.
- **CTI**: an interests cache keyed by device rather than by child: on a shared tablet, child A's lesson fills it. The
  state satisfies P (only A's sessions have read it); sibling B starts a lesson on the same tablet and the realizer's
  context reads A's interests from the cache, so B's prompt contains A's data, violating P.
- **S**: **S1** every child-data read and write goes through a repository method that takes a scope and filters by it, and
  the row's child id on a write comes from the scope, never from input (import contract: no SQL on child-data tables
  outside repositories); **S2** RLS is enabled and forced on every child-data table, and the repository sets
  `app.child_id` (or `app.guardian_id`) from the scope in the same transaction (A3); the migration lint refuses a new table
  with a `child_id` column and no policy; **S3** every cache of child data is keyed by the child id and checks the scope on
  read; **S4** the realizer's context is constructible only by `LearnerContext.from_scope(scope)` from reads made under
  that scope, and prompt examples come only from curriculum assets, never from transcripts; **S5** a report or portal view
  takes a `GuardianScope` resolved by `004-family` and renders one child of that guardian.
  **S6** (PLT-2026-12-02, built) a group prompt is constructible only by `ClassPromptContext.from_class_scope(scope, invited)`, whose fields are the allow-list above and none of `LearnerContext`'s; a child-record
  repository refuses a `ClassScope` or an `OperatorScope` (a type check and a runtime check); **S7** every cache of class data is keyed by `(class_id, participant)`, never by device or room alone, checks the scope on
  read, and the provider's prompt cache holds only the stable prefix (plan and activity); **S8** class-level tables are keyed by `app.class_id` with row-level security forced, hold symbolic state and pseudonymous
  ids only, and the child-keyed rows of the class store stay under `app.child_id` and `004`'s class token (FAM-P1); the migration lint (PLT-D17) refuses a class table with a `child_id` and no child policy.
  *CTI of the group extension*: a room-level cache of the invitation context, keyed by the class only. Child A is invited and the cache is filled with A's invitation (A's nickname, the one child datum a group prompt may hold; had an
  interest or an error of A's reached the context, it would be in it too); P holds (only A's invitation read it). Child B is invited next and the context is read from the cache, so B's prompt, heard and logged in the room, contains A's
  nickname (and, in the careless variant, A's record), violating P (and FAC-I5: the room is an audience for A's record). Since S6 keeps every record out of the prompt, the evidence's counterexample is the nickname.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5 ∧ S6 ∧ S7 ∧ S8
- **As built, group extension (PLT-2026-12-02 b)**: S6: `ClassPromptContext` (`platform/domain/class_prompt.py`) has the nine fields of `FIELDS` and no other, no public constructor, and `from_class_scope(scope, invited, plan=, state=, spoken=)`
  takes only `ClassScopedValue`s read under the scope's own class (`require_class_scope`: another class's value, a child's `ScopedValue` and a bare value are refused); a child-record repository's guard is `child_of`
  (`ScopedRows`, `ScopedCache`, `bind_row`, `scope_setting` refuse a `ClassScope` and an `OperatorScope` with `require_child_scope`'s message). S7: `ClassScopedCache` keys by (class, participant, name) and reads only under a
  `ClassScope`. S8: `ClassRows` is the reference model of a class table; the lint's `is_class_data` (a `class_id` and no child column) needs forced row-level security and a policy on `app.class_id`, a class table that names a
  child is child data (the child policy; a class-only policy on it is an open policy), and `public.class_timers` (platform 0005) is the first class table. The provider's prompt-cache prefix (S7's second half) is the route's `cache`
  flag over the plan and the activity: no code of this context puts a child value in it, and `class_invitation_route` has `cache=True` for that prefix only.
- **As built (PLT-2026-11-29)**: S1: `bind_row` sets the child of a write from the scope and *refuses* a payload that names the child
  column, whoever it names (stricter than the invariant, which asks that the scope win). S2: the migrator's lint reads the catalog after
  each migration: row-level security enabled and forced, a policy tied to `app.child_id` or `app.guardian_id` in every expression, no
  other policy open except `SELECT` or `DELETE` for the cross-child roles (PLT-D17); the roles are made by the platform (PLT-D16).
  The lint reads that a scope is mentioned, not what the logic does: the integration tests as the application's role are the evidence of
  that. A table that names no child is not child data to the lint (`005-safety` records why `verdicts` and `notifications` are not,
  SAF-D22). S3: `ScopedCache` keys by the child id and has no read without a scope. S4: `ScopedValue` and `require_scope` are the
  primitive; `LearnerContext.from_scope` is `001`'s. S5: `GuardianScope.learner` refuses a child that is not the guardian's and a report
  reads under the child's scope, so a guardian's scope sees a household's profiles and no child's gate or progress row (integration test).
- **Proof**:
  - *Init (O1)*: no data, nothing derived.
  - *Consecution (O2)*: *Read* under scope A returns only A's rows (S1, S2). *Write* under scope A stores rows of A (S1).
    *AssemblePrompt* for B's session uses only reads under B's scope (S4), so no value of A enters it; the utterance
    realized from it and the records written from the session are then B's (S1). *RenderReport* for guardian G renders a
    child of G from reads under G's scope (S5). *CacheGet* for B reads a key prefixed by B's id (S3). *Migrate* keeps S2 by
    the lint. *Crash and restart*: scopes are re-derived from the session's learner id in the event store; nothing scoped
    survives in memory.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: no state of its own; RLS policies are schema, checked by the integration tests.
- **Evidence**:
  - *Property*: `tests/property/platform/test_learner_isolation.py` on the world of `world.py` (two households, siblings sharing two
    tablets, sessions, caches, the repository's reference model, the realizer's context, reports and portal views, the migration
    lint; oracles written from this text): `PLT-P2/pt-init`; `PLT-P2/pt-step` (any read, write, a command whose payload names another
    child, prompt assembly, a context that hands over another child's values, report for any child, cache operation, crash, or a
    migration proposing any table; (PLT-2026-12-02) the world of `group_world.py` in `test_group_isolation.py`: a class of three children from two households and a guest and a second class, a group prompt for any invited child
    (built or taken from the room cache), a room-cache put and get, a class scope reading any class table, an operator scope reading one, a class or operator scope asking the child-record repository, the console's view, a caller
    that adds a roster child's records to a prompt, a migration proposing any class table, a restart); `PLT-P2/pt-trace` (a state machine of lessons, reports and portal views of both households, every
    child value a unique canary; no canary of one child appears in another child's prompts, utterances, records, cache reads or a
    foreign guardian's view). Negative controls build the counterexamples of this invariant and check that J fails in them
  - *Mutants*: `PLT-P2/mu-1` the RLS policy dropped from `progress.word_state`; `PLT-P2/mu-2` the interests cache keyed by
    device; `PLT-P2/mu-3` the report query filtered by household instead of child (siblings mixed); `PLT-P2/mu-4` the
    repository takes the child id from the command payload instead of the scope; `PLT-P2/mu-5` (PLT-2026-12-02) the check that a group prompt's inputs were read under the class's own scope removed, so that a roster
    child's records (interests among them), read under that child's scope, are accepted into a group prompt; `PLT-P2/mu-6` the room-level cache keyed by the class only; `PLT-P2/mu-7` a child-record repository that accepts a
    `ClassScope` (all three are patches, `tests/mutants/PLT-P2/mu-5.patch` to `mu-7.patch`, killed by `test_group_isolation.py`; `mu-2` and `mu-4` were re-made on the code the extension changed)
  - *Unit*: `LearnerContext.from_scope`'s check, `require_scope`, refuses a value read under another scope; a query without
    `app.child_id` returns no rows (`tests/unit/platform/test_scoped.py`, `test_rls_lint.py`, `test_scope_transactions.py`, and the integration test below with real policies)
  - *Integration*: `tests/integration/platform/test_learner_isolation.py` and `test_migrator_pg.py`, against PostgreSQL 16 with every
    context's real migrations, as a login that is a member of `arkacademy_app` (not a superuser, not `BYPASSRLS`, not an owner): two
    households and siblings; every child-data table of every schema shows a scope only its own child, and a statement with no scope
    none; a guardian's scope; writes for another child; the end of a scope with its transaction; the owner of a table under forced
    security; a canary sweep of every table of every schema, with a planted leak; the recorded prompts of the model gateway's test double
    and the telemetry of the lessons; the cross-child roles; and the real SQL applied without the migrator, so that isolation is checked
    on what the SQL does and not on what the lint saw. The migration lint fails a child-data table without a policy (`test_migrator_pg.py`)
  - *Cited, not owned* (`004-family`'s evidence of S5, added PLT-2026-11-30): `tests/unit/family/test_portal_isolation.py` takes every route of the
    parent portal from the application itself and fails on one it has not classified; every route that works on one child is called by a
    guardian of the other household and must answer as for an unknown child (404, never 403) and change nothing; every transaction the portal
    opens must be the application's role under the calling guardian's own scope, never a cross-child role; a Hypothesis search sends arbitrary
    bodies the same way; no canary of the other household is in a response. It fits the clause of P about a view served to a guardian who is
    not A's guardian, and S5. It runs on `004`'s in-memory reference, so enforcement by PostgreSQL stays the integration tests above; it carries
    no PLT-P2 marker, so it kills none of this invariant's mutants; the checks of log lines it makes are `004`'s and are not cited for PLT-P1
  - *Group extension, unit and integration* (PLT-2026-12-02, built: `tests/unit/platform/test_class_scope.py`, `test_class_rls.py`, `tests/integration/platform/test_class_isolation_pg.py`, `test_class_timers_pg.py`): `from_class_scope` has exactly the allow-listed fields and a child-record repository refuses a `ClassScope`; against PostgreSQL, a class scope
    reads class-level rows of its class and none of another, and a statement with neither scope shows none; the canary sweep covers the class store's tables; the recorded prompts of the model gateway's test double
    in a class of children with canary fields contain no canary but the invited child's nickname
  - *Golden*: GS-PRIV-01, GS-PRIV-02, GS-GRP-13
  - *Formal*: n/a
