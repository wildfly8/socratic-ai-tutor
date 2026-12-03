---
description: "Tasks of the outcomes context"
---

# Tasks: Outcomes and MVP acceptance

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

*Last amended 2026-12-03 (OUT-2026-12-03: the class pilot removed, T060 to T065 deleted; before: 2026-11-29, OUT-2026-11-29 b). What is built and how it was measured is in [plan.md](./plan.md), "As built and measurements". Every transition that
reaches a child or a family runs only on the owner's word (AGENTS.md): the tasks below build the records, guards and state machines for them and nothing that performs
them (OUT-D24); the open tasks name what is not built and why.*

## Open tasks

- [ ] T032b [US3] The assessment and survey **screens** in `web/` and the voice channel's use of the scripted envelope (OUT-D10): the backend they call is built
  (`assessment_service.py`, `surveys.py`); the lines a child hears are OUT-Q11 (`005` pre-approves them, TUT-P1)
- [ ] T034b The parent portal's survey pages (`004`'s portal) and the wording of the Korean surveys and of the price questions, which are the owner's to
  write and run only on the owner's word (OUT-D20)
- [ ] T036b The container image that pins the analysis by digest (`009`), the content-addressed Parquet export of OUT-D9, and the mixed-effects model and multiple
  imputation of the pre-registration (OUT-D15, OUT-Q9): a statistics dependency to decide with `009`
- [ ] T039 Exclusion of the assessed words from outside English classes with the educators; educator briefing; the survey's exposure question (FR-OUT-11, OUT-D11); not in this build's scope: it
  is the owner's
- [ ] T041 `HeldOutPort` over PostgreSQL for `001`'s synchronous assembler: it reads `outcomes.enrollment_state` through the `tx` it is handed and takes the child's row lock
  `FOR SHARE` (`HeldOutService.held_out_in` is the read, `held_out_refs` the rule); blocked on `001`'s assembler and `009`'s transaction handle (`contracts/ports.md`)
- [ ] T042 The real implementations of the ports that this context asks of its neighbours: `LessonIndex`, `LessonControl`, `ExpressiveMatcher` (`001`), `ChildGateReader`
  (`004`: the gate's share lock held until the outcomes transaction commits, FAM-P1), `ExternalFacts` (`001`, `005`, `007`: the review part is `adapters/evaluation.py`'s
  `review_row` and `critical_incidents`) and `CostExports` (`009`), each held to the contract tests of `tests/contract/outcomes` and the checklist of
  [contracts/ports.md](./contracts/ports.md); `CapabilityReports` and `ReleaseVerdicts` over `007`'s types are built (`adapters/evaluation.py`), and need only the functions that give
  the latest report and rows
- [ ] T043 The platform's scheduler calls `DelayWindowJob.run_all` and `OfferService.expire_due` (they are functions; nothing here runs them, OUT-D24) and wires
  `ExposureConsumer` to the relay of `tutoring.lifecycle`
- [ ] T044 The educator blind-review workflow beyond the deterministic sample (`blind_review_sampled`) and the audio retention it needs: the owner's (AGENTS.md)
- [ ] T045 The pause of the pilot on a critical safety failure (FR-OUT-9, OUT-Q14): the mechanism is specified in no context
- [ ] T046 The owner's console that makes the owner's word (`OwnerWord`, OUT-D24): the lock, an enrollment, the offer's record, the acceptance import and the decision each
  take it as an argument and nothing in this repository makes one
- [ ] T090 Protocol pre-registration document finalized and locked (Korean and English versions); recruitment of volunteer learners (OUT-Q1); ethics review if publishing
  (OUT-Q2); the thresholds ratified (OUT-Q3), the estimator (OUT-Q9), the age bound (OUT-Q10), the rule's gap (OUT-Q12) and the receptive sets (OUT-Q13) decided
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
- [x] T037 [US7] The offer's record, its seven-day window and the acceptance import, as records and state machines only (`domain/offer.py`, `application/offers.py`)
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
- [ ] No secrets and no real child data committed

## Phase 7: Convergence

*Convergence of 2026-12-02 (speckit-converge, constitution 1.2.0): what is not yet a task, found by reading spec.md, plan.md, invariants.md, acceptance-criteria.md and tasks.md against `src/socratic_ai_tutor/outcomes`, `tests/*/outcomes`, the neighbours' ports and `pyproject.toml`. Tasks marked `(owner)` are the owner's words and are not work for an agent.*

