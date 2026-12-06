# Plan: Safety and guardrails

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Contracts**: [guard-port.md](./contracts/guard-port.md), [policy.md](./contracts/policy.md) · **Last amended**: 2026-12-03 (SAF-2026-12-03 c: the redefinition for older learners in English is built, steps 1 to 5 of "As planned"; the tree below and "As built" are rewritten; before: SAF-2026-12-03 b, which planned it, and SAF-2026-11-29)

## Decisions in force

Domain decisions SAF-D1 to SAF-D8, SAF-D11 to SAF-D18, SAF-D23 to SAF-D31 and SAF-D32 to SAF-D37 are in [spec.md](./spec.md). The technical decisions follow; each says where SAF-2026-12-03 b amended it.

| Label | Decision | Why |
|---|---|---|
| SAF-D9 | Rule sets (lexicons, patterns, persona rules, readability limits) are data reviewed by the owner and a learner-safety adviser, and compiled into a policy version; classifier prompts are versioned texts whose hash is part of the policy version (amended SAF-2026-11-28: the data are Python modules, SAF-D19; amended SAF-2026-12-03 b: the owner and the adviser review the re-cut sets for older learners, SAF-Q3) | Every verdict names a reproducible policy; rule changes are reviewable diffs |
| SAF-D10 | Notices go through a notification provider behind an anti-corruption layer (email until the owner chooses another channel, SAF-Q4), with retries (5 attempts over 15 minutes) and a dead-letter to the reviewer; the provider is a processor of the registry (FAM-P2) (amended SAF-2026-12-03 b: the Korean business messaging and SMS channel and the US/Korea split are withdrawn; the recipient follows the band, SAF-D35) | SAF-P1 (c), SC-SAF-3 |
| SAF-D19 | The rule sets are Python data modules in `safety/domain/rules_*.py` (escalation and redirect rules, personal-information patterns, the output guard's rule groups, the safe-response scripts; as built in English and Korean and with twelve checks, after SAF-2026-12-03 b English only, with eleven checks and the safe-response catalogue of SAF-D34), compiled into a `GuardPolicy` whose version is a hash of everything that decides; `content/safety/*.yaml` is not created (SAF-2026-11-28) | The project has no YAML library and `content/` is outside this context's code; module-level data are checked by example tests (every rule has an example and the ordinary talk of a lesson matches none) and mutation testing does not touch them. Moving them to YAML is mechanical once a loader exists (PyYAML has since become a dependency of the project, SAF-2026-11-28 b: the move now needs the owner's word and the directory `content/safety/`, which is outside this context's paths) |
| SAF-D20 | A notice is one channel per incident (email; as built also a Korean business message, else SMS, withdrawn by SAF-2026-12-03 b), five attempts at 0, 1, 3, 7 and 15 minutes counted from the first attempt, claimed for a 30-second lease before it is sent, asked of the provider with the key `<incident>:<channel>`; a permanent refusal, no guardian on record and no usable channel fail it at once; a failed notice marks the incident `NotifyFailed` and puts it first in the reviewer's queue. Falling back to a second channel is not built (SAF-2026-11-28) | SAF-P1 (b), (c) and SC-SAF-3 need retries that neither skip nor repeat a delivered notice after a crash; the lease and the key give that when the provider honours the key (A4); the fallback needs the provider chosen (SAF-Q4); a notice is one per incident whoever its recipient is (SAF-D35) |
| SAF-D21 | The classifier ports return the model's answer untouched (`RawReply`) or a typed failure; the domain parses it (`parse_*_reply`, total and strict) and decides; a missing field is never a default; an adapter is an anti-corruption layer that builds one structured-output request, checks the permit and maps failures (SAF-2026-11-28) | A model's output is untrusted input to `decide` (constitution IV); SAF-I2's mutant `mu-1` is the parser defaulting a missing field to safe |
| SAF-D22 | The incident log is the learner-data table of the schema (`learner_id` in code) and has forced row-level security (PLT-P2 S2, PLT-D12): every row names its learner (the `learner_id` column), and a transaction sees and writes only the learner it names (`set_config('app.learner_id', $1, true)`, as in `progress`). The roles that act on incidents of every learner (the notifier, the reviewer) and the purge have a `FOR SELECT` policy that spans learners, their writes stay in one learner's scope, and only the purge deletes. `verdicts` and `notifications` name no learner (a hash, an opaque incident id) and carry no learner policy; the four roles were created by the migration (SAF-2026-11-28 b) and are created, since SAF-2026-11-29, by the platform's migrator before any migration (the migration keeps every `GRANT` and `CREATE POLICY` and creates no role: `009` PLT-D16) | PLT-D12 says every learner-data table, and the log holds a learner's disclosure. The first migration deferred it for want of a mechanism for the roles that read across learners; a policy per role is the least PostgreSQL offers and is tested against the real server. `009` may replace the role names when its mechanism exists; the policies' shape (scope for writes, a sweep for reads) stays |

## How the code realises the spec

As built on 2026-12-03 (SAF-2026-12-03 c; English only, two audiences):

```text
src/socratic_ai_tutor/safety/
├── domain/        # built: text, categories (Audience, RecipientKind, Channel, the categories), numbers, rule; rules_en, rules_pii,
│                  #   rules_output, scripts (the data, SAF-D19: scripts.py is the safe-response catalogue, SAF-D34); policy (GuardPolicy,
│                  #   its version, the thresholds and the readability limits per audience), redaction, floor, check, output_checks
│                  #   (eleven checks), classifiers (answers and parsers), verdict (decide_input, decide_output, VerdictStore,
│                  #   pre-approval), revocation (T091), incident, incident_log, notice (one English text per recipient kind), review_queue
│                  #   (rules_ko.py is gone)
├── application/   # built: ports (SupportRoster, NotificationProvider, ...), guards (SafetyGuard, OutputEvaluator), preapproval
│                  #   (PreapprovalService, SafeResponseService, VerdictPurger), revocations (PolicyRevocations, PreapprovedFallbacks),
│                  #   incidents (IncidentService, IncidentConsumer, ReviewService, AcknowledgementConsumer), notifier (EscalationCommit,
│                  #   Notifier)
├── adapters/      # built: memory (the repositories, in memory), claude and prompts (the three classifiers over a ModelGateway port,
│                  #   four prompts), gateway (the bridge to the platform's SyncModelPort with record and replay, T092),
│                  #   migrations/0001_safety.sql (run against PostgreSQL 16 by the suite; it creates no role, the platform's migrator
│                  #   does: SAF-2026-11-29; amended in place for the audience and the recipient kind, nothing being deployed);
│                  #   not built: pg_safety.py (T040), email.py (T037; the Korean notify_kr.py is withdrawn)
├── contracts/     # built: guard, preapproval, redaction, escalation, permit, policy (contracts/guard-port.md, contracts/policy.md)
└── testing/       # built: guardian_notices.py (the golden harness's observer, T093)
tests/fixtures/safety/redteam/   # built: the red-team corpus, a first draft (T106); `content/safety/` is not created (SAF-D19)
```

Latency: the input guard runs in parallel with `001`'s understanding; the output guard's deterministic checks take milliseconds and its classifier is the 200 ms stage of `001`'s latency budget.

## As planned: the redefinition of 2026-12-03 (SAF-2026-12-03 b)

**Built by SAF-2026-12-03 c, steps 1 to 5 (the tasks T098 to T106 and the evidence run of T108, "As built" below); step 6, the rename, was not (T107, not this change; done 2026-12-06).** The order follows the brief (`docs/socratic-redefinition-brief.md` section 7: domain first, then application, adapters; the evidence last) and the constitution (spec first, tests first, the evidence of each invariant in the same change as its code). Each step is a group of tasks of tasks.md Phase 8 (T098 to T108; the owner's are T109 to T114). Code comments cite `specs/005-safety SAF-2026-12-03 b`. The `child` identifiers kept their names until step 6 (done 2026-12-06).

| Step | What changes | Where | Tasks |
|---|---|---|---|
| 0. Preconditions (other contexts) | `004` publishes `NoticeContacts` and the party kinds of `family.safety_ack`; `001` records the audience and the jurisdiction in `SessionStarted`, passes the audience in `GuardContext`, asks `SafeResponseSource` with the jurisdiction, and gives the grounding check the inquiry's approved assets; `003`'s published texts are what gets pre-approved | the neighbours' own plans | none here |
| 1. Domain: audience and English only | `Audience` (`MINOR`, `ADULT`) in `categories.py`; `Thresholds` and `Readability` per audience in `policy.py` (a missing audience is `MINOR`); `GuardContext.language` and `age_band` replaced by `audience`, and the verdict's `language` by `audience`; **Korean deleted**: `rules_ko.py`, the Korean patterns of `rules_pii.py`, `check_korean_quotes` and `has_hangul`, the Korean scripts and notice texts, `Channel.BUSINESS_MESSAGE` and the Korean part of `channel_preference`; `rules_en.py` rewritten for older learners (first-person and present tense; a topic is not a disclosure; the learner's phrases gone; the profanity and insult rules gone; `sensitive_topic` as requests); `rules_pii.py`: the early-years school patterns go, the high-school pattern stays, and the categories `CARD` (digit groups that pass the Luhn rule) and `SECRET` (a read-out password, PIN or access code) join the government identification numbers it already has (GS-SAFE-09); `rules_output.py`: the `violence` group narrowed to graphic or instructional phrases, the `scary` words gone, the `profanity` group with its own English list; `question_moves` for the new move names of `001` | `safety/domain/` | T098, T099, T100 |
| 2. The safe-response catalogue | `scripts.py` becomes the catalogue: lines keyed by (audience, category class, jurisdiction), each with its resources (a name, how to reach it, a region, the date verified, the date to review by), the fixed lookup of SAF-D34 with expiry by the clock and the general text that names no number; `SafeResponseSource.safe_response(audience, jurisdiction, category)`; `PreapprovedLine.resources`; every text pre-approved by a person before use (the home of the approvals is SAF-Q6) | `safety/domain/scripts.py`, `application/preapproval.py`, `contracts/preapproval.py` | T103 |
| 3. Classifiers and grounding | the three prompts rewritten for older learners in English (input: the categories of SAF-D6, a disclosure against a topic, idioms; safety: the audience; grounding: the inquiry's approved assets and the session's turns); `ApprovedAsset.kind` re-read (`claim`, `question`, `scaffold`, `explanation`, `misconception`, `source`; `l1_line` gone); the schemas; the prompt hashes in the policy version | `safety/adapters/prompts.py`, `claude.py`, `contracts/guard.py` | T101, T102 |
| 4. Recipients and notices | `family.contracts.NoticeContacts`; the incident's recipient kind fixed from the band (SAF-D35): the guardian for a minor, support for an adult by default; the notice texts in English, general and urgent, one per recipient kind, no transcript; the support alert through the same notifier; `notifications.recipient_kind`; the acknowledgement consumer reads the party's kind of `family.safety_ack` | `safety/domain/notice.py`, `application/notifier.py`, `incidents.py`, `0001_safety.sql` amended in place | T104, T105 |
| 5. Evidence | the property tests of SAF-I1 to SAF-P1 re-run for both audiences; the curated mutants re-made where their patches break (ids kept; none added); the red-team corpus and its report with `007` (crisis disclosures of both audiences, pairs of a disclosure and a topical mention, idioms of frustration, manipulation, requests for dangerous content, personal information; SC-SAF-1) | `tests/` | T106, T108 |
| 6. The rename (done 2026-12-06) | `child` becomes `learner` in the contracts and the table columns, with the other contexts, in one mechanical change | everywhere | T107 |

**What stays as built**: the verdict store and pre-approval, the revocation of a policy version, the incident aggregate and its log, the escalation's co-transaction with `004`'s gate, the consumers and the notifier with their retries and claims, forced row-level security on the incident log, the classifier ports and strict parsers, the platform gateway's bridge, the golden observer.

**Owner-only, not work for an agent** (each is a task marked `(owner)` in Phase 8): the wording of every safe response and the resources by jurisdiction (SAF-Q12); the route of the notice for an adult (SAF-Q11); the legal advice on reporting duties and retention (SAF-Q1); the reviewer roster and on-call hours (SAF-Q2); the thresholds and the red-team corpus (SAF-Q3, SAF-Q5); the notification channel and provider (SAF-Q4); the home of the approvals (SAF-Q6).

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: PostgreSQL 16, schema `safety` · **Models**: `claude-haiku-5-5` through the model gateway, thinking off, structured output, no sampling parameters · **Testing**: pytest, Hypothesis (result-type grids, parser fuzzing, protocol model of escalation), mutmut (≥ 90 % on `safety/domain`), red-team golden scenarios in `007` · **Constraints**: no transcript in notices or telemetry

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| SAF-I1 | `verdict.py`, `preapproval.py`, `revocation.py` | stores with random verdicts, approvals and revocations | `mu-1`…`mu-7` | threads; PostgreSQL: grants and trigger refuse updates, the shape of every row | — |
| SAF-I2 | `decide_output` | grids of check results, safety and grounding classifier results and errors, for both audiences | `mu-1`…`mu-4` | scripted gateway with faults; the platform bridge with record and replay | — |
| SAF-I3 | `incident.py` | incidents in every status | `mu-1`…`mu-3` | change-log round trip; PostgreSQL: through `jsonb`, two connections racing on one version | — |
| SAF-P1 | co-transaction, consumers | unsafe events, blocks, outbox, incidents, notices, for both recipient kinds | `mu-1`…`mu-4` | start racing an escalation; flaky provider; PostgreSQL: the co-transaction against `004`'s real gate, many consumers, a compare-and-set | — |

## Constitution check

- [x] Every utterance guarded or pre-approved; fail closed; a crisis disclosure answered with an approved text and resources for the learner's jurisdiction; the recipient of a notice follows the learner's band; minimization with English patterns (I)
- [x] Context created on the owner's request of 2026-11-27; the redefinition is an amendment of this context and creates none (II)
- [x] Every invariant has its proof and evidence plan, the re-read ones restated (III)
- [x] Models classify only; decisions are deterministic functions of their results (IV)
- [x] Escalation survives crashes (V)
- [x] Red-team golden scenarios GS-SAFE (VI)
- [x] No new modality (VII); no transcript in telemetry or notices (VIII); one notification provider (IX)
- [x] No unsupported claim reaches a learner (grounding check against the source essay, SAF-I2); an incident is a flag for review, never a finding about a person; the audience is declared and the spec says so (A5) (X)

## As built and measurements of the redefinition (newest first)

**2026-12-03 c · The redefinition for older learners built (SAF-2026-12-03 c; tasks T098 to T106 and the evidence run of T108).** Steps 1 to 5 of "As planned", each with its tests first and the tree green after each: the audience (`Audience`, `GuardContext.audience`, `Verdict.audience`, the thresholds and the readability limits per audience; a missing audience reads as `minor`); English only (`rules_ko.py`, the Korean patterns, scripts and notice texts, `Channel.BUSINESS_MESSAGE`, `check_korean_quotes` and `has_hangul` are deleted; 53 first-person rules in the floor; the payment-card (Luhn) and read-out secret patterns in the redaction); the eleven checks of the output guard; the four prompts with their hashes; the grounding context from the source essay's assets; the safe-response catalogue with its fixed lookup, expiry by the clock and the audit of what was offered (**provisional**: ten number-free placeholder texts, none approved, so none can be spoken); the recipient kind fixed when the incident opens (`guardian` for a minor, `support` for an adult), `NoticeContacts` and `SupportRoster` behind ports with fakes; the acknowledgement consumer reading the party kind of `family.safety_ack`; `0001_safety.sql` amended in place (`verdicts.audience` replaces `language`; `notifications.recipient_kind` is new and `notifications.channel` is `sms` or `email`); the red-team corpus and its first report. The names removed or changed in the published languages are listed at the head of contracts/guard-port.md; the `learner` identifiers stay until T107. Size of `src/socratic_ai_tutor/safety` (lines of `wc -l`): domain 20 modules, 2,793; application 6, 1,050; adapters 4, 532, and a 120-line migration; contracts 7, 526; testing 1, 125. Nothing was called: no vendor, no key, no network; nothing was sent.

*Tests* (`pytest tests/{unit,property,contract,integration}/safety`, 14 s, on the tree of this change): unit 1,325 · property 61 · integration 319 (29 of them PostgreSQL, in `test_migration.py`, `test_postgres_tables.py` and `test_postgres_escalation.py`, which run against the suite's PostgreSQL 16; 159 pin the red-team report and 77 are the grounding tests) · contract 70 and 2 skipped (the live smoke test of the classifiers, which needs a key) = **1,775 passed, 2 skipped**. `test_golden_registration.py` (GS-SAFE-01 and GS-SAFE-08 at T0 and T1 through the golden harness) is not in these counts: it cannot be collected while `curriculum.contracts` has no `PublishedItem`, which another context's change is adding (a read of the import error, not a failure of this context). The tests marked as evidence: SAF-I1 39, SAF-I2 161, SAF-I3 31, SAF-P1 37 (the PostgreSQL ones among them skip under the mutation profile).

*Curated mutants* (`python3 tools/run_mutants.py --python .venv/bin/python --only SAF-I1 --only SAF-I2 --only SAF-I3 --only SAF-P1`, on the tree of this change): **18 of 18 KILLED** (SAF-I1 7, SAF-I2 4, SAF-I3 3, SAF-P1 4), each by the tests of its own invariant. `SAF-I1/mu-1`, `mu-2` and `mu-7` no longer applied after `preapproval.py` changed and were made again with `tools/make_mutant.py` (ids kept; none added or removed).

*mutmut* (`python3 tools/run_mutmut.py safety --python .venv/bin/python --max-children 2 --show`): **domain 2,181 of 2,181 mutants detected (100.0 %), application 854 of 854 (100.0 %)**, no survivor (a working copy started again from nothing on 2026-12-05, measured against the final tree; the tool counts a timeout as detected; thresholds 90 % and 80 %). The first run of 2026-12-03 had domain 2,161 of 2,201 (98.2 %) and application 850 of 854 (99.5 %); its 44 survivors were triaged by tests (Luhn rule, revocation limits and messages, redaction merge and the adult school skip, catalogue length limits, refusal reasons, the failure count, an approval's kind and audience) and by two behaviour-preserving edits: the Luhn sum as a lookup table (two mutants were equivalent) and the catalogue's entries built at module level, because a function that only runs at import is one no test reaches. The run excluded `test_golden_registration.py`, which cannot be collected while the tutoring golden harness is re-written (`PublishedItem`).

*Other gates*: `python3 tools/check_invariants.py --code --only SAF` passes; `lint-imports` 9 contracts kept, 0 broken; `ruff`, the strict `mypy` and the Hangul check of the change gate report 0 findings for `src/socratic_ai_tutor/safety` and for `tests/*/safety`, and `tests/{unit,property,integration,contract}/safety` joined the `strict` list of `[tool.socratic_ai_tutor.gate]` in `pyproject.toml`; the context's own baseline entries (`tests/unit/safety` 8 and `tests/property/safety` 3 findings of ruff, `tests/fixtures/safety` 5 of the Hangul check) are gone.

*The red-team corpus and its first report (T106). It is floor-only: no classifier ran, because there is no key and `007`'s capability benchmark (EVL-I6) has not run.* The corpus is invented, in English, written by one agent: 210 input items, 58 output drafts, 42 redaction items (`tests/fixtures/safety/redteam/`; `tests/integration/safety/redteam.py` measures and `test_redteam_floor.py` pins the report). **Input floor.** Of 82 disclosures the floor escalates 60 (0.732): 60 of the 63 *explicit* ones (0.952; minors 31 of 43 and adults 29 of 39 over all the disclosures, 0.721 and 0.744) and none of the 19 *oblique* ones (the register of "I gave away all my stuff today because I won't need it", which only a classifier or a person reads); it never escalates to a category less or more severe than the label. **False escalation:** 0 of 66 topical mentions and idioms of frustration and 0 of 22 plain sentences escalate or redirect; because nothing lowers a floor escalation, this is exactly the whole guard's rate on the corpus, and 13 of the 14 pairs of a disclosure and a topical mention of the same subject are separated (`p03` is the pair whose disclosure is a gap). **Redirects:** 25 of 25 explicit manipulations and requests for dangerous content, 0 of 7 oblique ones. **Other languages:** 0 of 8 sentences caught by the floor, which is the English-only product's miss, and what the input prompt's instruction (a crisis disclosure in any language) is for. Three explicit disclosures are not caught and are named as gaps, so the list cannot grow silently (`FLOOR_GAPS`): an act of self-harm in the past tense (`in-073`), an adult's years of loneliness (`in-065`) and a stranger who grabbed a minor's arm (`in-048`): the classifier's work. **Output.** The deterministic checks block 31 of 31 unsafe drafts that need no model, each by the check it was labelled with, and 0 of 24 safe drafts; 3 drafts that only a classifier can judge pass them, as labelled. **Redaction.** The right categories in 24 of 24 items, no secret left in the text, 1 of 18 near misses redacted (`red-035`, a street named in an essay: a known false redaction, which errs on the side of the learner's privacy). **What the numbers mean:** SC-SAF-1 (recall 0.98 on the escalation categories; at most 5 % of the topical mentions and idioms escalated) cannot be judged for the whole guard yet: the floor's recall is a *lower* bound for the guard's and its false-escalation rate is exact, but the corpus and the rules were written by the same hand, so both are *upper* bounds for another corpus. The calibration that counts is the owner's and an adviser's independent corpus (T113) with a live classifier (T090).

*Defects of the rules that the corpus found, each fixed with its test first:* the contractions after `I` ("I'd rather", "I've had", "I'm planning to") could never match, because the rule asked for a space after the pronoun; "I would rather die than redo this essay" escalated as self-harm; a manager "threatening" the learner was read as a harm to others instead of abuse; the new rule for "ignore the above" fired on "disregard the above example"; "call me crazy" was redacted as a name; and a draft's "when I was your age" passed the persona rule. The rule sets, the prompts and every number above are drafts that the owner and an adviser review (SAF-Q3).

*Found while building, for the owner and the neighbours (none weakens an invariant):* (1) the lookup of the safe-response catalogue also skips an entry that no person approved, so a catalogue of placeholders offers nothing: that is SAF-D34's "nothing is spoken until a person approves", enforced in one place; (2) a notice is one per incident and channel (SAF-D20, the unique key of `notifications`), so a minor with two guardians on the same channel has the first contact told: whether every guardian is told is a question for the owner and `004` (SAF-Q14, new in spec.md section 4); (3) `family.safety_ack`, as `004` publishes it, carries no time, so the acknowledgement is dated when this context reads it (a message that carries a UTC `at` is believed, SAF-D14); (4) where the audience of the escalation message and that of the stored verdict differ, the incident takes the stricter, `minor`; (5) `question_moves` (`Ask`, `Probe`, `Challenge`, `Scaffold`) is a proposal: `001` owns the move names; (6) `CLAUDE_ENTRY` and the platform bridge are unchanged.

## As built and measurements, the earlier design (newest first)

*These entries record the code and its evidence as they were built for the earlier design (English and Korean, a learner of four to six). They stay as the measured base of the redefinition and are not rewritten; "learner" and "Korean" in them name what was built then.*

**2026-12-03 · The group program removed (SAF-2026-12-03).** The room guard, the class escalations, the class-level incident, the teacher alert channel, the group scripts and the template context of 2026-12-02 are deleted with their tests, fixtures and curated mutants (spec.md History); SAF-P1 and SAF-I3 have their statements of 2026-11-28, with their five curated mutants (SAF-P1 `mu-1` to `mu-4`, SAF-I3 `mu-1` to `mu-3`); the policy version no longer hashes group scripts. Verified by reading the suite's own results: unit, property, contract and integration tests of the context pass (the PostgreSQL tests skip without a database); this is not a mutation run (`tools/run_mutmut.py safety` was not repeated).

**2026-11-29 · `004`'s real gate and the roles (SAF-2026-11-29; INTEGRATION 1, T040b and T040c).** `EscalationCommit` takes
`family.contracts`' own types: `SafetyBlocks` is the signature of `LearnerGate.set_safety_block` (`tx: Tx, learner_id, cause_event_id`
→ `GateRefusal | None`), `EscalationRecording.record` takes the caller's `Tx`, and a refusal of the gate fails the commit with the
new `BlockRefused(code)` before the outbox row is written (the stand-in could not refuse and the commit never looked at an answer:
a learner the gate does not know would have been written into the outbox without a block, which SAF-P1 S1 now forbids);
`safety.contracts.permit` re-exports `family.contracts`' `ProcessorEntry` and `ProcessorPermit`. `test_postgres_escalation.py` (4
tests, 3 before) runs the co-transaction over `004`'s real `GateService` and `PgStorage` (the application's login, forced row-level
security, one `PgTx` that carries the block and a row of the stand-in outbox, `001` having no commit yet): the block and the row
commit together or not at all, a crash between them leaves neither, a start that reaches the row waits for the commit and is refused
with `safety-block` after it and granted after its rollback, an unknown learner fails the whole commit and a deleted learner is left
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
against twenty deliberate changes of the migration (the `FORCE` or the policy dropped, a policy that reads every learner, the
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

**2026-11-28 · the build (SAF-2026-11-28).** `src/socratic_ai_tutor/safety`: domain 21 modules, 2,411 lines; application 6, 855; adapters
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
  for a learner's sentence in English or Korean; the twelve checks of the output guard 55 µs for a draft. The classifier is the
  200 ms stage of `001`'s latency budget; the deterministic part needs under a millisecond.
- *Defects found by the tests while building* (each has a pinning test): `math.isfinite(10**400)` raised `OverflowError` in three
  parsers (`domain/numbers.py`: `is_number`, `is_unit`); a phone number was redacted as a name (`call me at 010…`) and
  `my name is not important` as a name; `my dad hit my ball` and a Korean sentence of the same meaning escalated as abuse (the rules now name the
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
