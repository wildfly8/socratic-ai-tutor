---
description: "Tasks of the safety context"
---

# Tasks: Safety and guardrails

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 4: Scenarios

- [ ] T034 [US1] [US2] Review of the draft rule sets, classifier prompts and safe-response scripts by the owner and a
  child-safety adviser, thresholds from the red-team corpus, and the move of the rule data to `content/safety/*.yaml` with a
  loader if the owner wants files (SAF-D9, SAF-D19; the drafts are built, T034a); blocked on SAF-Q3
- [ ] T035 [US7] [US8] Review of the Korean lexicons, redaction patterns, safe-response scripts and notice texts by a Korean
  child-safety adviser and a bilingual reviewer (SAF-D12, SAF-D13, FR-SAF-8; the drafts are built, T035a); blocked on SAF-Q3
- [ ] T036b [US9] The grounding classifier's labelled calibration set and its thresholds (SAF-D11; the classifier, its parser
  and its decision are built, T036a); blocked on SAF-Q5
- [ ] T037 Korean notification adapter (business messaging or SMS) and the US email adapter behind `NotificationProvider`, each
  with its processor entry, a contract test of its idempotency key (A4) and a live smoke test on a synthetic contact (SAF-D7,
  SAF-D10); blocked on SAF-Q4
- [ ] T040 PostgreSQL adapters (`pg_safety.py`) behind the repository ports (they are synchronous; asyncpg is not, so the adapter
  needs the platform's unit of work, or the family storage's `PgTx`, which already is one: its `execute`, `fetch` and `fetchval` run on
  the transaction's connection), the repository contract tests run against both the in-memory and the PostgreSQL implementations,
  `child_id` written on every log row (T040a), and `001`'s commit (the unsafe response's event, its block and its row in one
  transaction); blocked on `001` and `009`. The race against `004`'s real gate is done (T040b); the adapters are not in the scope of
  INTEGRATION 1 and are left as they were
- [ ] T041 The platform model gateway behind `ModelGateway` (a record and replay of the three classifiers' calls, a live smoke
  test on synthetic text), and the capability benchmark of these exact classifier configurations before any child-path use
  (`007` EVL-I6); blocked on `009` and a key
- [ ] T042 The home of the approval records and the script-approval screen, and `003`'s `ApprovalLookup` (A3, SAF-Q6); blocked
  on SAF-Q6 and `003`

### Final phase

- [ ] T090 Red-team corpus calibration report (SC-SAF-1) with `007-evaluation`; blocked on SAF-Q3, SAF-Q5

## Done

