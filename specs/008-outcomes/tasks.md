---
description: "Tasks of the outcomes context"
---

# Tasks: Outcomes and MVP acceptance

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

*Last amended 2026-12-03 (OUT-2026-12-03 b: the redefinition for a pilot with volunteer adult learners; the code wave is Phase 8, T101 to T109; open tasks are re-based where they name the earlier design; OUT-2026-12-03: the class pilot removed, T060 to T065 deleted; before: 2026-11-29, OUT-2026-11-29 b). What is built and how it was measured is in [plan.md](./plan.md), "As built and measurements". Every transition that
reaches a learner or a family runs only on the owner's word (AGENTS.md): the tasks below build the records, guards and state machines for them and nothing that performs
them (OUT-D24); the open tasks name what is not built and why.*

## Open tasks

- [ ] T032b [US3] The assessment and survey **screens** in `web/` and the voice channel's use of the scripted envelope (OUT-D10): the backend they call is built
  (`assessment_service.py`, `surveys.py`); the lines a learner hears are OUT-Q11 (`005` pre-approves them, TUT-P1, and the owner approves the text)
- [ ] T034b The survey screens for learners (the learner settings screen of `004`, or the web client) and the wording of the surveys, which is the owner's to write and approve and which runs only on the owner's word (OUT-D20); re-based 2026-12-03: the parent portal's survey pages, the Korean wording and the price questions of the earlier protocol are withdrawn (OUT-D12)
- [ ] T036b The container image that pins the analysis by digest (`009`), the content-addressed Parquet export of OUT-D9, and the mixed-effects model and multiple
  imputation of the pre-registration (OUT-D15, OUT-Q9): a statistics dependency to decide with `009`
- [ ] T039 The request in the consent not to study, look up or discuss the assessed topics (or ask another assistant about them) until the delayed post-test, and the survey's exposure question (FR-OUT-11, OUT-D11); the wording is the owner's; re-based 2026-12-03: the exclusion of the assessed words from outside English classes and the educator briefing are withdrawn
- [ ] T041 `HeldOutPort` over PostgreSQL for `001`'s synchronous assembler: it reads `outcomes.enrollment_state` through the `tx` it is handed and takes the learner's row lock
  `FOR SHARE` (`HeldOutService.held_out_in` is the read, `held_out_refs` the rule); blocked on `001`'s assembler and `009`'s transaction handle (`contracts/ports.md`)
- [ ] T042 The real implementations of the ports that this context asks of its neighbours: `LessonIndex`, `LessonControl`, `ExpressiveMatcher` (`001`; re-based 2026-12-03 as the `RubricMatcher` of T107), `ChildGateReader`
  (`004`: the gate's share lock held until the outcomes transaction commits, FAM-P1), `ExternalFacts` (`001`, `005`, `007`: the review part is `adapters/evaluation.py`'s
  `review_row` and `critical_incidents`) and `CostExports` (`009`), each held to the contract tests of `tests/contract/outcomes` and the checklist of
  [contracts/ports.md](./contracts/ports.md); `CapabilityReports` and `ReleaseVerdicts` over `007`'s types are built (`adapters/evaluation.py`), and need only the functions that give
  the latest report and rows
- [ ] T043 The platform's scheduler calls `DelayWindowJob.run_all` and `OfferService.expire_due` (they are functions; nothing here runs them, OUT-D24) and wires
  `ExposureConsumer` to the relay of `tutoring.lifecycle`
- [ ] T044 The reviewer blind-review workflow beyond the deterministic sample (`blind_review_sampled`) and the audio retention it needs: the owner's (AGENTS.md)
- [ ] T045 The pause of the pilot on a critical safety failure (FR-OUT-9, OUT-Q14): the mechanism is specified in no context
- [ ] T046 The owner's console that makes the owner's word (`OwnerWord`, OUT-D24): the lock, an enrollment, the offer's record, the acceptance import and the decision each
  take it as an argument and nothing in this repository makes one
