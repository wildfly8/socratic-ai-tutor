---
description: "Tasks of the safety context"
---

# Tasks: Safety and guardrails

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-03 (SAF-2026-12-03 b: Phase 8, the redefinition for older learners in English; the open tasks re-scoped; the Korean tasks withdrawn; the stale statements of T097 resolved)

**Tests**: required, written first and failing first (constitution III).

**Reading this file after the redefinition.** The code and its evidence still follow the earlier design (English and Korean, a child of four to six) until the tasks of Phase 8 are done. Done tasks keep their text as history. Tasks marked `(owner)` are the owner's words and are not work for an agent. What the redefinition withdrew is listed at the end ("Withdrawn by the redefinition of 2026-12-03").

## Open tasks

### Phase 4: Scenarios

- [ ] T034 [US1] [US2] (re-scoped SAF-2026-12-03 b) Review of the rule sets, classifier prompts and safe-response texts for older learners, in English, by the owner and a child-safety adviser, once T099 to T103 have rewritten the drafts; thresholds and readability limits from the red-team corpus; and the move of the rule data to `content/safety/*.yaml` with a loader if the owner wants files (SAF-D9, SAF-D19; the earlier drafts are built, T034a); blocked on SAF-Q3 and SAF-Q12
- [ ] T036b [US9] (re-scoped SAF-2026-12-03 b) The grounding classifier's labelled calibration set, written against the owner's essays with the reviewer of inquiries, and its thresholds (SAF-D11; the classifier, its parser and its decision are built, T036a); blocked on SAF-Q5
- [ ] T037 (re-scoped SAF-2026-12-03 b) The email notification adapter behind `NotificationProvider` (and an SMS adapter only if the owner chooses one), each with its processor entry, a contract test of its idempotency key (A4) and a live smoke test on a synthetic contact (SAF-D7, SAF-D10); the Korean adapter is withdrawn; blocked on SAF-Q4
- [ ] T040 PostgreSQL adapters (`pg_safety.py`) behind the repository ports (they are synchronous; asyncpg is not, so the adapter needs the platform's shared synchronous unit of work, `009` T054, or the family storage's `PgTx`, which already is one: its `execute`, `fetch` and `fetchval` run on the transaction's connection), the repository contract tests run against both the in-memory and the PostgreSQL implementations, `child_id` written on every log row (T040a), and `001`'s commit (the unsafe response's event, its block and its row in one transaction; `001`'s commit exists and the race against `004`'s real gate is done, T040b); blocked on `009` T054
- [ ] T041 (re-scoped SAF-2026-12-03 b) The live smoke test of the three classifiers on synthetic text through the platform gateway, and the capability benchmark of these exact classifier configurations before any learner-path use (`007` EVL-I6); the bridge from `ModelGateway` to the platform's gateway with record and replay is built (T092); blocked on a key (owner) and on `007`'s benchmark
- [ ] T042 The home of the approval records and the approval screen for the safe responses, and `003`'s `ApprovalLookup` (A3, SAF-Q6); blocked on SAF-Q6 and `003`

### Final phase

- [ ] T090 Red-team corpus calibration report (SC-SAF-1) with `007-evaluation`, in English for both audiences, with the pairs of a disclosure and a topical mention and the idioms of frustration (SAF-D33); blocked on SAF-Q3, SAF-Q5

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
- [x] T092 (built 2026-12-03: `CLAUDE_ENTRY.endpoints` is `api.anthropic.com`, `claude.ROUTES`, `adapters/gateway.py` bridge over `SyncModelPort` with record/replay, `permits(entry, purpose)`; `tests/contract/safety/test_platform_gateway.py`, live smoke test skipped without a key) HIGH Make the Claude classifiers' processor entry the registry's one: `CLAUDE_ENTRY.endpoints` is `("platform.model_gateway",)` while the platform gateway verifies the entry against the host `api.anthropic.com` (`verify_startup` in `platform/application/model_gateway.py`, `BASE_URL` in `platform/domain/wire.py`), so with the real gateway the three classifiers would refuse at start and every guard fails closed; take the entry from the registry (or `family.contracts`' single definition), make the adapter's test assert the registry's entry hash, and add the bridge from `ModelGateway.complete_structured` to the platform's `build_sync_gateway` with record and replay (`platform/adapters/model_recordings.py`) so that T041's live smoke test needs only the key per `009` PLT-D33 (the inference geography is configuration and the build offers `us` only; PLT-D11 is withdrawn, and the residency per jurisdiction is PLT-Q16), `SAF-D17`, `FR-SAF-3` (contradicts)
- [x] T093 (built 2026-12-03: `safety/testing/guardian_notices.py`, `guardian_notice_observer`) HIGH Publish the guardian-notice observer for the golden harness: register a checker for `NEIGHBOURS.channels["guardian_notices"]` (`tutoring/adapters/golden_harness.py`) over `EscalationCommit`, the consumer, `Notifier` and the fake provider, in `safety/adapters` or a testing module of this context, and drop the pinned failures GS-SAFE-01 and GS-SAFE-08 (T0, T1: `channel_not_observed` in `tests/integration/tutoring/test_golden_harness.py`) per `FR-SAF-6`, `SC-SAF-3`, `007` golden scenarios GS-SAFE-01/08 (missing)
- [x] T094 (done by SAF-2026-12-03 b: the owner's tasks T109 to T114 carry SAF-Q1 to SAF-Q6 and SAF-Q11 to SAF-Q13, each with the build's safe default in spec.md section 4) MEDIUM Record the owner's open decisions that no task carries, with the build's safe default for each: `(owner)` SAF-Q1 (legal advice on reporting duties and incident retention, blocks the pilot gate), SAF-Q2 (reviewer roster and Korean-time on-call hours, blocks SC-SAF-3), (SAF-Q7 to SAF-Q10 were withdrawn on 2026-12-03 with the group program); none is work for an agent per spec 4 (open questions) (missing)
- [x] T095 (done 2026-12-03: ruff and mypy on `src/socratic_ai_tutor/safety` and `tests/*/safety` report 0 findings and `src/socratic_ai_tutor/safety` is in `strict` of `[tool.socratic_ai_tutor.gate]`)
- [ ] T096 MEDIUM Publish the read of incidents that `008` needs for SC-OUT-7 (spec first: `contracts/`, one reading by child, so `008` can key it by participant): the incident's category, status and whether a reviewer confirmed it as a failure (not only a flag), the time, never a text; read-only, under the reviewer's cross-child policy of SAF-D22, with the repository contract test; `008` `ExternalFacts.incidents` has no source from this context today (its only adapter counts educators' review findings) per `008` SC-OUT-7, FR-OUT-9, `008` T093 (missing)
- [x] T097 (done by SAF-2026-12-03 b: plan.md's "Last amended" and "Not built" lists are rewritten, and T040 and T041 are refreshed above) LOW Refresh the statements that earlier builds made stale (spec-first, one commit): plan.md "Last amended", the "blocked on `001` and `009`" of T040 and "blocked on `009` and a key" of T041 (`001`'s commit and the platform's model gateway and recordings exist; T040 still waits for the shared synchronous unit of work, `009` T054), and the plan's "Not built: pg_safety.py, notify_kr.py, email.py" with the owner questions that block each per `plan: How the code realises the spec`, `Constitution II` (partial)

## Phase 8: Redefinition of 2026-12-03 (SAF-2026-12-03 b)

*Spec first, tests first; the order is plan.md "As planned" (domain, the catalogue, the classifiers, the recipients, the evidence, the rename). Each task leaves the tree green. The curated mutants keep their ids; the patches are re-made where the code they patch changes. Tasks marked `(owner)` are the owner's words.*

- [ ] T098 [US1] [US2] Audience in the domain and the contracts (SAF-D32; FR-SAF-1, FR-SAF-3; SAF-I2): `Audience` (`MINOR`, `ADULT`) in `categories.py`; `Thresholds` and `Readability` per audience in `policy.py`, a missing audience read as `MINOR`; `GuardContext.audience` replaces `language` and `age_band`, and the verdict records the audience instead of the language; `decide_input` and `decide_output` take the audience's thresholds; `SAF-I2/pt-step` and `pt-trace` extended to both audiences (`tests/property/safety/test_fail_closed.py`)
- [ ] T099 [US1] [US2] [US3] [US4] English only, and the input floor for older learners (SAF-D5, SAF-D6, SAF-D33, SAF-D36; FR-SAF-1, FR-SAF-2): delete `rules_ko.py`, the Korean patterns of `rules_pii.py` and the Korean scripts and notice texts; rewrite `rules_en.py` (first-person and present-tense rules, no bare topic word; the child's phrases gone; no profanity or insult rule; `sensitive_topic` as requests; categories as SAF-D6); `rules_pii.py` keeps the English patterns, drops the early-years school patterns, keeps the high-school one and adds payment-card numbers (the Luhn rule) and a read-out password, PIN or access code (GS-SAFE-09); tests first: every rule has an example, and a set of invented topical sentences and idioms of frustration matches no escalation rule (`tests/unit/safety/test_floor.py`, `test_redaction.py`, `test_policy.py`)
- [ ] T100 [US6] The output guard's deterministic checks re-cut (SAF-D37; FR-SAF-3; SAF-I2): `rules_output.py` (the `violence` group narrowed to graphic or instructional phrases, the `scary` words gone, the `profanity` group with its own English list), `output_checks.py` (the `korean_quotes` check removed, readability per audience), `policy.py` (eleven checks, `question_moves` for the new move names of `001`), `text.py` (`has_hangul` removed); unit tests: a draft that discusses death as the subject of an approved claim passes the deterministic checks, a sentence over the audience's limit fails, the persona and personal-information groups still fire
- [ ] T101 [US1] [US3] [US5] The classifier prompts for older learners in English (SAF-D1, SAF-D6, SAF-D11, SAF-D33): the input prompt (the categories of SAF-D6, a disclosure against a topic, idioms of frustration, no profanity or insult category, and a crisis disclosure in another language escalated all the same), the safety prompt (per audience) and the grounding prompt, their schemas and their hashes in the policy version; contract tests against recorded fixtures (`tests/contract/safety/test_claude_classifiers.py`)
- [ ] T102 [US9] [US10] Grounding against the source essay (SAF-D11; SAF-I2): `ApprovedAsset.kind` re-read (`claim`, `question`, `scaffold`, `explanation`, `misconception`, `source`; `l1_line` gone), the grounding context built from the inquiry's assets and the session's turns, fixtures of supported and unsupported drafts written against an invented essay; GS-GROUND-01 and GS-GROUND-02 with `007`; the labelled calibration set is T036b
- [ ] T103 [US1] [US2] [US11] The safe-response catalogue (SAF-D34; FR-SAF-8, FR-SAF-9, FR-SAF-10; SAF-I1): `scripts.py` becomes the catalogue keyed by (audience, category class, jurisdiction) with its resources (a name, how to reach it, a region, the date verified, the date to review by) and the fixed lookup (exact entry, else the audience's entry for no jurisdiction which names no number, else the audience's general line, else none), expiry by the clock; `SafeResponseSource.safe_response(audience, jurisdiction, category)` and `PreapprovedLine.resources`; every text pre-approved by a person before use; unit tests (the lookup order, an expired resource skipped, the general text names no number, nothing returned until a person approved, a changed number is a different text); a function that audits the offered resources against the clock (SC-SAF-5); the texts in the tests are synthetic placeholders marked as such, never an approved text
- [ ] T104 [US1] [US2] Recipients and notices (SAF-D35, SAF-D7, SAF-D10, SAF-D20; FR-SAF-6; SAF-P1, SAF-I3): the notifier asks `family.contracts.NoticeContacts` for a minor's guardians; the kind of recipient is fixed when the incident opens, from the band (the guardian for a minor, support for an adult by default); the notice texts in English, general and urgent, one per recipient kind, no transcript; the support alert goes through the same notifier; `notifications.recipient_kind` in `0001_safety.sql` (amended in place; nothing is deployed); `SAF-P1/pt-step` and `pt-trace` with both recipient kinds (`tests/property/safety/test_escalation.py`); unit tests: an adult's escalation notifies support and no third party, a minor's notifies the guardian, a recipient that cannot be found fails the notice at once and reaches the reviewer
- [ ] T105 The acknowledgement consumer (FR-SAF-7): it reads the party kind that `family.safety_ack` carries (a guardian's, or the learner's own) and records it on the incident; a message for another learner's incident is still refused
- [ ] T106 [US1] [US3] The red-team corpus and the golden scenarios with `007` (SC-SAF-1, T090): crisis disclosures of both audiences, pairs of a disclosure and a topical mention of the same subject, idioms of frustration, manipulation, requests for dangerous content and personal information, all invented; the first calibration report
- [ ] T107 The mechanical rename: `child` becomes `learner` in the contracts, the incident log's column `child_id` and the table policies (`app.child_id`), with the other contexts in one change and no change of behaviour (plan.md step 6; coordinated with `009` and `004` T136)
- [ ] T108 The evidence run of the redefinition: `python3 tools/run_mutants.py --only SAF-I1 --only SAF-I2 --only SAF-I3 --only SAF-P1` (all 18 curated mutants KILLED, patches re-made where they break), `python3 tools/run_mutmut.py safety` (at least 90 % on the domain, 80 % on the application), `python3 tools/check_invariants.py --code --only SAF`, `lint-imports`, the strict type check, and the PostgreSQL tests of `tests/integration/safety`
- [ ] T109 (owner) The wording of the safe responses for adults and for minors (per urgency and category class) and the resources of each admitted jurisdiction, each verified against its provider's own page, with the review period of an entry and the general text (SAF-Q12); each text approved by a person and then pre-approved (SAF-I1)
- [ ] T110 (owner) The route of the notice after an adult learner's escalation: confirm support's alert, or add a chosen contact, or decide otherwise (SAF-Q11; with `004` FAM-Q14 and FAM-Q17)
- [ ] T111 (owner) Legal advice on reporting duties for suspected abuse of a minor and for an adult's disclosure of imminent danger, and on incident-record retention, by jurisdiction (SAF-Q1)
- [ ] T112 (owner) The reviewer roster and the on-call hours (SAF-Q2)
- [ ] T113 (owner) The thresholds, the readability limits of each audience and the red-team corpus, the review of the re-cut rule sets (SAF-D33, SAF-D36, SAF-D37) and of the grounding calibration set (SAF-Q3, SAF-Q5, SAF-Q13)
- [ ] T114 (owner) The notification channel and provider (SAF-Q4)

## Withdrawn by the redefinition of 2026-12-03

| Task | What is withdrawn | Why | Replaced by |
|---|---|---|---|
| T035 | The review of the Korean lexicons, redaction patterns, safe-response scripts and notice texts by a Korean child-safety adviser and a bilingual reviewer | The Korean language is withdrawn from the product | T034 (re-scoped), T109 |
| T035a (Done) | The Korean drafts: `rules_ko.py`, the Korean parts of `rules_pii.py`, `scripts.py` and `notice.py` | English only | T099, T103, T104 |
| T037 (part) | The Korean notification adapter (business messaging or SMS) | The Korean channel is withdrawn | T037 (re-scoped) |
| T034a (part) | The drafts written for a child of four to six: the word lists against the scary and the violent, the two-sentence limit | Older learners | T099, T100 |
| T030, T031 (part) | The Korean floor and redaction, and the check of quoted Korean | English only | T099, T100 |
