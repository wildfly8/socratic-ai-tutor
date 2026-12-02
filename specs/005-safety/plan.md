# Plan: Safety and guardrails

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-29 (SAF-2026-11-29)

## Decisions in force

Domain decisions SAF-D1 to SAF-D8, SAF-D11 to SAF-D13 and SAF-D14 to SAF-D18 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| SAF-D9 | Rule sets (lexicons, patterns, persona rules, readability limits) are data reviewed by the owner and a child-safety adviser, and compiled into a policy version; classifier prompts are versioned texts whose hash is part of the policy version (amended SAF-2026-11-28: the data are Python modules, SAF-D19) | Every verdict names a reproducible policy; rule changes are reviewable diffs |
| SAF-D10 | Guardian notices go through a notification provider behind an anti-corruption layer (a Korean business messaging or SMS provider for the pilot, email in the US), with retries (5 attempts over 15 minutes) and a dead-letter to the reviewer; the provider is a processor of the registry (FAM-P2) | SAF-P1 (c), SC-SAF-3 |
| SAF-D19 | The rule sets are Python data modules in `safety/domain/rules_*.py` (English and Korean escalation and redirect rules, personal-information patterns, the output guard's twelve rule groups, the safe-response scripts), compiled into a `GuardPolicy` whose version is a hash of everything that decides; `content/safety/*.yaml` is not created (SAF-2026-11-28) | The project has no YAML library and `content/` is outside this context's code; module-level data are checked by example tests (every rule has an example and the ordinary talk of a lesson matches none) and mutation testing does not touch them. Moving them to YAML is mechanical once a loader exists (PyYAML has since become a dependency of the project, SAF-2026-11-28 b: the move now needs the owner's word and the directory `content/safety/`, which is outside this context's paths) |
| SAF-D20 | A notice is one channel per incident (Korea: a business message, else SMS; the US: email), five attempts at 0, 1, 3, 7 and 15 minutes counted from the first attempt, claimed for a 30-second lease before it is sent, asked of the provider with the key `<incident>:<channel>`; a permanent refusal, no guardian on record and no usable channel fail it at once; a failed notice marks the incident `NotifyFailed` and puts it first in the reviewer's queue. Falling back to a second channel is not built (SAF-2026-11-28) | SAF-P1 (b), (c) and SC-SAF-3 need retries that neither skip nor repeat a delivered notice after a crash; the lease and the key give that when the provider honours the key (A4); the fallback needs the provider chosen (SAF-Q4) |
| SAF-D22 | The incident log is the child-data table of the schema and has forced row-level security (PLT-P2 S2, PLT-D12): every row names its child, and a transaction sees and writes only the child it names (`set_config('app.child_id', $1, true)`, as in `progress`). The roles that act on incidents of every child (the notifier, the reviewer) and the purge have a `FOR SELECT` policy that spans children, their writes stay in one child's scope, and only the purge deletes. `verdicts` and `notifications` name no child (a hash, an opaque incident id) and carry no child policy; the four roles were created by the migration (SAF-2026-11-28 b) and are created, since SAF-2026-11-29, by the platform's migrator before any migration (the migration keeps every `GRANT` and `CREATE POLICY` and creates no role: `009` PLT-D16) | PLT-D12 says every child-data table, and the log holds a child's disclosure. The first migration deferred it for want of a mechanism for the roles that read across children; a policy per role is the least PostgreSQL offers and is tested against the real server. `009` may replace the role names when its mechanism exists; the policies' shape (scope for writes, a sweep for reads) stays |
| SAF-D21 | The classifier ports return the model's answer untouched (`RawReply`) or a typed failure; the domain parses it (`parse_*_reply`, total and strict) and decides; a missing field is never a default; an adapter is an anti-corruption layer that builds one structured-output request, checks the permit and maps failures (SAF-2026-11-28) | A model's output is untrusted input to `decide` (constitution IV); SAF-I2's mutant `mu-1` is the parser defaulting a missing field to safe |

## How the code realises the spec

```text
src/arkacademy/safety/
├── domain/        # built: text, categories, numbers, rule; rules_en, rules_ko, rules_pii, rules_output, scripts (the data, SAF-D19);
│                  #   policy (GuardPolicy, its version), redaction, floor, check, output_checks, classifiers (answers and parsers),
│                  #   verdict (decide_input, decide_output, VerdictStore, pre-approval), incident, incident_log, notice, review_queue;
│                  #   (SAF-2026-12-02) room, group_scripts; check and output_checks gain the room-addressing check
├── application/   # built: ports, guards (SafetyGuard, OutputEvaluator), preapproval (PreapprovalService, SafeResponseCatalogue,
│                  #   VerdictPurger), incidents (IncidentService, IncidentConsumer, ReviewService, AcknowledgementConsumer),
│                  #   notifier (EscalationCommit, Notifier); (SAF-2026-12-02) room_guard (RoomSafetyGuard), teacher_alerts
│                  #   (ClassEscalationCommit, ClassEscalationConsumer, TeacherAlertNotifier)
├── adapters/      # built: memory (the repositories, in memory), claude and prompts (the three classifiers over a ModelGateway port),
│                  #   FakeTeacherConsole, StaticRoster; migrations/0001_safety.sql (run against PostgreSQL 16 by the suite; it creates no role, the platform's
│                  #   migrator does: SAF-2026-11-29); not built: pg_safety.py, notify_kr.py, email.py
└── contracts/     # built: guard, preapproval, redaction, escalation, permit (contracts/guard-port.md); (SAF-2026-12-02) room, room_guard,
                   #   class_escalation, teacher_alert, template (contracts/group-scripts.md)
content/safety/    # not created (SAF-D19); the red-team corpus index waits for the corpus
```

Latency: the input guard runs in parallel with `001`'s understanding (TUT-D16); the output guard's deterministic checks take
milliseconds and its classifier is the 200 ms stage of `001`'s latency budget.

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: PostgreSQL 16, schema `safety` · **Models**: `claude-haiku-5-5` through
the model gateway, thinking off, structured output, no sampling parameters · **Testing**: pytest, Hypothesis (result-type
grids, parser fuzzing, protocol model of escalation), mutmut (≥ 90 % on `safety/domain`), red-team golden scenarios in
`007` · **Constraints**: no transcript in emails or telemetry

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| SAF-I1 | `verdict.py`, `preapproval.py` | stores with random verdicts and approvals | `mu-1`…`mu-3` | threads; PostgreSQL: grants and trigger refuse updates, the shape of every row | — |
| SAF-I2 | `decide_output` | grids of check results, safety and grounding classifier results and errors | `mu-1`…`mu-4` | scripted gateway with faults | — |
| SAF-I3 | `incident.py` | incidents in every status | `mu-1`…`mu-3` | change-log round trip; PostgreSQL: through `jsonb`, two connections racing on one version | — |
| SAF-P1 (and, proposed, SAF-2026-12-02: the class extension, `mu-5`…`mu-7`; SAF-I3 `mu-4`, `mu-5`) | co-transaction, consumers | unsafe events, blocks, outbox, incidents, notices | `mu-1`…`mu-4` | start racing an escalation; flaky provider; PostgreSQL: the co-transaction against `004`'s real gate (SAF-2026-11-29; a stand-in before), many consumers, a compare-and-set | — |

## Work of SAF-2026-12-02 (built 2026-12-02 with fakes)

Tasks T060 to T066 done, T067 open; decisions SAF-D23 to SAF-D29 in spec.md. Where it landed: `safety/domain/room.py` (`Known`, `Unattributed`, `effective`), `domain/group_scripts.py` (the five scripts as data), `domain/output_checks.py` and `domain/check.py` (the
`room-addressing` check, `RoomRules`), `domain/incident.py` (scope `class`: `OpenClass`, `MarkTeacherAlerted`, `MarkTeacherAlertFailed`), `domain/notice.py` (the console's retry schedule); `application/room_guard.py`, `application/teacher_alerts.py` (the commit, the consumer, the
notifier of the teacher alert), `application/preapproval.py` (`publish_group`, `group_safe_response`); `contracts/room.py`, `room_guard.py`, `class_escalation.py`, `teacher_alert.py`, `template.py`; `adapters/memory.py` (`FakeTeacherConsole`, `StaticRoster`). Not built: the
migration for the class-level incident and the `teacher_console` channel value (`0002_safety_class.sql`) and its PostgreSQL tests, which need `004`'s class gate, `011`'s class store and `009`'s class scope (T067). Constitution check: I (no transcript in the teacher alert, no text of an
unattributed speaker kept, the classifier only under every possible speaker's consent), II, III (SAF-P1 and SAF-I3 extended with proofs and evidence), IV (the facilitator proposes words; the scripts are fixed and pre-approved; a template is judged as one), VII (no class opens before
`007`'s benchmark and `008`'s experiment), X (the scripts are drafts and say so).