- [ ] T090 Protocol pre-registration document finalized and locked, in English, on the owner's word; recruitment of volunteer adult learners (OUT-Q1); ethics review if publishing (OUT-Q2); the thresholds ratified or re-set (OUT-Q3), the target monthly price and the cost ceiling (OUT-Q4), the dates and blackout days (OUT-Q5), the estimator (OUT-Q9), the age range (OUT-Q10), the rule's gap (OUT-Q12), the assessment questions (OUT-Q13), the primary item kind (OUT-Q18), the jurisdiction and the legal review (OUT-Q19) and the assessed sets (OUT-Q20) decided; none is work for an agent
- [ ] T091 Vision-gate experiment protocol for after the MVP (OUT-D6), as a separate amendment

## Done

- [x] T001 Package skeleton `src/socratic_ai_tutor/outcomes/{domain,application,adapters,contracts}/__init__.py` and `analysis/`
- [x] T002 [P] Migration `src/socratic_ai_tutor/outcomes/adapters/migrations/0001_outcomes.sql` (schema `outcomes`: append-only log, enrollment read model, ledger, locks, snapshot,
  forced row-level security, `purge_child`); its table and column names are what `009`'s isolation test seeds, and stay stable
- [x] T010 Generators for protocols, cohorts, schedules and sessions in `tests/property/outcomes/strategies.py`, with the independent oracles of `oracles.py`
- [x] T020 [P] OUT-I1 evidence: property suite `tests/property/outcomes/test_protocol_lock.py`, mutants `mu-1` and `mu-2`, the lock through the services and PostgreSQL
  (`tests/integration/outcomes/test_protocol_and_enrollment.py`, `test_postgres_store.py`, `test_migration.py`)
- [x] T021 [P] OUT-I2 evidence: property suite `tests/property/outcomes/test_assessment.py`, mutants `mu-1` to `mu-3`, a whole assessment through the service
  (`tests/integration/outcomes/test_assessment_service.py`)
- [x] T022 [P] OUT-I3 evidence: property suite `tests/property/outcomes/test_assignment.py`, mutants `mu-1` to `mu-3`, concurrent enrollments in memory and on PostgreSQL
- [x] T023 [P] OUT-I4 evidence: property suite `tests/property/outcomes/test_spacing.py`, mutants `mu-1` to `mu-3`, the administration racing a lesson start
- [x] T024 [P] OUT-I5 evidence: property suite `tests/property/outcomes/test_decision.py`, mutants `mu-1` to `mu-3`, the analysis twice and in two processes
  (`tests/integration/outcomes/test_decision.py`)
- [x] T025 [P] OUT-P1 evidence: property suite `tests/property/outcomes/test_held_out.py`, mutants `mu-1` to `mu-3`, a simulated four-learner pilot in memory and on
  PostgreSQL (`tests/integration/outcomes/test_held_out.py`), the assembler contract (`tests/contract/outcomes/test_assembler_contract.py`)
- [x] T030 [US1] `PilotProtocol` and the lock (`domain/protocol.py`, `draft_protocol.py`, `application/protocol_service.py`): the draft of
  [pilot-protocol.md](./pilot-protocol.md) as content that cannot be locked, the lock only on the owner's word and for complete content (OUT-D24, OUT-D28) (FR-OUT-1)
- [x] T031 [US2] Enrollment with consent, assent and the locked list (`domain/enrollment.py`, `application/enrollment_service.py`): the register, participant keys,
  withdrawal, the delay window and completion (FR-OUT-2, FR-OUT-3, OUT-D16, OUT-D17)
- [x] T032 [US3] The assessment backend (`domain/assessment.py`, `application/assessment_service.py`): the scripted, feedback-free session, items from `003`'s assets, the
  delayed item on the exposure index of its own transaction, withdrawal (FR-OUT-4, OUT-D2, OUT-D21, OUT-D23, OUT-D29); the screens are T032b
