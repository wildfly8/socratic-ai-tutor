---
description: "Tasks of the learner progress context"
---

# Tasks: Learner progress

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

The consumer, the stores and the reports are built and tested here for concepts (phase 2 below, LRN-2026-12-03 c). What is left outside this context needs a service that is not wired yet (the roles of `009`), an amendment of
another context (T067 lists the files that still use the earlier names), or an owner's decision.

- [ ] T036 Wire the consumer into the service: register `EvidenceConsumer.handle` with the outbox relay of `009` (`platform.application.relay`, FR-PLT-10) for the topics `tutoring.evidence` and `tutoring.lifecycle`, and `ProgressPurgeTarget` into the deletion manifest of `004`'s
  `PurgeService`; grant the application role (`socratic_ai_tutor_app`) what it needs on the schema `progress` (the migration grants nothing yet; the tests grant by hand) and connect the nightly audits as a role that bypasses row-level security, or as a
  cross-learner role with its own `SELECT` policy, which is the platform's preference (PLT-D17: no `BYPASSRLS` among its roles; PLT-Q11) · blocked on `009` (the audit role) · the relay exists; the gate, the audit connection and the purge target are built (T036a) and were re-made for concepts with T064
- [ ] T037 Schedule the weekly report job (`ReportService.render`, one report per learner and week) with `009`'s scheduler (`platform.contracts.jobs`, PLT-D26), the two nightly audits (`audit_outbox`, `audit_reports`) and the weekly notice, a link and not the content, to the
  learner and, for a minor, to the guardian (LRN-D7, LRN-D16; FR-LRN-7) · blocked on `004` (the channels, LRN-Q6) and the wording of LRN-Q2
- [ ] T038 `001`'s code for the language of `@v2` (`specs/001-tutoring/contracts/session-events.md`, TUT-2026-12-03 b): `QuestionResolved@v2` with `concepts[]`, `claim` and `evidence`, `SessionClosed@v2` with `active_s`, the learner id on every outbox row (the earlier amendment of LRN-Q3 is built:
  `001` emits `active_s` and the learner id) · `001-tutoring` (its code wave); the consumer reads `@v2` only (T059): a `@v1` row is dropped as `unknown_schema`, so until `001` emits `@v2` nothing is applied
- [ ] T042 [owner] The wording of the learner's report (LRN-Q2), in English, reviewed and approved by the owner before any learner or guardian sees a report (FR-LRN-6) · owner

## Done

*Note (2026-12-03 b): the tasks below were done for the earlier design, progress per word. The redefinition re-made the code and the evidence of T001, T002, T010, T020 to T024, T030 to T035, T036a, T040, T043, T090 to T092 (phase 2, T052 to T066, done in LRN-2026-12-03 c); T041 and the Korean
templates of T024 and T033 describe withdrawn features and are marked withdrawn; T039 stands (the import contract on the report path is kept).*