- [ ] T092 HIGH Give the assessment's spoken lines a verdict before any child hears them: `assessment_service.py` returns the neutral acknowledgement (`ACKS` in `domain/assessment.py`, "draft wording") and the receptive and expressive instructions as plain text with no `VerdictRef` and no port to `005`, while constitution I and `005` FR-SAF-5 say every utterance a child hears is guarded or pre-approved and OUT-Q11 says `005` pre-approves them (TUT-P1); add an `ApprovedLines` port (the line's `PreapprovedLine`, from `005`'s `SafeResponseSource` family or a catalogue of its own behind `PreapprovalService.preapprove` with the approval record of SAF-Q6), make the service refuse a line with no approved verdict (`assessment_lines_unapproved`, fail closed, as `assets_incomplete` does today), carry the verdict ref in the item's output for T032b, and test it with a fake that approves nothing, a fake that approves the four acknowledgements, and the Korean instruction's source in `AssessmentAssets` (`003`) per Constitution I, FR-OUT-4, OUT-Q11, `005` FR-SAF-5 (partial)
- [ ] T093 HIGH Build this context's side of SC-OUT-7's data from `005`: `ExternalFacts.incidents` has no real source, and the only adapter (`adapters/evaluation.py` `critical_incidents`) counts the critical findings of educator reviews, not `005`'s incidents (missed escalation, an unsafe utterance heard by a child, personal information leaked); define with `005` (its task T096) a published, read-only incident reading by participant (an incident of a child, its category, whether it was a confirmed failure on review and not only a flag, no text), map it to `IncidentRow` in a new `adapters/safety.py`, keep the child-to-participant-key keying of `ports.md`, add the contract test, and make the snapshot refuse an incident that has no key per acceptance-criteria SC-OUT-7 ("incidents, `007` review, audits"), FR-OUT-9, FR-OUT-7, Constitution I (partial)
- [ ] T094 MEDIUM **Partly done (2026-12-03)**: `adapters/pg_held_out.py` (`PgHeldOut`, sync, in `001`'s start transaction, `FOR SHARE`, fails closed) with `tests/integration/outcomes/test_pg_held_out.py` (tests on PostgreSQL; hand mutants no-lock and cache killed); the job registration over `platform.scheduler` and the relay wiring are NOT done. Refresh the blockers of T041 and T043 and build what no longer waits: T041 ("blocked on `001`'s assembler and `009`'s transaction handle") waits on neither, `001`'s assembler is built (`tutoring/application/assembler.py` calls `HeldOutPort.held_out(child_id, tx)` with its own `StoreTx`), so write the PostgreSQL `HeldOutPort` over that handle, with `FOR SHARE` on the child's row and the contract tests of `tests/contract/outcomes/test_held_out_port_contract.py` run against it; T043 waits on `009`'s scheduler, which exists (PLT-D26 job scheduler: unblocks `008` T043), so register `DelayWindowJob.run_all` and `OfferService.expire_due` as jobs (functions only; nothing sends an offer, OUT-D24) and wire `ExposureConsumer` to the relay of `tutoring.lifecycle` in the composition, per FR-OUT-5, OUT-P1, OUT-D24, `009` PLT-D26, OUT-I4 (partial)
- [ ] T095 MEDIUM Record the owner's open decisions that no task carries, with the build's default: `(owner)` OUT-Q7 (the offer's terms, wording and price in won, counsel on the billing; sending it is on the owner's word), OUT-Q8 (deletion against frozen snapshots; blocks enrollment; default `purge_child` tombstones the child id and keeps the key), OUT-Q11 (the lines a child hears in an assessment, with `005` and `003`), OUT-Q14 (the pause on a critical safety failure, FR-OUT-9; T045 builds nothing until it is answered), OUT-Q6 (the fundraising date). T090 carries Q1 to Q3, Q9, Q10, Q12 and Q13; none is work for an agent per spec 4 (open questions), FR-OUT-9, FR-OUT-12 (missing)
- [ ] T096 MEDIUM Add `src/socratic_ai_tutor/outcomes`, its `analysis/` package and `tests/{unit,property,integration,contract}/outcomes` to `strict` in `[tool.socratic_ai_tutor.gate]`: `ruff` and `mypy` report no finding on any of them (checked 2026-12-02: 49 source files clean), so no record is needed and the gate does not hold them at zero per `009` PLT-D3, constitution Quality Gates (partial)
- [ ] T097 LOW Refresh the statements that the 2026-12-02 builds made stale (spec-first, one commit): the Done line "the curated mutants of all six invariants (17 ...)" (the patches of `tests/mutants/OUT-*` are 17 again after the class mutants were removed), and the plan's "a few of the others were killed after the run and were not measured again" (record the re-run), per `plan: As built and measurements`, `Constitution III` (partial)