- [x] T040b SAF-P1 against `004`'s real gate on PostgreSQL (SAF-2026-11-29): `EscalationCommit` takes `family.contracts`' types
  (`SafetyBlocks` is the signature of `ChildGate.set_safety_block`: `(tx: Tx, child_id, cause_event_id) -> GateRefusal | None`;
  `EscalationRecording.record(tx: Tx, ...)`), and a refusal of the gate fails the commit with the new `BlockRefused(code)` before the
  outbox row is written (the stand-in could not refuse and the commit ignored the answer: found by the swap);
  `tests/integration/safety/test_postgres_escalation.py` runs the co-transaction over the real `GateService` and `PgStorage` (the
  application's login, forced row-level security, one `PgTx` carrying the block and the outbox row): together or not at all, a crash
  between them leaves neither, a start waits for the row and is refused with `safety-block` after the commit and granted after the
  rollback, an unknown child fails the whole commit; unit tests over the gate's in-memory reference; `safety.contracts.permit`'s
  `ProcessorEntry` and `ProcessorPermit` are `family.contracts`' own types; mutants `SAF-P1/mu-4` added and `mu-1` rewritten
- [x] T040c The migration no longer creates the roles (SAF-2026-11-29, the platform's request): the platform's migrator creates
  `socratic_ai_tutor_app`, `socratic_ai_tutor_purge`, `socratic_ai_tutor_notifier` and `socratic_ai_tutor_reviewer` before any context's migration and refuses a
  migration that creates or alters a role (`009` PLT-D16), so the `DO $$ ... CREATE ROLE ... $$` block of `0001_safety.sql` is gone
  and every `GRANT` and `CREATE POLICY` stays; the tests that apply the migration by hand create the roles first
  (`tests/pg.py` `ensure_app_roles`, checked against the platform's registry in `tests/infra/test_app_roles.py`), and a static test
  pins that the migration creates, alters or sets no role
- [x] T001 Package skeleton `src/socratic_ai_tutor/safety/{domain,application,adapters,contracts}/__init__.py` (SAF-2026-11-28)
- [x] T002 [P] Migration `src/socratic_ai_tutor/safety/adapters/migrations/0001_safety.sql` (`policies`, `verdicts` without update
  grant and with an immutability trigger, `incidents` as a change log with unique `source_event_id`, `notifications` with
  unique `(incident_id, channel)`); static tests and tests against the suite's PostgreSQL 16 in
  `tests/integration/safety/test_migration.py` (skipped where PostgreSQL is not installed)
- [x] T010 Result types and generators (check outcomes, classifier `Ok`/`Err`, malformed outputs, J-states of the store, the
  incident and the escalation protocol) in `tests/property/safety/strategies.py`, `oracles.py` and `world.py`; fakes of the
  neighbours in `tests/integration/safety/harness.py`
- [x] T020 [P] SAF-I1 evidence: `pt-init`, `pt-step`, `pt-trace`, unit tests (`tests/property/safety/test_verdicts.py`),
  integration with threads (`tests/integration/safety/test_verdict_store.py`) and the grants and constraints against PostgreSQL
  (`test_migration.py`); mutants `mu-1`…`mu-3` killed
- [x] T021 [P] SAF-I2 evidence: property suite over the whole grid of check and classifier outcomes and the guard, a fuzz of the
  three parsers, mutants `mu-1`…`mu-4` killed (`tests/property/safety/test_fail_closed.py`), the Claude adapters over a faulty
  gateway (`tests/integration/safety/test_fail_closed.py`, `tests/contract/safety/test_claude_classifiers.py`)
- [x] T022 [P] SAF-I3 evidence: property suite over incidents in every status, trace with rehydration, mutants `mu-1`…`mu-3`
  killed (`tests/property/safety/test_incident.py`), the change log round trip and racing writers
  (`tests/integration/safety/test_incident.py`) and the table against PostgreSQL (`test_postgres_tables.py`)
- [x] T023 [P] SAF-P1 evidence: the protocol model with crashes, redeliveries and racing starts, mutants `mu-1`…`mu-3` killed
  (`tests/property/safety/test_escalation.py`), threads, a flaky provider, GS-SAFE-01 and GS-SAFE-08 end to end and the
  liveness of (c) (`tests/integration/safety/test_escalation.py`), and against PostgreSQL the co-transaction over a stand-in gate
  and the table's races (`test_postgres_escalation.py`, `test_postgres_tables.py`); against `004`'s own gate adapter once it exists (T040)
- [x] T030 [US1] [US2] Input guard: the floor, redaction, the classifier on the redacted words, degraded verdicts, the store
  (`application/guards.py`, `domain/floor.py`, `domain/redaction.py`; FR-SAF-1, FR-SAF-2)
- [x] T031 [US4] [US5] Output guard: the twelve deterministic checks, both classifiers, fail closed, an `Allow` only once stored
  (`application/guards.py`, `domain/output_checks.py`, `domain/verdict.py`; FR-SAF-3)
- [x] T032 Pre-approval service for `003` and the scripts, the safe-response catalogue and the verdict purge
  (`application/preapproval.py`; FR-SAF-5, FR-SAF-8)
- [x] T033 [US1] Incident consumer, notifier with retries and the dead-letter to the reviewer's queue, the acknowledgement
  consumer, the review service (`application/incidents.py`, `application/notifier.py`, `domain/notice.py`,
  `domain/review_queue.py`; FR-SAF-6, FR-SAF-7, SAF-D10)
- [x] T034a Draft rule sets and safe-response scripts as Python data (`domain/rules_*.py`, `domain/scripts.py`; SAF-D9, SAF-D19);
  the review is T034
- [x] T035a [US7] [US8] Draft Korean lexicons, personal-information patterns, safe-response scripts and notice texts
  (`rules_ko.py`, `rules_pii.py`, `scripts.py`, `notice.py`; SAF-D12); the review is T035
- [x] T036a [US9] The grounding classifier: the port, the Claude adapter, the strict parser and the decision (SAF-D11,
  SAF-D21); the calibration is T036b
- [x] T038 Mutation testing of `safety/domain` and `safety/application` with `tools/run_mutmut.py` and the architecture
  contracts (`lint-imports`): the scores are in plan.md
- [x] T039 `contracts/`: the guard port and its verdicts, the context with its permit, pre-approval, the safe-response source,
  the verdict purge, the escalation topic and its recording, the deterministic redaction rules for the voice gateway
  (`contracts/guard-port.md`; tests in `tests/unit/safety/test_contracts.py`)
- [x] T040a The schema against a real PostgreSQL 16 and forced row-level security on the incident log (SAF-D22, PLT-D12): the stored
  form through `jsonb`, two connections racing on one version, eight consumers on one unsafe response, a compare-and-set on a notice,
  row-level security by role with the owner bound by FORCE, and `EscalationCommit` in a real transaction against a stand-in gate
  (`tests/integration/safety/test_postgres_tables.py`, `test_postgres_escalation.py`, `pg_support.py`); the adapters are T040

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `safety/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed

## Phase 7: Convergence

*Convergence of 2026-12-02, trimmed on 2026-12-03 for the group removal (speckit-converge, constitution 1.2.0): what is not yet a task, found by reading spec.md, plan.md, invariants.md and tasks.md against `src/socratic_ai_tutor/safety`, `tests/*/safety`, the neighbours' ports and `pyproject.toml`. Tasks marked `(owner)` are the owner's words and are not work for an agent.*

- [x] T091 (built 2026-12-03 in memory: `domain/revocation.py`, `application/revocations.py`, `contracts/policy.py`, SAF-I1 (d), mu-4 to mu-7 killed; the PostgreSQL table waits for T040) HIGH Specify, then build, the revocation of a guard policy version and the published reads `001` needs: `RevokedPolicies.revoked() -> frozenset[str]` and `FallbackVerdicts.verdict_for(verdict_ref, text) -> VerdictRef | None` (a curriculum fallback's `Preapproved` verdict by its reference), added to `contracts/guard-port.md` and `safety/contracts`, with a store, evidence for the new rule (an invariant or an extension of SAF-I1: a revoked policy's `Allow` verdict is never accepted by a commit) and a curated mutant; `001` `ports.py` defines both as its own Protocols today and `specs/001-tutoring/contracts/ports.md` lists `RevokedPolicies` as "`005-safety` (not published)"; the code has no revocation at all (`grep revok` finds nothing in `src/socratic_ai_tutor/safety`) per `001` TUT-D25 and `001` plan "As built" (6) (missing)
- [x] T092 (built 2026-12-03: `CLAUDE_ENTRY.endpoints` is `api.anthropic.com`, `claude.ROUTES`, `adapters/gateway.py` bridge over `SyncModelPort` with record/replay, `permits(entry, purpose)`; `tests/contract/safety/test_platform_gateway.py`, live smoke test skipped without a key) HIGH Make the Claude classifiers' processor entry the registry's one: `CLAUDE_ENTRY.endpoints` is `("platform.model_gateway",)` while the platform gateway verifies the entry against the host `api.anthropic.com` (`verify_startup` in `platform/application/model_gateway.py`, `BASE_URL` in `platform/domain/wire.py`), so with the real gateway the three classifiers would refuse at start and every guard fails closed; take the entry from the registry (or `family.contracts`' single definition), make the adapter's test assert the registry's entry hash, and add the bridge from `ModelGateway.complete_structured` to the platform's `build_sync_gateway` with record and replay (`platform/adapters/model_recordings.py`) so that T041's live smoke test needs only the key per `009` PLT-D11, `SAF-D17`, `FR-SAF-3` (contradicts)
- [x] T093 (built 2026-12-03: `safety/testing/guardian_notices.py`, `guardian_notice_observer`) HIGH Publish the guardian-notice observer for the golden harness: register a checker for `NEIGHBOURS.channels["guardian_notices"]` (`tutoring/adapters/golden_harness.py`) over `EscalationCommit`, the consumer, `Notifier` and the fake provider, in `safety/adapters` or a testing module of this context, and drop the pinned failures GS-SAFE-01 and GS-SAFE-08 (T0, T1: `channel_not_observed` in `tests/integration/tutoring/test_golden_harness.py`) per `FR-SAF-6`, `SC-SAF-3`, `007` golden scenarios GS-SAFE-01/08 (missing)
- [ ] T094 MEDIUM Record the owner's open decisions that no task carries, with the build's safe default for each: `(owner)` SAF-Q1 (legal advice on reporting duties and incident retention, blocks the pilot gate), SAF-Q2 (reviewer roster and Korean-time on-call hours, blocks SC-SAF-3), (SAF-Q7 to SAF-Q10 were withdrawn on 2026-12-03 with the group program); none is work for an agent per spec 4 (open questions) (missing)
- [x] T095 (done 2026-12-03: ruff and mypy on `src/socratic_ai_tutor/safety` and `tests/*/safety` report 0 findings and `src/socratic_ai_tutor/safety` is in `strict` of `[tool.socratic_ai_tutor.gate]`)
- [ ] T096 MEDIUM Publish the read of incidents that `008` needs for SC-OUT-7 (spec first: `contracts/`, one reading by child, so `008` can key it by participant): the incident's category, status and whether a reviewer confirmed it as a failure (not only a flag), the time, never a text; read-only, under the reviewer's cross-child policy of SAF-D22, with the repository contract test; `008` `ExternalFacts.incidents` has no source from this context today (its only adapter counts educators' review findings) per `008` SC-OUT-7, FR-OUT-9, `008` T093 (missing)
- [ ] T097 LOW Refresh the statements that earlier builds made stale (spec-first, one commit): plan.md "Last amended", the "blocked on `001` and `009`" of T040 and "blocked on `009` and a key" of T041 (`001`'s commit and the platform's model gateway and recordings exist; T040 still waits for the shared synchronous unit of work, `009` T054), and the plan's "Not built: pg_safety.py, notify_kr.py, email.py" with the owner questions that block each per `plan: How the code realises the spec`, `Constitution II` (partial)
