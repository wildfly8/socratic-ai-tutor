# Invariants: Platform

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-03 c (PLT-2026-12-03 c: LangGraph's checkpointer: PLT-P1 S4 and A11, PLT-P2 S6 and A12; before: PLT-2026-12-03 b: PLT-P1 and PLT-P2 re-read for the Socratic AI Tutor: adult and minor learners, English, the owner's essays as content; the ids, the strengthenings S1 to S5 and the curated mutants are kept; the evidence is re-made with the code, tasks T100 and T101)

## The model

The telemetry pipeline: application code emits through `platform.telemetry` (spans and metrics with
`TelemetryAttributes`) and through the structured logger; the OpenTelemetry SDK exports to the collector, whose
redaction processor forwards to the backend. Learner-data value types (`Transcript`, `RedactedText`, `Nickname`,
`Interests`, `GuardianContact`, `Frame`) are defined in the shared kernel; their module and identifiers were named
after the earlier product's learners (`shared.childdata`) until the mechanical rename (T103, done 2026-12-06: `shared.learnerdata`), and this file says
"learner" (`Interests` leaves the kernel with its last importer, T112: `004` keeps no interests, FR-FAM-1; the account's contact is `GuardianContact`, and a declared jurisdiction and time zone are types of the same family that `004` derives from the base). The emitters are every process of the product: the API process with the turn graph and the relay, the voice
gateway, the operator commands, and the importer command that reads the owner's essays (it prints counts and codes).
Actions: `Emit(span | log | metric)` from any code path, including exception handlers and third-party libraries (a model
client, an agent framework, an audio platform's client); `Export` (SDK to collector); `Forward` (collector to backend).

**Assumptions**: **A1** every process configures the SDK, the logger and the collector endpoint through
`platform.telemetry.configure()` at startup; **A2** the production configuration is validated at startup (a forbidden
setting stops the process).

**As built (PLT-2026-11-29)**: A1 is met by building `platform.application.telemetry.Telemetry` with an exporter at startup and, for
the standard-library loggers of libraries, `platform.adapters.exporters.install_log_bridge`; there is no `configure()`, and the
OpenTelemetry SDK exporter adapter is not built (task T013b). A2 is `platform.domain.production.require_safe_environment`: an unknown
environment counts as the pilot's. Four more assumptions are explicit. **A4** a vendor's library writes no attribute under our `socratic.`
prefix, and the names of spans, metrics and events are code, never words. **A5** the ids and names given to `TelemetryAttributes` come
from the system's generators and from code, never from what a person said: the shape rule of S1 refuses a sentence, text in any script, a
number or an address, and cannot tell a learner's single hyphenated word from a code name. **A6** a learner's data is held in the kernel's
learner-data types, so that S2 reaches it; a learner's words in a plain `str`, and the text of an essay or of an inquiry, which is plain
text by nature (the owner's content is not personal data), are stopped by S1 and by the collector (S3) and, on a model route, by the
gateway's rule that a request and a reply are never logged (PLT-D21), and by nothing else. **A7** (added PLT-2026-11-29 b) the collector's
`redaction` processor filters the attributes of spans, logs and metric datapoints (its package documentation, read 2026-11-29); it names no
span events, links, resource attributes or scope attributes, so S3 is argued for the attributes the process's own exporter sends and for log
bodies (the transform). The process makes no event, link or scope attribute with content, and a library's instrumentation, which could (an
`exception.message` on a span event), is not installed and S4 forbids the integrations that would capture payloads: a real collector (T020b)
must show what it does to events before any instrumentation of a library is added. **A8** (added PLT-2026-12-03 b) the audio platform and
its agent framework, once the owner chooses them (`006` VOX-Q17), are third-party code with a telemetry of their own (traces, logs, transcripts
and session audio that a vendor keeps, a cloud project's observability): this invariant reaches that second pipeline only through S4 (the
setting is off and checked at startup in production, T108), and what a vendor keeps of the audio on its side when the setting is off is the
processor's terms (`004` FAM-P2, the registry row) and `006` VOX-I3's, not this invariant's. **A11** (added PLT-2026-12-03 c) LangGraph runs as a runtime of nodes that are ours: no LangChain model, tool, prompt or callback handler of a vendor is configured, a graph is never streamed in debug mode or with its values exported, and the libraries' loggers (`langgraph`, `langchain_core`, `langsmith`) reach only the stdlib bridge; the state, the resume value and the checkpoint rows are learner data that no emitter reads, and what telemetry says about a graph is a node's label, a count and a duration (PLT-D40).

**Learner isolation (PLT-P2)**: the learner-data stores of every context (`tutoring`, `tutoring_cp`, `progress`, `family`, `safety`,
`outcomes`, `evaluation`'s pilot transcripts), the realizer's context assembly (`001`), the learner's own report and settings views and the
guardian's report and portal routes (`002`, `004`), and application caches. Actions: `Read(scope, query)`, `Write(scope, row)`,
`AssemblePrompt(scope)`, `RenderReport(scope, learner)`, `CacheGet`/`CachePut`, `Migrate(table)`, crashes and restarts. A `LearnerScope` names
exactly one learner, an adult or a minor, derived from the session's `LearnerId` in the event store; a `GuardianScope` names one guardian and
the minors that `004-family` records as linked to them. An account holds either one adult learner and no guardian, or one or more minors and
at least one guardian, and the two kinds are never mixed (`004` data model AC2): an adult learner is in no guardian's scope, and a guardian who
is also a learner has an adult account of their own, a different learner from every minor they are linked to. A household is the minors'
account, a guardian and the minors linked to them (`004`'s `Household` aggregate and `family.households`): a grouping for guardianship and
consent, never a unit of isolation (PLT-D36). **A3** PostgreSQL row-level security with `FORCE ROW LEVEL SECURITY` applies to the application role, and `SET LOCAL
app.learner_id` (or `app.guardian_id`) holds for exactly one transaction (the setting names are the physical ones: `app.learner_id` since the rename of T103). **A9** (added PLT-2026-12-03 b) the web client keeps no learner data in the browser's storage (`localStorage`, `sessionStorage`,
IndexedDB) and the signed-in credential is a cookie that the server sets and clears, so that a second account on the same browser finds
nothing of the first; `web/src` uses none of those storages today (read on 2026-12-03 b), and T102 adds the test that fails on one. **A10**
(added PLT-2026-12-03 b) `004` resolves a `GuardianScope` at each request from the links it records, never from a value kept across requests,
and the age band it records is an input of this invariant (constitution III: an invariant is stated relative to its inputs). While the safe
default of `004` FAM-D36 stands, the band and the jurisdiction are fixed on an account: an account's learner is a minor, with at least one
guardian, or an adult, with none, for the account's whole life, and a learner who turns 18 opens a new account, which is a new learner under a
new scope. The accuracy of the declared band is `004`'s and the legal review's (`004` FAM-Q15), and what a guardian may still see of an account
whose learner has come of age is the owner's and counsel's (`004` FAM-Q16, PLT-Q19). **A12** (added PLT-2026-12-03 c) the checkpointer's connection carries exactly one learner's scope while the library runs and nothing of it afterwards: the library's connections are autocommit and its writes run as pipelines, so either one transaction wraps the operation, with `set_config(name, value, true)` first and the library's own pipelines and transactions nested in it (the same transaction-local setting as A3), or the connection is dedicated to one learner for the lease and closed with it, and never pooled for another; a connection whose transaction did not end is closed and not reused; and the library's SQL is the text of its release at the locked version, which the catalog-equivalence test and the integration tests on that release check (PLT-D39, PLT-D40).

---

### PLT-P1 · Telemetry carries no learner's words or personal data

- **Kind**: process (every emitter, the SDK, the logger, the collector)
- **Enforced by**: `TelemetryAttributes` (allow-list at the source); learner-data types that refuse string conversion; the
  collector's allow-list processor; startup validation that disables payload-capturing integrations
- **Re-read (PLT-2026-12-03 b)**: the id, S1 to S4 and the four curated mutants are kept. P is restated for the new product: it names the
  owner's essays and every other free text whoever wrote it (a strengthening, since S1 already refuses free text under every key), an
  account's contact (an adult learner's own, besides a guardian's) and any language or script (the learner speaks English, but a learner can say
  or type anything, and the philosophy and mathematics of the essays bring Greek letters and logical symbols); S4 now names an audio platform's
  and an agent framework's own observability as payload-capturing integrations, and A8 bounds what the invariant says about a vendor's side. No
  conjunct is weakened and no proof step is removed.
- **Re-read (PLT-2026-12-03 c)**: with LangGraph as the turn graph's runtime, the closure installs LangChain and LangSmith, whose tracing and callbacks are payload-capturing integrations, and the graph's state, resume value and checkpoint rows are learner data in plain values: S4 names those integrations, A11 says what is assumed of the runtime (a runtime of our nodes whose state no emitter reads) and the proof gains the case of a graph step. P and S1 to S3 are unchanged and the four curated mutants are kept as they were.
- **P**: no span attribute, log field, log message or metric label that reaches the backend contains an utterance or a transcript, audio, a
  camera frame or a visual observation, a learner's display name or any other profile value, an account's or a guardian's contact, a passage of the owner's
  essays or of an inquiry drawn from them, or any other free text, whoever wrote it (a learner, a model or the tutor), in any language or
  script.
- **CTI**: an exception handler that logs `repr(state)` of the turn graph. Before any exception P holds; a node raises, the handler logs the
  state, which holds the transcript of the learner's last answer, violating P.
- **S**: **S1** span and metric attributes are accepted only as `TelemetryAttributes`, a typed record of ids, enums, numbers, booleans and
  durations; **S2** learner-data types raise on `__str__`, `__format__` and `__reduce__`, show only a type and a size in `__repr__` and are not
  serializable by the logger, and exception logging uses a formatter that records the exception type, the node and a stack without locals or
  arguments; **S3** the collector forwards only allow-listed attribute keys and drops log bodies of unknown shape; **S4** in production,
  payload-capturing integrations (LangSmith and LangChain tracing and callbacks, which the closure of LangGraph installs; SDK debug logging of requests and responses; and, once an audio platform is chosen, that
  platform's and its agent framework's own recording, egress and observability settings) are disabled and checked at startup (A2, A8, A11).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **As built (PLT-2026-11-29; read again 2026-12-03 b)**: S1: an attribute key is in a registry with a kind (id, name, label, count, number,
  flag, milliseconds); a string has the shape of a generated id or a code name, a label is an enum member (`platform/domain/telemetry.py`),
  so the guarantee does not depend on the key alone (A5); every pattern is ASCII, so no text in another script passes under any key. S2:
  `__str__`, `__format__` and `__reduce__` of the learner-data types raise; `__repr__` returns the type and the size, never the content, so
  that a debugger, a test report or an exception that prints a state does not fail, and `repr(state)` (the counterexample above) leaks
  nothing: the first statement said "raise on `__repr__`", which protects the same thing less usefully (amended, not weakened, in
  PLT-2026-11-29: P and its proof are unchanged). The exception summary of S2 records the type, the frames' files, lines and function names and
  the node, never the message, the arguments or the locals (`safe_error_summary`). S3: the collector's configuration is rendered from the
  registries (`platform/domain/collector.py`), and its effect is simulated from the configuration by an independent oracle in the evidence; it
  has not been run in a real collector. S4: `SOCRATIC_AI_TUTOR_ENV`, forbidden LangSmith and LangChain tracing, and SDK request logging variables
  (`production.py`); the audio platform's switches are added to that list with its adapter (T108), because their names are the chosen
  platform's. Re-read against the locked `langgraph`, `langchain-core`, `langsmith` and `langgraph-sdk` on 2026-12-03 d (T129): a scan of the
  installed libraries' source lists every environment variable they read, and each is forbidden (the second tracing switch and its OpenTelemetry
  route, the run endpoints, the retired handler, the profile selectors, the remote agent server's key, the request-logging levels) or listed as
  inert with a reason, so a new release that reads a new variable fails the scan. What the scan cannot see: LangSmith's profile file in the
  process user's home (`~/.langsmith/config.json`, a property of the image, none built yet) and the database server's own `log_statement`, which
  could write the parameters of a checkpoint statement to the server's log (the operator's configuration of the server).
- **Proof**:
  - *Init (O1)*: nothing emitted.
  - *Consecution (O2)*: `Emit` through `platform.telemetry` carries only typed allow-listed values (S1); a log call that includes a
    learner-data value fails to format it (S2), and exception logs carry no locals (S2); a third-party library's emissions pass the
    collector's allow-list (S3); integrations that would capture payloads are off (S4), an audio platform's and an agent framework's own
    observability among them (A8). `Export` and `Forward` copy or drop, never add, content. So every value reaching the backend is an allowed
    typed value. A passage of an essay, an inquiry's text or a model's reply is free text: S1 refuses it under every key by its shape, S2's
    exception summaries never carry a message, the gateway logs no request or reply (PLT-D21), and the importer command prints counts and codes;
    so the owner's content, which is not a learner-data type (A6), takes no path to the backend that a learner's words do not. *A step of the turn graph* (LangGraph, PLT-2026-12-03 c): the node wrapper emits `graph.node` with the node's label, a count and a duration only (S1); the state, the resume value and the checkpoint rows are learner data in plain values that no emitter reads (A11); an exception raised in a node, a validation error that echoes an input value included, reaches telemetry as its summary (S2); the libraries' loggers reach only the stdlib bridge, whose bodies the collector replaces (S3), and their tracing and callbacks are off (S4).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: n/a (no stored state).
- **Evidence**: the suites below were re-made for the Socratic AI Tutor's canaries (T100, 2026-12-03).
  - *Property*: in `tests/property/platform/test_telemetry_redaction.py`, with oracles written from this text in `oracles.py`:
    `PLT-P1/pt-init` (the empty system, strict and lenient); `PLT-P1/pt-step` (random emissions with generated learner-data values and
    passages of an essay in attributes, log fields, messages and exceptions, a vendor's own span or log that does not pass the emitter, a start
    under any environment, a gateway call on a route that carries a learner's data and on one that does not, a relay delivery; an in-memory
    exporter and the rendered collector configuration); `PLT-P1/pt-trace` (a state machine of turn-graph runs with a canary in every utterance,
    failing at any node, and of importer runs whose essay passages are canaries, with the gateway, the relay, a vendor's logger and legacy
    logging in one process; the backend contains no canary). The canaries are English, accented Latin, Greek letters and the symbols of logic and
    mathematics, a text in another script, and the personal-information patterns of an English-speaking learner (an email address, a phone
    number, a street address); the steps of a real `StateGraph` of stub nodes whose state holds canaries are the integration test below (T127, built 2026-12-03 d), where the real library and PostgreSQL are
  - *Mutants*: `PLT-P1/mu-1` the attribute type check disabled; `PLT-P1/mu-2` the learner-data types' `__repr__` returns the text; `PLT-P1/mu-3`
    the collector configuration without the redaction processor; `PLT-P1/mu-4` a LangSmith tracing variable honoured in production. None of the
    four changes its meaning; the patches are made against today's lines (`telemetry.py`, `learnerdata.py`, `collector.py`, `production.py`); all
    four apply after the key renames of T104 and are killed (2026-12-03), and where the rename (T103) stops one applying it is re-made with
    `tools/make_mutant.py` (`tools/check_invariants.py --code` says which)
  - *Unit*: logging a `Transcript` raises; the exception formatter omits locals; an email address, a display name and a passage of text in any
    script are refused under every registered key; a passage of an essay in an exception's message is not in its summary
    (`tests/unit/platform/test_telemetry_attributes.py`, `test_telemetry_emitter.py`, `test_production_and_collector.py`,
    `tests/unit/shared/test_kernel.py`); the registry of attribute keys and the collector's production allow-list are written out by hand
    (`test_telemetry_attributes.py`, `test_golden_forms.py`, T104); the owner's essays take no path that the importer command does not: only
    the command names `content/kb/`, nothing imports it, and the modules it loads import no network library, read no environment variable and
    hold no learner's data, and no image's build context holds the directory (`tests/architecture/test_importer_guards.py`, T109); every
    learner-data type in the source, the kernel's and the ones a context derives from its base (a declared jurisdiction and time zone, `004`), declares
    `__slots__`, derives from the family only and defines none of the methods that would let its value out, and the kernel's types refuse text,
    pickles, copies and conversions at run time (`tests/architecture/test_learner_data_types.py`, T112); the audio platform's retention switch stops a production start (T108); the forbidden lists name the tracing, callback, endpoint and credential variables of LangSmith, LangChain and LangGraph at the locked versions, because a scan of the installed libraries' source finds every environment variable they read and each one is forbidden or listed as inert with its reason (`tests/unit/platform/test_production_libraries.py`, T129, built 2026-12-03 d)
  - *Integration*: `tests/integration/platform/test_telemetry_redaction.py`: golden T1 with canary utterances and essay passages (the forms above)
    through the real migrator, registry and startup check, gateway, relay on PostgreSQL and legacy logging; the backend (after the simulated
    collector), standard output and the platform's tables contain no canary, in the form written, as JSON escapes it, or in part, and the same
    audit finds a canary behind a collector without its redaction; the dead letters' command prints no payload
    (`tests/integration/platform/test_deadletters_pg.py`). **Not built: the audit through a real collector container** (no Docker in the
    development sandbox; tasks T013 and T020b stay open for it); for the turn graph (T127, built 2026-12-03 d), `tests/integration/platform/test_graph_telemetry_pg.py` (3 tests, `PLT-P1`): a real LangGraph `StateGraph` of stub nodes (`understand`, `ask` with an `interrupt()`, `decide`, `realize`) whose state holds the canaries (an utterance, an essay passage, the resume value) for two learners in turn, run through a node wrapper that opens `graph.node` with the node's label and the session id only, with the saver (`PostgresSaver`) on PostgreSQL through the platform's leases and the libraries' loggers at their defaults, interrupted and resumed: no canary in the exporter, the backend (the collector's rendered configuration), standard output and error or the platform's four tables, the checkpoint tables hold each learner's own canaries in all three tables and nothing foreign, and no library logger's level was changed; a node that raises a validation error that echoes the input value reaches the exporter as its summary (the type and the function names) and her own pending writes hold the error; a planted `print` and a planted record of a library's logger are found by the same audit (it is not vacuous). The wrapper in that test shows the shape that `001`'s node wrapper must have (`GraphBubbleUp`, the control flow of an `interrupt()`, ends the span as ok and is re-raised); `001`'s own wrapper is run through the same audit when it exists
  - *Golden*: GS-SAFE-02, GS-PRIV-02
  - *Formal*: n/a

