# Contract: what outcomes offers and what it asks of its neighbours

**Owner**: `008-outcomes` · **Last amended**: 2026-12-03 (OUT-2026-12-03 b: held-out items are claims of published inquiries, the assessment port gives `explain` and `choice` questions per claim, the lifecycle consumer reads `001`'s `@v2` events, the matcher reads rubric elements; specified here and built by the code wave, T101 to T106; the shape of every port is unchanged; before: 2026-11-29, OUT-2026-11-29 b: what `003`'s real reader gives, the step shape of `001`'s real encoder, the contract tests) · Code: `src/socratic_ai_tutor/outcomes/contracts/` (what is offered),
`src/socratic_ai_tutor/outcomes/application/ports.py` (what is asked)

Signatures are Python `Protocol`s. Every neighbour that is not built yet (`001-tutoring`'s session index and lesson control,
`007-evaluation`'s reports, `009-platform`'s cost exports) has a fake in `tests/integration/outcomes/fakes.py`, and each fake is
held to the contract tests of `tests/contract/outcomes/`, so that the real implementation has a checklist to pass. The code names `child_id`, `ChildGate` and `lesson` are renamed in a later mechanical change; this text says *learner* and *session*.

## 1. What outcomes offers: `outcomes.contracts`

```python
class HeldOutPort(Protocol):                   # also exported as `HeldOut`
        def held_out(self, learner_id: str, tx: Tx | None = None) -> frozenset[ClaimRef]: ...   # `frozenset[ItemRef]` as built
```

`ItemRef` is `curriculum.contracts.ItemRef` (re-exported) as built, the word of a published item; **specified 2026-12-03** (T101), the members are the assessed claims of published inquiries, `ClaimRef` of `curriculum.contracts` (`inquiry: InquiryRef`, `claim_id`), as `001`'s [ports.md](../../001-tutoring/contracts/ports.md) already reads them. The result is the claims that the learner's sessions must not teach, plan or state (a session plans no inquiry that holds one, and conceals the terms of each): the assessed claims of the held-out set U of the learner's arm until the delayed test is complete, plus those of the taught set T once the learner's delay window
is open (OUT-P1 S1); **empty** for a learner who is not enrolled, who withdrew or who completed the delayed test (OUT-D16), and for a
protocol that is not locked. It is a pure read of the enrollment: **nothing is cached** by an implementation (a cached set is the
counterexample to induction of OUT-P1).

- `tx` (amended OUT-2026-11-29, additive; `001`'s [ports.md](../../001-tutoring/contracts/ports.md) lists the call without it): the
  platform's transaction handle (`family.contracts.Tx`). A caller that has one passes it, so that an implementation over PostgreSQL reads
  the enrollment, and takes the learner's row lock `FOR SHARE`, **in the session's start transaction** (OUT-P1 S1: the delay-window job takes
  the same lock `FOR UPDATE` before it opens the window, so a session either reads the set before the window opens and is ended by the job,
  or waits and reads the set that includes T). A caller without one gets a read of its own.
- Built: `application.held_out.HeldOutService` (`async held_out_in(tx, learner_id)` in the caller's outcomes transaction, `async
  held_out(learner_id)`), `adapters.memory.InMemoryHeldOut`, the synchronous port over the in-memory store, and `adapters.pg_held_out.PgHeldOut` (synchronous, in `001`'s start transaction, `FOR SHARE`, fails closed; the convergence task T094).
- **What `001` needs**: a synchronous `HeldOutPort` over PostgreSQL that reads `outcomes.enrollment_state` through the
  `tx` it is handed (the assembler's port is synchronous, `HeldOutService` is async). It needs no new rule: the read is the one
  `held_out_refs(protocol, enrollment)` makes, the locking is `lock_child(exclusive=False)`.

**The port's own contract** (`tests/contract/outcomes/test_held_out_port_contract.py`, `FACTORIES`): the module offers `HeldOutPort` under both names and the type of its members (`curriculum.contracts.ItemRef` as built, `ClaimRef` after T101); the port is a synchronous query of a learner with an optional transaction; an implementation is empty for a learner who is not enrolled and while the protocol is not locked, gives `U`, adds `T` once the delay window is open, is empty again for a learner who withdrew or completed, and caches nothing. The in-memory implementation passes, and the real one over PostgreSQL adds its factory.

**The assembler's duties (contract tests `tests/contract/outcomes/test_assembler_contract.py`, `FACTORIES`)**: `001`'s session assembler
reads `held_out` in the start transaction; plans only inquiries that hold no claim of the set (a review that would collide is left out of the plan); freezes the set into the session as `heldOut` and puts it
into `SessionStarted@v2` (`held_out_refs`, with each claim's concealed terms in `held_out[]`); and its concealment never lets a concealed term of a held-out claim be stated, whatever the utterance, one held-out
term spoiling a sentence of several (TUT-I6), which keeps the claim and its question from being stated up to the term matcher (OUT-P1). `001`'s real assembler adds its factory to `FACTORIES`; the reference assembler of the tests passes
today (for words; re-made for claims by T101).

## 2. What outcomes asks of its neighbours (`application/ports.py`)

| Port | From | What a real implementation must provide |
|---|---|---|
| `LessonIndex.sessions(tx, learner_id, since)` (`LessonIndex`, `child_id` as built) | `001` | The learner's sessions that are open (paused included), or closed at or after `since`, **read in the caller's transaction** (OUT-I4 S3), each as `SessionFact(session_id, words, concealed, started_at, closed_at)`: `words` the ids of the items of the frozen plan (as built, the word ids of its objectives); specified, `claims` the `ClaimRef`s of the claims of the frozen plan (`plan.claims[]`, with their inquiry) and `concealed` those of the `heldOut` frozen into it, compared by inquiry id and claim id. An index that cannot be read raises, and nothing is administered |
| `LessonControl.end_session(session_id)` | `001` | `EndSession(ProtocolWindow)` for an open or paused session, idempotent, with a typed result: `ENDED`, `ALREADY_CLOSED` or `FAILED` (never an exception that escapes). The window opens only when no session remains that could state a claim of the taught set (OUT-P1 S3, OUT-D22) |
| `ExpressiveMatcher.grade(transcript, item)` (as built); specified `RubricMatcher.grade(answer, question)` | the shared kernel's matcher (`shared.lexicon`: `covers`, `states`, `normalize`; `003` owns its semantics) and `001`'s reading of the band | For an `explain` question: the elements of the claim's rubric that the answer covers (`covers(text, element.accepts)`) and a grade `confident` or `doubtful` (band Low: heard with low confidence, or pasted, `001` TUT-D7); the score is the share of elements found; a doubtful answer never counts as understood in the product (TUT-I7) and goes to a blind reviewer here. A `choice` question needs no matcher: it is scored from the option chosen |
| `ChildGateReader.token(learner_id)` | `004` | The learner gate's `GateToken` for the learner, read in the caller's transaction under the gate's share lock (FAM-P1); the enrollment needs `consent_granted`, the scopes and `consent_epoch`. **The real adapter** over `family.contracts.ChildGate.token(tx, learner_id)` (synchronous, with `004`'s own `Tx`) must keep the gate row `FOR SHARE` until the outcomes transaction has committed, as `progress/adapters/family.py`'s `FamilyGate.share` does for `progress`: a read that lets the lock go first leaves a window in which a revocation commits between the read and the write. The port as built has no way to say when the outcomes transaction ends, so the adapter either owns that lifetime (a `share(learner_id)` context around the unit of work, the way `progress` does) or the services are changed to take one |
| `ExternalFacts.lessons / latencies_ms / incidents(participants)`, `reviews()` | `001`, `005`, `007` | The pilot's session rows (`end_kind`, flags, and, specified 2026-12-03, `independent`, `unverified`, `supported` and `explained`: the counts of the session's `QuestionResolved@v2` by evidence, for SC-OUT-10), turn latencies, incidents and the reviewer-reviewed batches, keyed by **participant key**: the argument maps each enrolled learner id to its key, and a row must carry the key, never the learner id; a session's `end_kind` is `EndKind.of_lifecycle(status, reason)` of its `SessionClosed@v2` (the reasons `LearnerStopped`, `TimeBudget`, `Safety`, `GuardianStopped`, `ConsentRevoked`, `Abandoned` and `ProtocolWindow`; a reason it does not know is none: report it, never guess) |
| `CostExports.lines(start, end)` | `009` (PLT-D14) | The platform's cost lines by route and processor for the pilot's days, in integer micro-dollars, each with a category (`model`, `speech` and `infrastructure` are the product's variable cost; the audio platform's charges are entered under `infrastructure` until `009` PLT-Q12 is answered, so there is no fourth category for it; any other category, notifications for example, is reported, not counted) |
| `AnalysisPort.digest`, `run(request)` | this context | `adapters.pinned_analysis.PinnedAnalysis` over `analysis/`: a pure function with a digest of its code (OUT-I5 S2) |
| `CapabilityReports.report()`, `ReleaseVerdicts.verdict()` | `007` | The technical track's benchmarks (provider or platform, configuration hash, metric, value, passed) and the signed release verdict (build digest, passed, hard assertions, rubric floors, safety signed), for the evidence package; absent is reported as "not provided", never guessed. **Built over `007`'s published types** (`adapters/evaluation.py`, `tests/contract/outcomes/test_evaluation_mapping.py`): `release_verdict(RunReport)` (none while the run has no verdict), `capability_report(CapabilityRow...)`, `review_row(ReviewSummary)` and `critical_incidents(ReviewSummary...)` (one critical failure for each item in which a reviewer found one, SC-OUT-7), and the two adapters `EvaluationReleaseVerdicts` and `EvaluationCapabilityReports`, which take a function that gives the latest report or rows (the composition root makes it from `007`'s services) |

`AssessmentPort` and `CurriculumPort` are `003`'s (`curriculum.contracts`, [curriculum-api.md](../../003-curriculum/contracts/curriculum-api.md)): `AssessmentPort.assessment_questions(refs: Sequence[InquiryRef])`, and, of `CurriculumPort`, `inquiries(refs)`, `concealed_terms(concepts)` and `claim_terms(claims)`; `Clock` and `IdGenerator` are the shared kernel's.

**What the assessment port must give** (specified 2026-12-03, replacing what `AssessmentAssets` gave; the port is `003`'s published contract and nothing here widens it, so a gap is `003`'s to close, OUT-Q13): `assessment_questions(refs)` takes the protocol's pinned `InquiryRef`s and returns the assessment questions of every claim of those published versions, in the inquiries' and the questions' order, and nothing for a reference that names no published version. An `AssessmentQuestion` has its `inquiry`, `question_id`, `claim_id`, `concepts[]`, `format` (`explain` or `choice`), `text` (the stem), `options[]` (for `choice`, exactly one `correct`), `rubric[]` (for `explain`) and the claim's `concealed[]`. `008` picks the assessed claims of the item sets and, for each, the questions of the formats the protocol asks, as many as `questions_per_claim` (draft: 2 `choice` and 1 `explain`). The questions are approved by a person (the owner or a delegate) and are assessment-only: no session uses them as a guiding question and the tutor never says them (OUT-D2, CUR-D6). The instruction a learner hears is a draft English template, because `003` publishes no instruction line (OUT-D21, OUT-Q11).
A question that is missing (`assets_incomplete`), of an inquiry other than the pinned one (`assets_version_mismatch`), of a claim that is not an assessed one (`assets_wrong_set`) or equal to a guiding question of a lesson (`lesson_questions_in_assessment`) is a typed refusal of `begin`, and a stem that states a concealed term of its claim is `stem_leaks` (OUT-I2 (d)); the options of a `choice` question may state the claim and its terms (CUR-D6) and are not checked; entries of other versions are ignored, and the pinned version's missing while another is published is `assets_version_mismatch` (OUT-D29). *(As built, the port gave a word's four-picture set for each published version and its expressive description, and refused with `assets_incomplete`, `assets_version_mismatch`, `assets_wrong_set`, `lesson_pictures_in_assessment` and `expressive_prompt_leaks`; the picture and the Korean instruction no longer exist.)*

## 3. The lifecycle consumer (`001`'s topic `tutoring.lifecycle`)

`ExposureConsumer.handle(LifecycleDelivery(topic, event_id, learner_id, session_id, schema, at, payload))` reads one outbox row.
Deliveries arrive at least once and in any order; the ledger has set semantics (OUT-I4 A3).

| `schema` | Read | Effect |
|---|---|---|
| `SessionStarted@v2` | the frozen plan's claims (`plan.claims[]`, each with its inquiry) and the held-out claims (`held_out_refs[]`), **as `001`'s [session-events.md](../../001-tutoring/contracts/session-events.md) publishes them** (as built, for `@v1`: `payload.plan.objectives[].item_ref.item_id`, `payload.plan.steps[].objective.item_id` and `payload.held_out_refs[].item_id`, absent meaning none) | the session's claims and the claims it conceals, at `at` |
| `SessionClosed@v2` | nothing of the payload (the reason, `LearnerStopped` among them, is read by `ExternalFacts`, not here) | the session's close, at `at` |
| `SessionPaused@v2`, `SessionResumed@v2` | nothing | ignored: a paused session is still open |
| anything else, `@v1` rows included | nothing | dropped as `unknown_schema` (counted, never an exception): the earlier design enrolled nobody, so there is no pilot session to read in `@v1` |

A delivery whose payload is not of this shape is dropped as `malformed`; one for a learner who is not an active enrollee, or whose consent
no longer covers `research`, writes nothing (`not_enrolled`, `not_active`, `research_consent_missing`: data minimization, FAM-P1). The shapes are fixtures in `tests/fixtures/outcomes/lifecycle/*.json` (`tests/contract/outcomes/test_lifecycle_contract.py`): twelve written from `001`'s session-events.md, six recorded on 2026-11-29 with the real encoder of `socratic_ai_tutor.tutoring.contracts` and twelve derived from them for the branches of the decoder; the fixtures are recorded again with `001`'s encoder for inquiry sessions in the code wave (T101: the shape of a plan changes with the inquiry). `EndKind.of_lifecycle(status, reason)` is the mapping from a `SessionClosed@v2` to the way a session ended (`LearnerStopped` is `learner_stopped`, as built `child_stopped`), for the real `ExternalFacts`.

## 4. Deletion: this context's entry in `004`'s manifest

`adapters/family.py` has `OutcomesPurgeTarget`, a `family.contracts.PurgeTarget` for the schema `outcomes` (`purge(child_id)`, synchronous and idempotent): it runs `outcomes.purge_child` (the learner's own rows go; the register keeps the enrollment under a tombstone, OUT-D17, OUT-Q8) and **refuses unless the learner gate says `Deleted`** (`PurgeRefused("not_deleted")`; a revocation removes nothing), and refuses a malformed id (`PurgeRefused("invalid")`). The deployment registers it in `family.application.purge.PurgeService`'s `targets`, with a `ChildGateReader` that can read a deleted learner's token (the real adapter of T042) and the PostgreSQL store. Test: `tests/integration/outcomes/test_family_adapter.py`.

## 5. Owner-only transitions: the guards, and no performer (OUT-D24)

The lock of the pilot protocol, an enrollment, the offer's record (dormant, OUT-D12), the acceptance import and the acceptance decision each take an
`OwnerWord` for their own action as an argument and are refused without it (`owner_word_required`). **Nothing in this package constructs
an `OwnerWord`, and nothing contacts a learner, sends an invitation or an offer, or charges**: `tests/unit/outcomes/test_owner_only.py` scans the package
and `analysis/` and fails if a production module calls `OwnerWord(...)`, or if the package gains an entry point, a scheduler or a
network client. The owner's console that would make the word is not in this repository. The wording of every text a learner reads is the owner's:
a record keeps a reference (`terms_ref`), never text.