## Constitution check

- [x] Every utterance guarded or pre-approved; fail closed; escalation to a guardian in the family's language and channel; minimization with Korean patterns (I)
- [x] Context created on the owner's request of 2026-11-27 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] Models classify only; decisions are deterministic functions of their results (IV)
- [x] Escalation survives crashes (V)
- [x] Red-team golden scenarios GS-SAFE (VI)
- [x] No new modality (VII); no transcript in telemetry or notices (VIII); one notification provider per jurisdiction (IX)
- [x] No unsupported claim reaches a child (grounding check, SAF-I2); an incident is a flag for review, never a finding about a family (X)

## As built and measurements (newest first)

**2026-12-02 · Safety for Lumi in live classes (SAF-2026-12-02 b; T060 to T066).** Built with fakes: the room guard (the floor on every utterance of a room, the classifier only under `AllPermits`, `AttributedEscalation` and `UnattributedEscalation`, the class's threshold applied
again, `room-addressing`), the class escalation commit and consumer, the class-level incident, the teacher alert notifier with its fake console, the five group scripts as data in the policy version with the catalogue's `group_safe_response`, and the template context (SAF-D29,
found by the build: a facilitation template with a slot could not pass `speakable`). Tests now: unit 1,198 · property 48 · integration 66 (20 of them PostgreSQL, 7 static tests of the migration's text) · contract 34 = 1,346 (+148); tests marked as evidence: SAF-I1 34, SAF-I2 64,
SAF-I3 30, SAF-P1 61. Curated mutants: SAF-P1 7 and SAF-I3 5, all killed (`mu-5` to `mu-7` and `mu-4`, `mu-5` are the new ones; `SAF-I3/mu-2` and `SAF-P1/mu-2` were re-made for the lines the build changed). **Mutation (`tools/run_mutmut.py safety`)**: application 99.2 % (1168 of 1178),
domain 99.7 % (2478 of 2486) (thresholds 80 and 90; before 100 and 100). Defects found by the build: SAF-D29; the threshold needed a second application on the way to a flag; a review check that stood on `status` alone (a class-level incident's `Open` status and a missing teacher outcome were the same
refusal) became two checks at two places, which is what lets `mu-4` and `mu-5` each remove one. Not built: T067 (the PostgreSQL rows and the co-transaction over `011`'s class store and `004`'s class gate), the real console route, the real classifier calls for a room, any script's wording.

**2026-11-29 · `004`'s real gate and the roles (SAF-2026-11-29; INTEGRATION 1, T040b and T040c).** `EscalationCommit` takes
`family.contracts`' own types: `SafetyBlocks` is the signature of `ChildGate.set_safety_block` (`tx: Tx, child_id, cause_event_id`
→ `GateRefusal | None`), `EscalationRecording.record` takes the caller's `Tx`, and a refusal of the gate fails the commit with the
new `BlockRefused(code)` before the outbox row is written (the stand-in could not refuse and the commit never looked at an answer:
a child the gate does not know would have been written into the outbox without a block, which SAF-P1 S1 now forbids);
`safety.contracts.permit` re-exports `family.contracts`' `ProcessorEntry` and `ProcessorPermit`. `test_postgres_escalation.py` (4
tests, 3 before) runs the co-transaction over `004`'s real `GateService` and `PgStorage` (the application's login, forced row-level
security, one `PgTx` that carries the block and a row of the stand-in outbox, `001` having no commit yet): the block and the row
commit together or not at all, a crash between them leaves neither, a start that reaches the row waits for the commit and is refused
with `safety-block` after it and granted after its rollback, an unknown child fails the whole commit and a deleted child is left
alone; the unit tests run the same refusals over the family context's in-memory gate. `0001_safety.sql` no longer creates the four
roles of the service (`DO $$ … CREATE ROLE … $$`): the platform's migrator creates them before any migration and refuses role DDL
(PLT-D16); every `GRANT` and `CREATE POLICY` stays; the tests that apply the migration by hand call `ensure_app_roles` of
`tests/pg.py` (its list is checked against the platform's registry in `tests/infra/test_app_roles.py`), and a static test pins that
the migration creates, alters or sets no role. Tests now: unit 1,069 · property 37 · integration 58 (20 of them PostgreSQL, 7 static
tests of the migration's text) · contract 34 = 1,198; the tests marked as evidence: SAF-I1 17, SAF-I2 62, SAF-I3 20, SAF-P1 32.
Curated mutants (`tools/run_mutants.py`, re-run on 2026-11-29 on the tree of this change): **14 of 14 KILLED** (SAF-I1 3, SAF-I2 4, SAF-I3 3, SAF-P1 4; `SAF-P1/mu-1` rewritten for the new signature, `mu-4` added: a refusal that is not looked at).
mutmut (the same command, in a working copy started again from nothing on 2026-11-29 and measured against the code and tests
of this change): **domain 1,932 of 1,932 mutants detected (100.0 %), application 768 of 768 (100.0 %)**, no survivor (the tool
counts a timeout as detected; the application has three mutants more than on 2026-11-28 b, from the new branch of
`EscalationCommit.record`, and all fifteen mutants of that method are killed, by the unit tests of the refusal). The thresholds
are 90 % and 80 %. Not changed, and why: the PostgreSQL adapters behind the
repository ports (T040: the application's ports are synchronous and asyncpg is not), and the processor entry of the Claude adapters
(`CLAUDE_ENTRY` still stands in for the registry's: until the registry holds it no disclosure of a guardian can cover it, so the
classifiers refuse, which is the fail-closed answer).

**2026-11-28 b · the PostgreSQL pass and the second mutation run (SAF-2026-11-28 b).** The live test of the migration moved onto the
suite's PostgreSQL 16 (`tests/pg.py`: `pg_server`, `pg_database`): it runs here and is skipped only where PostgreSQL 16 is not
installed, and under the mutation runs, which measure the domain and application code over the in-memory repositories. Nineteen
tests run against the real schema (`test_migration.py` 6, `test_postgres_tables.py` 10, `test_postgres_escalation.py` 3; helpers
in `pg_support.py`, and six static tests of the migration's text that run everywhere): grants and the immutability trigger, the shape of every row, the
stored form of an incident through `jsonb` to the same state, two connections racing on one version of a log, eight consumers
delivering one unsafe response, a compare-and-set on a notice with six workers, row-level security by role with the owner bound by
`FORCE` (SAF-D22), and `EscalationCommit` in a real PostgreSQL transaction against a stand-in gate. The tests were checked
against twenty deliberate changes of the migration (the `FORCE` or the policy dropped, a policy that reads every child, the
trigger dropped, a grant widened, a unique key or a check dropped): every change was noticed. A surviving mutant of the first
run showed `CheckContext.language` to be a field that no check reads, and the acknowledgement consumer to answer `rejected`
(never retried) to a write race it lost: both amended (History 10 and 11). Tests now: unit 1,061 · property 37 · integration 56
(19 of them PostgreSQL) · contract 34 = 1,188, in about 8 s. The context passes `ruff check` and the strict `mypy` of the change gate
(`pyproject.toml`): `TypeGuard` on the number checks, a typed `_ask`, `partial` where a lambda could not be typed, and a `noqa: BLE001`
with its reason on each of the six boundaries that catch `Exception` on purpose. Curated mutants: **13 of 13 killed** (SAF-I1 3, SAF-I2 4, SAF-I3 3,
SAF-P1 3), each by the tests of its own invariant. mutmut (`python3 tools/run_mutmut.py safety --python .venv/bin/python
--max-children 2 --show`, a kept working copy that resumes and tests earlier survivors again): **domain 1,932 of 1,932 mutants
detected (100.0 %), application 765 of 765 (100.0 %)**, no survivor (the tool counts a timeout as detected). The run before the
last edits (after the lint and type fixes) had domain 99.9 % (1,938 of 1,940) and application 99.5 % (761 of 765); its six survivors were
two `typing.cast` calls, which no test can tell from their absence (the casts were removed), and the time of a repaired or a
delivered notice, which a clock that does not tick could not tell from the time of its repair (a ticking clock now does). The
thresholds are 90 % and 80 %.

**2026-11-28 · the build (SAF-2026-11-28).** `src/arkacademy/safety`: domain 21 modules, 2,411 lines; application 6, 855; adapters
4 (the in-memory repositories, the three Claude classifiers over a `ModelGateway` port, the prompts) and a 129-line migration;
contracts 6, 392. Tests: unit 20 files, 4,501 lines; property 8, 1,570; integration 10, 1,756; contract 2, 225; synthetic
fixtures and a fault catalogue in `tests/fixtures/safety`. The first mutmut run (before the second pass) scored domain 91.8 %
(1,827 of 1,990) and application 97.1 % (766 of 789); its 186 survivors were error messages that nothing pinned, boundaries and
a few equivalent mutants, and the second pass pinned or removed them.

- *Evidence per invariant*: SAF-I1, SAF-I2, SAF-I3 and SAF-P1 each have `pt-init`, `pt-step` (states generated directly from J,
  oracles written from the spec in `tests/property/safety/oracles.py`), `pt-trace` (a `RuleBasedStateMachine` with a ghost record
  for SAF-I1 and SAF-I3, a protocol model with crashes and redeliveries for SAF-P1), unit and integration tests, and curated
  mutants (`tests/mutants/SAF-*/mu-n.patch`, made with `tools/make_mutant.py`).
- *Deterministic stages* (CPython 3.13, one core, the default policy): the input floor 25 to 67 µs and the redaction 22 to 45 µs
  for a child's sentence in English or Korean; the twelve checks of the output guard 55 µs for a draft. The classifier is the
  200 ms stage of `001`'s latency budget; the deterministic part needs under a millisecond.
- *Defects found by the tests while building* (each has a pinning test): `math.isfinite(10**400)` raised `OverflowError` in three
  parsers (`domain/numbers.py`: `is_number`, `is_unit`); a phone number was redacted as a name (`call me at 010…`) and
  `my name is not important` as a name; `my dad hit my ball` and `아빠가 공을 때렸어요` escalated as abuse (the rules now name the
  body and the filler); the street pattern ate the sentence's full stop; pre-approval spent two model calls before it refused an
  approval that was for another text (the cheap refusals now come first); the closures that compiled each rule group at import
  could not be mutated (`check_group` is a function of the group's name).
- *Not built, and why*: the notification providers and their contract tests (SAF-Q4: no provider chosen); the platform model
  gateway and the capability benchmark of these classifiers (`009`, a key, `007` EVL-I6); the review of the rule sets, the
  prompts, the Korean notice texts and the safe-response scripts, so that **no script is approved and none can be spoken**
  (SAF-Q3, a person); the grounding classifier's calibration set (SAF-Q5); the PostgreSQL adapters behind the repository ports
  and the integration with `004`'s own gate adapter and `001`'s commit (T040); the home of the approval records and `003`'s
  `ApprovalLookup` (SAF-Q6, T042); the red-team corpus report (SC-SAF-1, T090).

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