- [x] T033 [US4] `HeldOutPort` (`contracts/__init__.py`, `application/held_out.py`, `adapters/memory.py`), the exposure index (`domain/exposure.py`,
  `application/exposure.py`) and the delay-window job as a function (`application/window_job.py`) (FR-OUT-5, OUT-P1, OUT-D22)
- [x] T034 [US3] Surveys and the interview guide as data and scoring (`domain/survey.py`, `application/surveys.py`): no family-facing wording (OUT-D20) (FR-OUT-6); the pages
  are T034b
- [x] T035 [US5] The metrics of [acceptance-criteria.md](./acceptance-criteria.md) as pure functions and the descriptive dashboard's data model (`domain/metrics.py`,
  `domain/rows.py`) (FR-OUT-7)
- [x] T036 [US5] The snapshot export (`domain/snapshot.py`, `application/snapshot.py`), the decision (`domain/decision.py`, `application/decision_service.py`) and the pinned
  deterministic analysis package `analysis/` with its adapter (`adapters/pinned_analysis.py`) (FR-OUT-8, OUT-D9, OUT-D15); the container and the Parquet export are T036b
- [x] T037 [US7] (dormant since 2026-12-03, OUT-D12: the records stay, nothing reads or performs them) The offer's record, its seven-day window and the acceptance import, as records and state machines only (`domain/offer.py`, `application/offers.py`)
  (FR-OUT-12, OUT-D12); the offer's wording and price are not authored here, the record keeps `terms_ref`, and nothing makes, sends or charges an offer
- [x] T038 Cost per active learner-month from the platform's cost exports through a port (`domain/cost.py`) (FR-OUT-13, OUT-D13, OUT-D18)
- [x] T040 [US8] The evidence package generator (`application/evidence_package.py`): capability, reliability and value, labelled, with its hash (FR-OUT-14, OUT-D14)
- [x] The stores and the codec: `adapters/memory.py`, `adapters/pg_outcomes.py` and `adapters/codec.py`, with the PostgreSQL store tests
  (`tests/integration/outcomes/test_postgres_store.py`, `test_postgres_store_edges.py`)
- [x] The owner-only guard scan (`tests/unit/outcomes/test_owner_only.py`): no production module constructs an `OwnerWord`, and the package and `analysis/` have no entry
  point, scheduler, messaging or network client
- [x] The deletion manifest's entry (`adapters/family.py`: `OutcomesPurgeTarget`, a `family.contracts.PurgeTarget` that purges only when the gate says `Deleted`) with its test
  (`tests/integration/outcomes/test_family_adapter.py`)
- [x] The mapping from `007`'s published types to this context's (`adapters/evaluation.py`: the release verdict, the capability report, the review rows and the critical
  failures) with its contract test (`tests/contract/outcomes/test_evaluation_mapping.py`)