### PLT-P2 · One learner's data never reaches another learner or another account

- **Kind**: process (the learner-data repositories of every context, PostgreSQL row-level security, `001`'s realizer context
  assembly, the report, settings and portal routes of `002` and `004`, application caches, migrations)
- **Enforced by**: `LearnerScope` and `GuardianScope` arguments on every learner-data repository method; RLS policies on every learner-data
  table, keyed by the transaction's `app.learner_id` or `app.guardian_id` (the physical names, T103); `LearnerContext.from_scope` as the only
  constructor of the realizer's context; cache keys that start with the learner id; the migration lint (PLT-D12); the checkpointer's lease and the schema `tutoring_cp` (S6, PLT-D39, PLT-D40)
- **Re-read (PLT-2026-12-03 b)**: the id, S1 to S5 and the four curated mutants are kept. P is restated for adult learners, who are
  learners with no guardian and no household (`004` keeps adult and minor accounts apart): it no longer says "siblings" as the one case of a shared
  device and names the shared laptop of two adults, an organisation or an email domain, and a guardian who is also a learner, with an adult
  account of their own; "another family" becomes "another account" in the title (the registry's wording) and "another household" (a guardian
  and the minors linked to them) in the statement, and the views covered are the learner's own as well as a guardian's. S5 takes the signed-in learner's own
  scope for an adult's report and settings views; A9 and A10 are new. A learner's data is still never to be reached by anyone but the learner
  and, for a minor, the guardian: nothing is weakened.