- [x] T041 WITHDRAWN 2026-12-03 b as built (the parent portal's Korean and English screen for a learner's guardian; the screens are now `004`'s learner screen and guardian portal, FAM-D38, over `ReportView`): The progress screen and its read-only route in the parent portal (`web/`, FR-LRN-6, FR-LRN-7; `004` FAM-2026-11-29 b):
  `GET /api/learners/{id}/progress?lang=ko|en` (`family/adapters/http_portal_routes.py`) calls `GuardianReports.view` and `text` with the
  `GuardianScope` that `004` resolved from the session, never with an id that the request names for who the guardian is; a learner of
  another household is a 404 before the report service is asked (and the service raises `ScopeError` as well); the words are named by
  `WordLabels`, a word without a name is left out and no text is made for it, and the answer holds the report's own fields and nothing
  else (no score, comparison, streak, feeling or model text). The screen is `web/src/portal/ui/ProgressScreen.tsx` (words met, recalled
  and mastered with their days, lessons and minutes, in Korean or English). The guardian-only endpoint test of LRN-I4:
  `tests/unit/family/test_portal_routes.py` (the closed set of fields, the report service asked under the guardian's scope for one learner,
  an unlabelled word), `test_portal_isolation.py` (another household's learner by every route: the same answer as for an unknown learner, and
  the report service not even called), `tests/e2e/test_portal.py` (the screen in a browser, in both languages); the wording of the report
  is still LRN-Q2 (T042)
- [x] T036a `004`'s real gate under the stores (LRN-2026-11-29, LRN-D11, LRN-D13): the stand-in `GateToken`, `ConsentStatus` and
  `LearnerGate` are gone, the tokens are `family.contracts.GateToken`s and `drop_reason(token)` reads their `consent_status`;
  `adapters/family.py`'s `FamilyGate` is `GateAccess` over `LearnerGate.token` (a family transaction held around the store's own,
  from before it begins until after it commits; a read takes its token in a transaction that ends at once) and
  `ProgressPurgeTarget` is progress's `PurgeTarget` (`schema = "progress"`, refused unless the gate says `Deleted`); the stores'
  repositories ask the token again before they write (`GateRefused`); `PgProgressStore(connect, gate, *, connect_audit=None)` reads
  the learners and the processed rows of the nightly audits through a connection of a role that bypasses row-level security. Tests:
  `tests/integration/progress/test_family_gate.py`, `test_postgres_store.py` (the real gate on PostgreSQL, a role with no privilege on
  `family`, the audit role, a lapsed hold), `test_memory_store.py`, `tests/unit/progress/test_consumer.py`; mutants `LRN-P1/mu-4` to `mu-6`
  added and `mu-1`, `mu-2` rewritten
- [x] T040 `curriculum.contracts.ItemRef` in place of `progress.contracts.ItemRef`, the words' labels read through
  `curriculum.contracts.WordLabels` (`ReportService` takes a `WordLabels`; `CurriculumReader` is one), and the two `ProgressView`
  types reconciled (LRN-D12): `progress.contracts.ProgressView.for_curriculum(completed_plans)` is what `CurriculumPort.next_plan`
  takes; `tests/contract/progress/test_conformity.py`, `tests/integration/cross/test_progress_curriculum.py` (the real reader: a
  due review resolves to a published item, the next plan follows the evidence, the guardian's text uses the curriculum's labels and
  is not made for a word it does not know)