- [x] The contract tests of what this context offers and asks: `HeldOutPort` (`tests/contract/outcomes/test_held_out_port_contract.py`), the lifecycle rows of `001`
  (`test_lifecycle_contract.py`, fixtures in `tests/fixtures/outcomes/lifecycle/`, six of them recorded with `001`'s real encoder) and the assembler's duties
- [x] The curated mutants of all six invariants (17, all killed by their own invariant's tests with `tools/run_mutants.py`) and the mutation scores of plan.md
- [x] The defects found against the neighbours' real code and by review, each with a test (the History entry OUT-2026-11-29 b): the colon in a child id, the version of an
  assessed word, the lock's completeness, the step of `001`'s plan, the end kinds

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `outcomes/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real learner data committed

## Phase 7: Convergence

*Convergence of 2026-12-02 (speckit-converge, constitution 1.2.0): what is not yet a task, found by reading spec.md, plan.md, invariants.md, acceptance-criteria.md and tasks.md against `src/socratic_ai_tutor/outcomes`, `tests/*/outcomes`, the neighbours' ports and `pyproject.toml`. Tasks marked `(owner)` are the owner's words and are not work for an agent.*

- [ ] T092 HIGH *(Re-based 2026-12-03: the lines are those a volunteer adult learner hears; the receptive and expressive instructions and the Korean instruction no longer exist (T102), so the lines that remain are the English instruction template and the neutral acknowledgements; read "learner" for "child" below.)* Give the assessment's spoken lines a verdict before any child hears them: `assessment_service.py` returns the neutral acknowledgement (`ACKS` in `domain/assessment.py`, "draft wording") and the receptive and expressive instructions as plain text with no `VerdictRef` and no port to `005`, while constitution I and `005` FR-SAF-5 say every utterance a child hears is guarded or pre-approved and OUT-Q11 says `005` pre-approves them (TUT-P1); add an `ApprovedLines` port (the line's `PreapprovedLine`, from `005`'s `SafeResponseSource` family or a catalogue of its own behind `PreapprovalService.preapprove` with the approval record of SAF-Q6), make the service refuse a line with no approved verdict (`assessment_lines_unapproved`, fail closed, as `assets_incomplete` does today), carry the verdict ref in the item's output for T032b, and test it with a fake that approves nothing, a fake that approves the four acknowledgements, and the Korean instruction's source in `AssessmentAssets` (`003`) per Constitution I, FR-OUT-4, OUT-Q11, `005` FR-SAF-5 (partial)
- [ ] T093 HIGH *(Re-based 2026-12-03: read "learner" for "child", and "reviewers" for "educators".)* Build this context's side of SC-OUT-7's data from `005`: `ExternalFacts.incidents` has no real source, and the only adapter (`adapters/evaluation.py` `critical_incidents`) counts the critical findings of educator reviews, not `005`'s incidents (missed escalation, an unsafe utterance heard by a child, personal information leaked); define with `005` (its task T096) a published, read-only incident reading by participant (an incident of a child, its category, whether it was a confirmed failure on review and not only a flag, no text), map it to `IncidentRow` in a new `adapters/safety.py`, keep the child-to-participant-key keying of `ports.md`, add the contract test, and make the snapshot refuse an incident that has no key per acceptance-criteria SC-OUT-7 ("incidents, `007` review, audits"), FR-OUT-9, FR-OUT-7, Constitution I (partial)
- [ ] T094 MEDIUM **Partly done (2026-12-03)**: `adapters/pg_held_out.py` (`PgHeldOut`, sync, in `001`'s start transaction, `FOR SHARE`, fails closed) with `tests/integration/outcomes/test_pg_held_out.py` (tests on PostgreSQL; hand mutants no-lock and cache killed); the job registration over `platform.scheduler` and the relay wiring are NOT done. Refresh the blockers of T041 and T043 and build what no longer waits: T041 ("blocked on `001`'s assembler and `009`'s transaction handle") waits on neither, `001`'s assembler is built (`tutoring/application/assembler.py` calls `HeldOutPort.held_out(child_id, tx)` with its own `StoreTx`), so write the PostgreSQL `HeldOutPort` over that handle, with `FOR SHARE` on the child's row and the contract tests of `tests/contract/outcomes/test_held_out_port_contract.py` run against it; T043 waits on `009`'s scheduler, which exists (PLT-D26 job scheduler: unblocks `008` T043), so register `DelayWindowJob.run_all` and `OfferService.expire_due` as jobs (functions only; nothing sends an offer, OUT-D24) and wire `ExposureConsumer` to the relay of `tutoring.lifecycle` in the composition, per FR-OUT-5, OUT-P1, OUT-D24, `009` PLT-D26, OUT-I4 (partial)
- [ ] T095 MEDIUM Record the owner's open decisions that no task carries, with the build's default (amended 2026-12-03): `(owner)` OUT-Q8 (deletion against frozen snapshots; blocks enrollment; default `purge_child` tombstones the learner id and keeps the key), OUT-Q11 (the lines a learner hears in an assessment, with `005` and `003`), OUT-Q14 (the pause on a critical safety failure, FR-OUT-9; T045 builds nothing until it is answered), OUT-Q6 (the owner's review date), OUT-Q1 (recruitment and incentives), OUT-Q4 and OUT-Q5 (reopened: the price and ceiling, the dates). T090 carries Q1 to Q5, Q9, Q10, Q12, Q13 and Q18 to Q20; OUT-Q7 is withdrawn; none is work for an agent per spec 4 (open questions), FR-OUT-9, FR-OUT-18 (missing)
- [ ] T096 MEDIUM Add `src/socratic_ai_tutor/outcomes`, its `analysis/` package and `tests/{unit,property,integration,contract}/outcomes` to `strict` in `[tool.socratic_ai_tutor.gate]`: `ruff` and `mypy` report no finding on any of them (checked 2026-12-02: 49 source files clean), so no record is needed and the gate does not hold them at zero per `009` PLT-D3, constitution Quality Gates (partial)
- [ ] T097 LOW Refresh the statements that the 2026-12-02 builds made stale (spec-first, one commit): the Done line "the curated mutants of all six invariants (17 ...)" (the patches of `tests/mutants/OUT-*` are 17 again after the class mutants were removed), and the plan's "a few of the others were killed after the run and were not measured again" (record the re-run), per `plan: As built and measurements`, `Constitution III` (partial)

## Phase 8: The redefinition of 2026-12-03 (code wave)

*OUT-2026-12-03 b: what the code, the data and the tests change for a pilot with volunteer adult learners, in the order of plan.md "As planned". Spec first and test first; the 17 curated mutants keep their ids and their count, and where a task says "re-made" the patch is rewritten against the changed code. **Nothing here contacts anyone or performs an owner-only transition** (OUT-D24, FR-OUT-18): these tasks change records, guards and state machines. The mechanical rename (`child_*` to learner names) is a later change of its own and these tasks assume it.*

- [ ] T101 [P] The domain vocabulary: `WordRef` and the word sets become `ClaimRef` and the item sets of claims (`words.py` to `claims.py`), the protocol content (`item_sets`: the pinned `InquiryRef`s, the assessed claims of A and B with their concealed terms as `003` published them, the inquiries of C; `questions_per_claim`; the declared age band in place of the age in months; the relative schedule in place of the Korean calendar and the Seollal blackout days; no price endpoint; the target monthly price unset), `enrollment.py` (the learner's own consent; assent only for a minor), the draft protocol (`draft_protocol.py`, a draft that cannot be locked: no price, no dates, empty sets), the lock's problem codes (OUT-D28: `item_sets_invalid`, a claim with no specific concealed term, no `choice` question per claim, no target monthly price); the evidence of OUT-I1 and OUT-I3 re-run (FR-OUT-2, FR-OUT-5, OUT-D28, OUT-D33)
- [ ] T102 [US3] The assessment: `choice` and `explain` items (`003`'s `AssessmentQuestion`: stem, options, rubric, concealed terms) in `assessment.py` in place of receptive pictures and expressive descriptions, `Response.score` in [0, 1] (0 or 1 for `choice`, the share of rubric elements found for `explain`), the leak check of the stems (`stem_leaks`; the options of a `choice` question may state the claim), `assessment_service.py` over `AssessmentPort.assessment_questions(refs)` of `003` with the protocol's pinned `InquiryRef`s and its refusals (`assets_incomplete`, `assets_version_mismatch`, `assets_wrong_set`, `lesson_questions_in_assessment`), the acknowledgements unchanged; the evidence of OUT-I2 re-run, `OUT-I2/mu-1` to `mu-3` re-made (FR-OUT-4, OUT-I2, OUT-D2, OUT-D21, OUT-D29)
- [ ] T103 [US4] Exposure and confinement of claims: `exposure.py`, `held_out.py`, `window_job.py`, the lifecycle consumer reading `SessionStarted@v2`, `SessionPaused@v2`, `SessionResumed@v2` and `SessionClosed@v2` (a `@v1` row is `unknown_schema`) and its fixtures recorded again with `001`'s encoder for inquiry sessions (`tests/fixtures/outcomes/lifecycle/`), `HeldOutPort` and `PgHeldOut` over `ClaimRef`s, the assembler contract tests (`tests/contract/outcomes`); the evidence of OUT-I4 and OUT-P1 re-run, `OUT-I4/mu-1` to `mu-3` and `OUT-P1/mu-1` to `mu-3` re-made (FR-OUT-5, OUT-I4, OUT-P1, OUT-D22)
- [ ] T104 [US5] The metrics and the criteria: the snapshot rows (`assessments` with `format`, `claim` and `score`; `lessons` without `child_initiated` and `guardian_help`, with `independent`, `unverified`, `supported` and `explained`, and the end kind `learner_stopped`; `surveys` without `prices`), `metrics.py` (SC-OUT-4 on `choice` questions, SC-OUT-4b on `explain` questions, SC-OUT-10 independent articulation; `SC-OUT-5b`, `SC-OUT-11` and `SC-OUT-11b` removed), `RULE_ENDPOINTS` with seven primary shares, the dashboard, the decision rule's tests, the draft's endpoints typed again from [acceptance-criteria.md](./acceptance-criteria.md) (`test_draft_protocol.py`) (FR-OUT-7, OUT-D18, OUT-D28)
- [ ] T105 The surveys and the offer: the price questions removed from the instruments and the interview guide made for learners (`survey.py`, `surveys.py`), `offer.py` and `offers.py` dormant (kept, nothing reads them, the owner-only scan still passes), the evidence package's labels and its text (`evidence_package.py`); no learner-facing wording is written here (FR-OUT-6, FR-OUT-14, OUT-D12, OUT-D14, OUT-D20)
- [ ] T106 [US5] The pinned analysis: question scores as exact fractions in [0, 1], the per-learner gain difference on `choice` questions as the primary estimand and on `explain` questions as the secondary, the sensitivity analyses over learners; the digest of `analysis/` changes and a decision names the digest it was computed with; the evidence of OUT-I5 re-run (the three curated mutants are unchanged in meaning) (FR-OUT-8, OUT-I5, OUT-D4, OUT-D15)
- [ ] T107 The neighbours' ports: `AssessmentPort.assessment_questions(refs)` and `CurriculumPort.inquiries` and `claim_terms` of `003` (OUT-Q13), a `RubricMatcher` over the shared kernel's matcher (`shared.lexicon`) with `001`'s reading of the band in place of `ExpressiveMatcher`, the learner gate reader of `004`, the lifecycle ports (`@v2`, the reason `LearnerStopped`); the fakes of `tests/integration/outcomes/fakes.py` and the contract tests of `tests/contract/outcomes` updated ([contracts/ports.md](./contracts/ports.md))
- [ ] T108 The curated mutants: the nine patches of OUT-I2, OUT-I4 and OUT-P1 re-made against the re-made code and killed by `tools/run_mutants.py`; the eight of OUT-I1, OUT-I3 and OUT-I5 re-checked with `git apply --check` and killed (OUT-I1 to OUT-I5, OUT-P1)
- [ ] T109 The gate for the redefinition: mutation testing on `outcomes/domain` and `outcomes/application` with `mutmut` (≥ 90 % and ≥ 80 %), `python3 tools/check_invariants.py --code --only OUT`, and the figures recorded in plan.md "As built and measurements" (OUT-I1 to OUT-I5, OUT-P1)