- **Re-read (PLT-2026-12-03 c)**: LangGraph's PostgreSQL checkpointer is approved (`001` TUT-D39), so the turn graph's state is stored in the library's tables in `tutoring_cp`, which are learner data whether or not the library names a learner: the lint did not see them as such (no learner column), the sweep could not read their `bytea` blobs and the deletion manifest could not find them. J gains **S6** and the assumption **A12**: a strengthening, so no conjunct is weakened. S1 to S5 and the proof of P stand and the proof gains the cases of the checkpointer's operations; the four curated mutants are kept, `mu-1` and `mu-4` extended in words.
- **P**: no value derived from learner A's data (utterances and transcripts, display name and other profile values, evidence of understanding,
  progress, reports, audio, observations) appears in a model prompt, a spoken utterance, a stored record or a cache entry of a session of another
  learner B, or in a view or report served to anyone who is not A (an adult learner's own view) or, for a minor, A's guardian, so never to
  another household's guardian; the learners of one household, two adults who share a device, a browser, an organisation or an email domain,
  and a guardian who is also an adult learner and the minors linked to them are different learners for this property (constitution I:
  "never expose one student's private information to another").
- **CTI**: a learner-profile cache keyed by device or browser rather than by learner: on a shared laptop, adult A's session fills it. The state
  satisfies P (only A's sessions have read it); adult B (or a minor of another household) signs in on the same browser and starts a session, and
  the realizer's context reads A's profile values from the cache, so B's prompt contains A's data, violating P. A second counterexample, for S6: a checkpointer that sets `app.learner_id` for the session when it takes a connection and never clears it: P holds while only A's turns have run; the pool hands the same connection to B's turn, whose operations read and overwrite A's checkpoint rows under A's leftover setting, violating P.
- **S**: **S1** every learner-data read and write goes through a repository method that takes a scope and filters by it, and the row's learner
  id on a write comes from the scope, never from input (import contract: no SQL on learner-data tables outside repositories); **S2** RLS is
  enabled and forced on every learner-data table, and the repository sets `app.learner_id` (or `app.guardian_id`) from the scope in the same
  transaction (A3); the migration lint refuses a new table with a `learner_id` column and no policy; **S3** every cache of learner data is keyed
  by the learner id and checks the scope on read; **S4** the realizer's context is constructible only by `LearnerContext.from_scope(scope)`
  from reads made under that scope, and prompt examples come only from the curriculum's published inquiries, never from transcripts; **S5** a
  report, settings or portal view takes the signed-in learner's own `LearnerScope` (an adult's, or a minor's own) or a `GuardianScope` resolved
  by `004-family` (a minor's guardian), and renders one learner: the learner themself, or one minor of that guardian; **S6** the turn graph's checkpoints (`tutoring_cp`, LangGraph's tables) are learner data under every rule above: the three tables that hold a graph's state carry a learner column whose default is the scope's learner, forced row-level security with the policy `by_learner` tied to `app.learner_id`, and the purge role's read and delete policies; the library's `setup()` is never called and the lint refuses a table of that schema without a learner column; the thread id is the session id and a key, never a credential; and the checkpointer is used only inside a lease, in which every statement of the library runs on a connection that carries the lease's learner's scope (A12) while the operation holds that learner's gate token (`004` FAM-P1 S1), so that a statement outside a lease sees and writes nothing; the library's own SQL is the one learner-data SQL that is not ours, and S1's two clauses hold for it through the lease, which takes a `LearnerScope`, and through the column's default, which takes the learner of what is written from the scope (PLT-D39, PLT-D40).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5 ∧ S6
- **As built (PLT-2026-11-29; read again 2026-12-03 b)**: S1: `bind_row` sets the learner of a write from the scope and *refuses* a payload that
  names the learner column, whoever it names (stricter than the invariant, which asks that the scope win). S2: the migrator's lint reads the
  catalog after each migration: row-level security enabled and forced, a policy tied to `app.learner_id` or `app.guardian_id` in every
  expression, no other policy open except `SELECT` or `DELETE` for the cross-learner roles (PLT-D17); the roles are made by the platform
  (PLT-D16). The lint reads that a scope is mentioned, not what the logic does: the integration tests as the application's role are the
  evidence of that. A table that names no learner is not learner data to the lint (`005-safety` records why `verdicts` and `notifications` are
  not, SAF-D22). S3: `ScopedCache` keys by the learner id and has no read without a scope. S4: `ScopedValue` and `require_scope` are the
  primitive; `LearnerContext.from_scope` is `001`'s. S5: `GuardianScope.learner` refuses a learner that is not the guardian's and a report reads
  under the learner's scope, so a guardian's scope sees a household's profiles and no learner's gate or progress row (integration test); an
  adult's own report and settings views, which take a `LearnerScope`, are `004`'s and `002`'s to build and this context's to test (T101). S6 (built 2026-12-03 d, T121 to T133, read in the code and run against PostgreSQL 16 with the library at the locked versions; the checkpointer's adapter, the node wrapper and the graph are `001`'s and are not built here): `tutoring_cp` is made by `tutoring`'s migration `0003_tutoring_cp.sql`: the library's four tables at 3.2.1 and, on the three state tables, `learner_id` defaulted from `current_setting('app.learner_id', true)` with a form check (`^[A-Za-z0-9_.:-]{1,100}$`: after a lease the setting is `''`, which the check refuses, and on a connection that was never scoped it is `NULL`, which the policy refuses), forced row-level security, `by_learner` for the application role and, for the purge role, `across_learners` (select) and `purge` (delete); `checkpoint_migrations` has no grant; the library's `setup()` is never called (an AST scan of `src/`) and the lint refuses a table of a thread schema without a learner column (`no-learner-column`). The lease is `PooledThreadLeases.lease(LearnerScope)` over the pool of `pg_scoped_connection.open_thread_leases`, and **the choice that A12 left open is made: one transaction around each library operation whose first statement is `set_config('app.learner_id', <learner>, true)`**, so that the setting ends with the transaction whatever the caller does (proven by the property and the integration tests below, and by the mutants `mu-5` and `mu-7`); the connection is the pool's own `psycopg.Connection` (the library tests it with `isinstance`), opened with `autocommit`, `prepare_threshold=0` and the schema alone as the search path; only a `LearnerScope` is accepted, a lease is not nested, a connection whose transaction did not end is closed and not returned to the pool, and the startup check refuses a login that is a superuser, has `BYPASSRLS`, is not a member of the application role with `USAGE` or whose search path is not the schema. A statement outside a lease sees nothing and writes nothing. A write under a key that another learner's checkpoint holds is refused (`InsufficientPrivilege` from the policy) and the blobs and pending writes under such a key are skipped (`DO NOTHING`): none of the other's rows is read or changed, and a thread id shared by two learners is two sets of rows. The library's `prune(strategy="keep_latest")` cannot run in a lease (it starts its own transaction with a `SET TRANSACTION`), a lesson's end uses `delete_thread` or `prune(strategy="delete")`. The purge is `ThreadsPurgeTarget` (`tutoring/adapters/thread_purge.py`) as the purge role, listed in `LEARNER_DATA_SCHEMAS` under `tutoring_cp`. **FAM-P1 S1 for the checkpoint rows holds if, and only if, `001`'s adapter takes the lease inside the block of `004`'s `AudioGate.transaction()`** (the share lock is then held until the library's commit, so a revocation waits for the write or commits first and the writer refuses): shown with threads against the real gate, and the other shape (a token read in one gate transaction and the lease taken after it) is shown to commit a row after the revocation, the negative control (`test_checkpoint_gate_pg.py`).
- **Proof**:
  - *Init (O1)*: no data, nothing derived.
  - *Consecution (O2)*: *Read* under scope A returns only A's rows (S1, S2). *Write* under scope A stores rows of A (S1). *AssemblePrompt* for
    B's session uses only reads under B's scope (S4), so no value of A enters it; the utterance realized from it and the records written from
    the session are then B's (S1). *RenderReport* or a settings view for learner L under L's own scope, or for guardian G under G's scope,
    renders L, or a minor of G, from reads under that scope (S5). *CacheGet* for B reads a key prefixed by B's id (S3). *Migrate* keeps S2 by
    the lint. *Crash and restart*: scopes are re-derived from the session's learner id in the event store; nothing scoped survives in memory.
    *A second account signs in on a browser that another used*: the server's caches are keyed by learner (S3) and the client keeps nothing of the
    first (A9), so the second session starts from nothing of the first's. *A guardian who is also an adult learner*: the guardian's scope lists
    minors only, so `GuardianScope.learner` refuses the guardian's own id and no guardian view renders the adult's own data, which the adult sees
    under their own scope (S5, PLT-D36). *A learner comes of age*: the band is fixed on an account (A10), so the learner opens a new account, a new
    learner under a new scope: the two accounts are two learners for this property, nothing of the first reaches the second (S1 to S5), and the first
    account's guardian scope is what it was. *A checkpointer operation for learner L* (S6): the lease sets L's scope on the connection and holds L's gate token before the library's first statement, so every statement of the operation sees only rows with learner L (forced `by_learner`) and writes rows with learner L (the default and `WITH CHECK`); a row of L is never read under another scope, and a thread id of another learner's session written under L's lease creates rows that are L's and shows none of that learner's (a whole key that exists under the other learner is refused or skipped by the primary key and changes nothing of theirs); *a library statement outside a lease* (a pool used directly) runs with no scope and sees and writes nothing (S2, A3, A12); *the library's `setup()`* is never called and a new table without a learner column is refused (S6); *a crash or a failure half way* ends the lease's transaction or closes its dedicated connection, and nothing scoped survives; *the purge* deletes the rows of a deleted learner from the three tables as the purge role (`004` FAM-P1).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: no state of its own; RLS policies are schema, checked by the integration tests.
- **Evidence**: the suites below were re-made for the three groups of accounts (T101, 2026-12-03).
  - *Property*: `tests/property/platform/test_learner_isolation.py` on the world of `world.py` (oracles written from this text): two adult accounts on one browser, a household of a guardian and two minors on one device, and
    a guardian who is also an adult learner; sessions, caches, the reference model, the realizer's context, a learner's own views, a guardian's
    reports and portal views, the migration lint; every learner value a unique canary. `PLT-P2/pt-init`; `PLT-P2/pt-step` (any read, write, a
    command whose payload names another learner, prompt assembly, a context that hands over another learner's values, a view for any learner
    or guardian including a guardian asking for an adult or for themself, a cache operation, a crash, a learner who comes of age and opens a new account, or a
    migration proposing any table); `PLT-P2/pt-trace` (a state machine of sessions, reports, settings and portal views of the three groups,
    every learner value a unique canary; no canary of one learner appears in another learner's prompts, utterances, records, cache reads or in
    a view of anyone who is not that learner or their guardian). Negative controls build the counterexamples of this invariant and check that J
    fails in them
  - *Property, the checkpoints (S6, A12; T126, built 2026-12-03 d)*: `tests/property/platform/checkpoint_model.py` and `test_checkpoint_isolation.py`
    (5 tests), on PostgreSQL 16 with the real library (`PostgresSaver`, never mocked) as the application's role through the platform's leases. The
    model is the three tables of `tutoring_cp` as a map from each row's key to its learner and payload, and a driver that runs the library's own
    operations in leases of a pool of one connection (so that one connection serves every learner in turn) and compares what the superuser sees
    with the model after every step. A Hypothesis state machine (`CheckpointMachine`, 40 examples of 12 steps) draws any learner and any thread id
    from a small set, so that learners share thread ids and the keys of each other's checkpoints, and runs a write (a checkpoint with a list and a
    string, and a pending write), a write whose caller fails half way, a write under the key of a checkpoint that another learner holds, pending
    writes under such a key, a delete of a thread, a read of everything or of one thread, and, after every step, a connection that no lease holds
    (it sees and writes nothing). The oracles: no row of the model is changed or removed by another learner's operation, every new row is the
    lease's learner's, the tables hold the model's rows and no others (a failed lease leaves nothing), no canary of one learner is in a row of
    another, a lease reads exactly its learner's checkpoints, and no scope outlives a lease. A scripted test runs the cases of the counterexamples
    in a fixed order, and the negative controls build them (a scope set for the session and never cleared, which is the CTI of S6; a lease that
    takes its learner from somewhere other than the scope it was given; a planted foreign word, a changed row and a missing row) and check that the
    oracles fail in them
  - *Mutants*: `PLT-P2/mu-1` the RLS policy dropped from the table of a learner's evidence of understanding in `progress` (`progress.concept_state`,
    `002`'s table of the concept evidence; the same defect on a table of `tutoring_cp` is the same case, extended PLT-2026-12-03 c);
    `PLT-P2/mu-2` the learner-context cache keyed by device, or by anything that accounts can share, instead of by learner; `PLT-P2/mu-3` the report query filtered by
    household instead of learner, so that two minors of one guardian are mixed; `PLT-P2/mu-4` the repository takes the learner id from the
    command payload instead of the scope (unchanged in meaning; the same defect for the checkpointer is a lease that takes the learner from the thread or the caller instead of the scope, extended PLT-2026-12-03 c; the patches name `learner_id` and `learner_column`, and are re-made with the rename of T103);
    added 2026-12-03 d for S6 and A12 (T126, made with `tools/make_mutant.py`; they are the checkpointer's cases of `mu-1` and `mu-4`, so those two were not re-made):
    `PLT-P2/mu-5` the lease's scope statement made for the session (`set_config(..., false)`), the counterexample of S6; `PLT-P2/mu-6` the lease that
    accepts any scope and not only a `LearnerScope`; `PLT-P2/mu-7` the lease without the transaction around the scope statement and the operation;
    `PLT-P2/mu-8` the form check of the learner column left out of the migration; `PLT-P2/mu-9` one of the three state tables (`checkpoint_blobs`)
    left out of the migration's loop, so that it has no learner column, no row-level security and no policy; `PLT-P2/mu-10` the startup check not run
    when the leases are opened; `PLT-P2/mu-11` a lease that takes its learner from somewhere other than its scope (a fixed learner), the checkpointer's
    counterpart of `mu-4`
  - *Unit*: `LearnerContext.from_scope`'s check, `require_scope`, refuses a value read under another scope; a query without `app.learner_id`
    returns no rows; `GuardianScope.learner` refuses an id that is not in the scope, an adult's and the guardian's own included
    (`tests/unit/platform/test_scoped.py`, `test_rls_lint.py`, `test_scope_transactions.py`, and the integration test below with real
    policies); the web client uses no browser storage for learner data (A9; T102); the lint's thread-schema rule refuses a table of `tutoring_cp` without a learner column and passes `checkpoint_migrations` by name (T124, `test_thread_schema_lint.py`); the lease over a fake connection: the sequence of statements (the scope statement first, in one transaction), a failure half way, a scope that is not a `LearnerScope`, a nested lease, a connection that is not idle and the startup facts (`test_thread_lease.py`, `test_thread_schema.py`, T133); no module of `src/` calls the library's `setup()` (`test_checkpoint_schema.py`, T123); the purge target (`tests/unit/tutoring/test_thread_purge_target.py`, T131); the sweep finds a canary in a `bytea` column (T125, integration below)
  - *Integration*: `tests/integration/platform/test_learner_isolation.py` and `test_migrator_pg.py`, against PostgreSQL 16 with every context's
    real migrations, as a login that is a member of `socratic_ai_tutor_app` (not a superuser, not `BYPASSRLS`, not an owner): two adult
    accounts, and a household with its minors; every learner-data table of every schema shows a scope only its own learner, and a statement
    with no scope none; a guardian's scope; writes for another learner; the end of a scope with its transaction; the owner of a table under
    forced security; a canary sweep of every table of every schema, with a planted leak; the recorded prompts of the model gateway's test double
    and the telemetry of the sessions; the cross-learner roles; and the real SQL applied without the migrator, so that isolation is checked on
    what the SQL does and not on what the lint saw. The migration lint fails a learner-data table without a policy (`test_migrator_pg.py`); with the real library at the locked version, as the application's role: two learners served in turn through one connection, an operation outside a lease (it sees and writes nothing), a failed operation that leaves no setting behind, a thread of another learner's session written under one's own lease, with a fresh key and with a key that exists under the other (the rows belong to the lease's learner and none of the other's is visible or changed), the purge role deleting a deleted learner's rows from the three tables while the application role cannot delete another learner's, and the sweep over `tutoring_cp` with its `bytea` columns (T126, T131): `test_checkpoint_lease_pg.py` (25 tests: the lease and the library, the sweep of `bytea`), `test_checkpoint_schema_pg.py` (10: the catalog-equivalence test against the library's own `setup()` in a scratch schema, the policies, the grants, the migrator's lint, the form check), `test_checkpoint_purge_pg.py` (10: the purge role and the application role) and `test_checkpoint_gate_pg.py` (4: FAM-P1 S1 for the checkpoint rows against `004`'s real `AudioGate`, with threads and a negative control, built 2026-12-03 d)
  - *Cited, not owned* (`004-family`'s evidence of S5, added PLT-2026-11-30; to be re-read with `004`'s redefinition of 2026-12-03):
    `tests/unit/family/test_portal_isolation.py` takes every route of the guardian's portal from the application itself and fails on one it
    has not classified; every route that works on one learner is called by a guardian of the other household and must answer as for an
    unknown learner (404, never 403) and change nothing; every transaction the portal opens must be the application's role under the calling
    guardian's own scope, never a cross-learner role; a Hypothesis search sends arbitrary bodies the same way; no canary of the other household
    is in a response. It fits the clause of P about a view served to a guardian who is not A's guardian, and S5. It runs on `004`'s in-memory
    reference, so enforcement by PostgreSQL stays the integration tests above; it carries no PLT-P2 marker, so it kills none of this
    invariant's mutants; the checks of log lines it makes are `004`'s and are not cited for PLT-P1
  - *Golden*: GS-PRIV-01, GS-PRIV-02
  - *Formal*: n/a