- [x] T001 Package skeleton `src/socratic_ai_tutor/progress/{domain,application,adapters,contracts}/__init__.py` (existed; LRN-2026-11-28)
- [x] T002 [P] Migration `src/socratic_ai_tutor/progress/adapters/migrations/0001_progress.sql`: `learner`, `evidence` (unique
  `(learner_id, event_id)` and `(learner_id, seq)`), `lessons`, `word_state` (LRN-I3's P as a table constraint), `reports`
  (once per learner, cut-off and period), `processed_events` (unique `event_id`), row-level security forced on every table;
  executed against PostgreSQL 16 by `tests/integration/progress/test_migration.py` (seven tests: keys, closed value lists that
  agree with the domain's enumerations, the schedule constraint, the cascade a purge uses, the report key, RLS)
- [x] T010 Hypothesis strategies and independent oracles in `tests/property/progress/strategies.py` and `oracles.py`: F-states
  and J-states built from the oracles' fold, not the implementation's; the oracles read LRN-I2's P and LRN-I4's P (a) to (d) from
  the evidence alone
- [x] T020 [P] LRN-I1 evidence: `pt-init`, `pt-step` (new, duplicate, early and late records), `pt-trace` (permuted and
  duplicated replay) in `tests/property/progress/test_fold.py`; unit tests of the named examples; integration through the
  consumer and the store (`test_memory_store.py`, `test_evidence_delivery.py`) and against PostgreSQL (`test_migration.py`,
  `test_postgres_store.py`: unique keys, rehydration, and a differential test of the two stores); mutants `mu-1`…`mu-4` killed
- [x] T021 [P] LRN-I2 evidence: `tests/property/progress/test_mastery.py` (J-states with one more recall of every outcome;
  unverified recalls; the converse of P), integration `test_mastery_delivery.py`; mutants `mu-1`…`mu-4` killed
- [x] T022 [P] LRN-I3 evidence: `tests/property/progress/test_schedule.py` (snapshots with every box, state and outcome);
  integration `test_queries.py` (the due-review query returns exactly the words with `nextAt ≤ now`) and the same query
  against PostgreSQL; mutants `mu-1`…`mu-3` killed
- [x] T023 [P] LRN-P1 evidence: `tests/property/progress/test_evidence_delivery.py` (J-states built directly through the
  store: any applied subset, any gate status, a purge done or pending; deliveries duplicated and reordered, crashes at every
  statement, revocation, re-consent, deletion, purge; a ghost model of what must have been applied); integration
  `test_evidence_delivery.py` (in memory) and `test_postgres_store.py` (consumer killed between statements and its connection
  terminated, a revocation waiting for the share lock, nothing written once consent ended, a redelivery after a purge, row-level
  security); mutants `mu-1`…`mu-3` killed
- [x] T024 [P] (the golden Korean texts WITHDRAWN 2026-12-03 b) LRN-I4 evidence: `tests/property/progress/test_reports.py` (render, then recompute every field from `E≤v` and
  `Life≤v`; out-of-order evidence interleaved with rendering; the re-render audit at every step), unit tests of the templates
  (golden Korean and English texts, the closed set of lines, no feeling or praise words, the same facts in both languages),
  integration `test_reports.py` (a report rendered while evidence is applied, the audit finding a forged report, the guardian's
  scope and siblings, the text), `test_week_scenario.py` (GS-LEARN-03, GS-LEARN-04 and GS-ASR-04 as far as progress goes), and
  PostgreSQL (repeatable read; round trip of the report); mutants `mu-1`…`mu-4` killed. The route that serves a report to a
  guardian is T041
- [x] T030 [US1] `LearnerProgress`, `F` (`word.step`, `word.fold`), `ApplyEvidence`, `ApplyLesson`, `as_of`, `rehydrate`,
  `Purge`, due reviews and `render_report` in `src/socratic_ai_tutor/progress/domain/` (FR-LRN-2, FR-LRN-3)
- [x] T031 [US3] The consumer with the gate lock, the learner's row lock and the processed row in one transaction, in
  `src/socratic_ai_tutor/progress/application/consumer.py` and the intake in `intake.py` (FR-LRN-1, LRN-D5, LRN-D9); the registration with
  the relay is T036
- [x] T032 [US4] `due_reviews` and `progress_view` in `src/socratic_ai_tutor/progress/application/queries.py` (FR-LRN-4), and the
  published `ProgressPort`, `ProgressView`, `ItemRef` in `src/socratic_ai_tutor/progress/contracts/`
- [x] T033 [US5] (the Korean templates WITHDRAWN 2026-12-03 b: English only; LRN-D6) The weekly report snapshot (`domain/report.py`), its service (`application/reports.py`), its Korean and
  English templates (`application/templates.py`, provisional wording: LRN-Q2) and the published `GuardianReports` and
  `GuardianReportView` (FR-LRN-6, FR-LRN-7, LRN-D6, LRN-D8); the screen and route are T041, the schedule T037
- [x] T034 Purge on `family.deletion`: `EvidenceConsumer.handle_deletion` purges only when the gate says `Deleted` (S4) and the
  redelivery is dropped by the gate check (FR-LRN-5); registering it with the event is T036
- [x] T035 [US6] Unverified recall in the fold (keeps box and state) and in intake (a correct, hint-free answer with a doubtful
  or missing grade) (FR-LRN-3, LRN-D2)
- [x] T043 `PgProgressStore` in `src/socratic_ai_tutor/progress/adapters/pg_progress.py` (asyncpg): the same unit-of-work port as the
  in-memory store, the share lock then the learner's row lock, repeatable read for reads, `app.learner_id` for row-level security
- [x] T090 Nightly outbox-versus-processed audit as a function, `audit_outbox` (SC-LRN-2); its schedule is T037
- [x] T091 Nightly report re-render audit as a function, `audit_reports` (SC-LRN-4); its schedule is T037
- [x] T039 An import-linter contract that `socratic_ai_tutor.progress` may not import `socratic_ai_tutor.platform.model_gateway` (LRN-I4 S4.3):
  `.importlinter`, contract `no-model-on-the-report-path` (LRN-2026-11-28 b; the gateway package exists as a placeholder until
  `009` T012 builds it); a planted import in a scratch copy breaks it; `tests/unit/progress/test_contracts.py` still pins it
- [x] T092 Contract tests of the intake against rows written from `001`'s published language
  (`tests/contract/progress/`, `tests/fixtures/progress/session_events/`): to be replaced by recorded rows when `001` emits them

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `progress/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real learner data committed

## Phase 1: Convergence

- [ ] T044 HIGH: Bring `progress` to the change gate's standard: ruff (35 recorded findings in `src/socratic_ai_tutor/progress` and its four test trees) and mypy strict on domain and application (9 recorded) to zero, then delete the records from `[tool.socratic_ai_tutor.gate]` in pyproject.toml and add the paths to `strict` per Constitution Quality Gates (partial)
- [ ] T045 HIGH (re-scoped 2026-12-03 b: the rows are `@v2`, with T059): Add a cross-context integration test that feeds the real outbox rows of `001`'s committer (`PgOutbox`, `topic_of`, real `SessionStarted`, `QuestionResolved`, `SessionClosed` with `active_s` and `learner_id`) through the relay port into `EvidenceConsumer`, and replace the hand-written rows of `tests/fixtures/progress/session_events/` by recorded ones; `001` emits the fields now, so lessons and minutes are reportable per LRN-Q3, T092, FR-LRN-1, FR-LRN-6 (partial)
- [ ] T046 (the report is now the learner's, with the guardian's copy for a minor) Publish a golden-harness checker for the guardian report (a function over `ReportService` and `audit_reports` that answers `audit(LRN-I4)` and the report channel of `007`'s tutoring harness) so that `001`'s GS-LEARN-04 and GS-PRIV-01 stop being pinned as `not_audited`, with a contract test per LRN-I4 (Golden: GS-LEARN-04), contracts/tutoring-harness.md (missing)
- [ ] T047 Record the delay from a session event to its application through the platform's telemetry port (a histogram without learner ids) and add the nightly check that p95 stays within 60 s per SC-LRN-1, Constitution VIII (missing)
- [x] T048 REMOVED 2026-12-03: the decision on group-practice evidence from the withdrawn group program no longer exists (the owner's scope change of 2026-12-03)
- [ ] T049 Write the TLA+ model of LRN-P1 (redelivery, crash between statements, revocation racing the apply) and its Apalache and TLC runs through `formal/progress/run.sh`; running the checkers is the owner's call, as for TUT-P2 per Constitution III (process invariant with crashes, SHOULD), plan: "the TLA+ model of the relay (a SHOULD)" (missing)
- [x] T050 DONE in LRN-2026-12-03 b (corrected in the rewritten spec.md, plan.md and tasks.md: LRN-Q3 closed, the relay and the scheduler exist, the progress screen is `004`'s): Amend the stale statements: spec.md "Current model" says the progress screen in `web/` is not built (T041 built it), LRN-Q3 says it is open until `001` emits `active_s` and `learner_id` (it does), the T036, T037 and T038 blockers name a relay and a scheduler of `009` that now exist (`platform.application.relay`, `platform.contracts.jobs`; PLT-D26), and plan.md "Last amended" per Constitution II (contradicts)

## Phase 2: The Socratic redefinition (LRN-2026-12-03 b)

*Built in LRN-2026-12-03 c (T052 to T066; the figures are in plan.md "As built"); T051 is the owner's and stays open, and the files outside this context that still use the earlier names are T067. The order was that of plan.md, "As planned". Tests first: each evidence task wrote its tests before the code of the task that enforces the invariant.*

- [ ] T051 [owner] Confirm or change the decisions LRN-D14 to LRN-D16 proposed by LRN-2026-12-03 b, and answer LRN-Q1 (the review intervals for adult learners), LRN-Q4 (the source of the learner's time zone, with `004`), LRN-Q6 (the notice channels) and LRN-Q7 (a "to revisit" line in the report) · owner · blocks the code wave from T052
- [x] T052 Evidence first: strategies and independent oracles for concepts in `tests/property/progress/{strategies,oracles}.py`: `F`-states and J-states built from the oracles' fold (not the implementation's); the oracles read LRN-I2's P (a) and (b) and LRN-I4's P (a) to (d) from the evidence alone; events of
  several concepts and sessions facts on several days; contract tests of intake against rows written from `001`'s `@v2` language in `tests/contract/progress/` and `tests/fixtures/progress/session_events/` (LRN-I1, LRN-I2, LRN-I3, LRN-I4, LRN-P1; data-model §4)
- [x] T053 The domain: `evidence.py` (the four outcomes, the concept, the inquiry, the claim), `concept.py` (`step`, `fold`, the confidence; replaces `word.py`), `progress.py` (`ApplyEvidence` keyed by `(event, concept)`, `ApplySession`, `as_of`, `rehydrate`, `due`, the claims resolved, `Purge`), `report.py` (`ProgressReport`) in
  `src/socratic_ai_tutor/progress/domain/` (FR-LRN-2, FR-LRN-3, LRN-D14, LRN-D15)
- [x] T054 [P] LRN-I1 evidence re-made: `pt-init`, `pt-step` (new, duplicate, early and late records; the records of one event), `pt-trace` (permuted and duplicated replay) in `tests/property/progress/test_fold.py`; unit tests of the named examples; integration through the consumer and the store (in memory)
  and against PostgreSQL (the unique key, rehydration, the differential test of the two stores); the four curated mutants `LRN-I1/mu-1` to `mu-4` re-made, all killed
- [x] T055 [P] LRN-I2 evidence re-made: `tests/property/progress/test_understanding.py` (J-states with one more record of every outcome; unverified articulations; the confidence; the converse of P; the two-sessions-two-days cases), integration `test_understanding_delivery.py`; the four curated mutants
  `LRN-I2/mu-1` to `mu-4` re-made, all killed
- [x] T056 [P] LRN-I3 evidence re-made: `tests/property/progress/test_schedule.py` (snapshots with every box, state and outcome); integration `test_queries.py` (the due-review query returns exactly the concepts with `nextAt ≤ now`) in memory and against PostgreSQL; the three curated mutants `LRN-I3/mu-1` to
  `mu-3` re-made, all killed
- [x] T057 [P] LRN-P1 evidence re-made: `tests/property/progress/test_evidence_delivery.py` (J-states built directly through the store: any applied subset, any gate status, a purge done or pending; deliveries duplicated and reordered, crashes at every statement and between the records of one
  event, revocation, re-consent, deletion, purge; a ghost model of what must have been applied); integration (in memory and against PostgreSQL: the consumer killed between statements, a revocation waiting for the share lock, nothing written once consent ended, a redelivery after a purge, row-level security);
  the six curated mutants `LRN-P1/mu-1` to `mu-6` re-made, all killed
- [x] T058 [P] LRN-I4 evidence re-made: `tests/property/progress/test_reports.py` (render, then recompute every field from `E≤v` and `Life≤v`; out-of-order evidence interleaved with rendering; the re-render audit at every step; both audiences), unit tests of the templates (golden English texts, the closed set of
  lines, no feeling, difficulty or praise words, the same facts for both audiences), integration `test_reports.py` and `test_week_scenario.py` (GS-LEARN-03, GS-LEARN-04 and GS-ASR-04 as far as progress goes) and PostgreSQL (repeatable read; round trip of the report); the four curated mutants `LRN-I4/mu-1` to `mu-4` re-made, all killed
- [x] T059 Intake for `@v2` in `application/intake.py`: the total decoder (one evidence record for each distinct concept of a resolved question, the session fact, the drop codes of data-model §4), the learner's zone through a port with a configured default of UTC (LRN-D9, LRN-Q4), no grade, label, scaffold level or words kept
  (S4.4; FR-LRN-1)
- [x] T060 The consumer: all the records of one event applied in one transaction with the processed row (A5), the crash test between two records of one event, the drop for lack of consent without the learner; `application/ports.py` and the stores follow the new keys (FR-LRN-1, LRN-D5, LRN-D9)
- [x] T061 Queries and views: `due_reviews` as `ConceptRef`s, `progress_view` with `ConceptProgress` and `resolved_claims`, `ProgressView.for_curriculum()` (FR-LRN-4, LRN-D12); `tests/contract/progress/test_conformity.py` and `tests/integration/cross/test_progress_curriculum.py` re-made against `003`'s inquiry language (done here for the contract test against `curriculum.contracts` as published; the cross-context test is in T067)
- [x] T062 Reports: both audiences of the report, the closed English catalogue of `templates.py` (provisional wording, LRN-Q2), the weekly job's render, the audits over the new record; the Korean catalogue and the `ko` language are deleted (FR-LRN-6, FR-LRN-7, LRN-D6, LRN-D16)
- [x] T063 The published language: `progress.contracts` replaced by the types and ports of contracts/progress-api.md; the import contract `no-model-on-the-report-path` stays; `001`, `003` and `004` adopt the names in their own tasks
- [x] T064 The adapters: `0001_progress.sql` rewritten for concepts (data-model §5), `adapters/memory.py` and `adapters/pg_progress.py` re-made, `adapters/family.py` and the integration tests on `004`'s real gate kept (names after the mechanical rename); the migration policy for undeployed migrations is confirmed with `009`
- [x] T065 The 21 curated mutant patches re-made against the new code (`tests/mutants/LRN-I1/mu-1` to `mu-4`, `LRN-I2/mu-1` to `mu-4`, `LRN-I3/mu-1` to `mu-3`, `LRN-I4/mu-1` to `mu-4`, `LRN-P1/mu-1` to `mu-6`: ids and counts unchanged), `python3 tools/run_mutants.py --only LRN-I1 --only LRN-I2 --only LRN-I3
  --only LRN-I4 --only LRN-P1` reports every one KILLED, `python3 tools/run_mutmut.py progress` reaches at least 90 % on the domain and 80 % on the application, and `python3 tools/check_invariants.py --code --only LRN` passes; the figures go into plan.md "As built"
- [x] T066 Delete the code, tests, fixtures and golden texts of the withdrawn design in the commits that replace them: `domain/word.py`, the introduction and recall kinds, `WordLabels` and `ItemRef` uses, the Korean templates and their golden files, the lesson-fact names, the earlier default zone and the caller-named completed plans
- [ ] T067 The files outside this context that still use the earlier names, re-made by their owners on the names of `progress.contracts` and of the progress test support (the contexts rewrite their own files; a scan of the imports found these on 2026-12-03,
  after T066): source `family/adapters/http_portal_routes.py` (`Language`: there is no language, the audience is `Audience`), `family/adapters/http_portal_services.py` (`GuardianReports` is `LearnerReports`, `GuardianReportView` is `ReportView`),
  `tutoring/testing/neighbour_fakes.py` (`WordProgress` is `ConceptProgress`; `ProgressView` has `resolved_claims` and `ConceptProgress` values); tests `tests/integration/cross/{rig,test_deletion,test_progress_curriculum,test_reconsent,test_revocation}.py` (`KST`, `LessonFact`,
  `intro`, `lesson`, `recall`, `MissingWordLabel`, `EvidenceConsumer(store, KST)`: the support is `SessionFact`, `independent`, `supported`, `explained`, `unverified`, `event_records`, `session_fact`, the harness zone `ZONE` and the consumer's default `ConfiguredZone()`),
  `tests/integration/platform/test_relay_wiring.py` (`Kind`, `LessonFact`, `KST`) and `tests/unit/family/{portal_support,test_portal_routes}.py` (`DatedWord`, `GuardianReportView`, `Language`); until `tests/integration/cross/test_progress_curriculum.py` imports again, `python3 tools/run_mutants.py --only LRN-I1
  --only LRN-I4` stops at its baseline on the real tree (the file carries the markers of both; its conftest imports the cross rig), and the 21 mutants were run on a copy of the tree without that one file · `001`, `003`, `004`, `009` and the coordinator, each for their files · not blocked by anything here
