# Contract: what outcomes offers and what it asks of its neighbours

**Owner**: `008-outcomes` · **Last amended**: 2026-11-29 (OUT-2026-11-29 b: what `003`'s real reader gives, the step shape of `001`'s real encoder, the contract tests) · Code: `src/arkacademy/outcomes/contracts/` (what is offered),
`src/arkacademy/outcomes/application/ports.py` (what is asked)

Signatures are Python `Protocol`s. Every neighbour that is not built yet (`001-tutoring`'s session index and lesson control,
`007-evaluation`'s reports, `009-platform`'s cost exports) has a fake in `tests/integration/outcomes/fakes.py`, and each fake is
held to the contract tests of `tests/contract/outcomes/`, so that the real implementation has a checklist to pass.

## 1. What outcomes offers: `outcomes.contracts`

```python
class HeldOutPort(Protocol):                   # also exported as `HeldOut`
    def held_out(self, learner_id: str, tx: Tx | None = None) -> frozenset[ItemRef]: ...
```

**Class extension (OUT-2026-12-02, proposed; OUT-D31, for `011-facilitation`'s plan assembly):**

```python
class HeldOutPort(Protocol):   # addition
    def held_out_for_class(self, roster: Sequence[str], arm: str | None = None, tx: Tx | None = None) -> frozenset[ItemRef]: ...
```

The union of `held_out(L)` over the roster's learners and, when the class pilot assigns an arm to the class, the other arm's words. Like `held_out`: a pure read, **nothing cached**, empty for a roster with no
enrolled learner, and, with a `tx`, the enrollments' rows are read under their share locks in ascending learner order (a roster change between calls is a different call). A late joiner is checked with
`held_out(L)` against the running activity's words (OUT-P1 S5). The contract tests gain a roster of two learners with different sets; `011`'s assembler must pass them.

**Built (OUT-2026-12-02):** `HeldOutService.held_out_for_class_in(tx, roster, arm)` (the roster de-duplicated and locked shared in ascending order, then the enrollments and the protocols read; the other arm's words come from the locked class protocol, `outcomes.class_protocol_stream`, and only when `arm` is given), `held_out_for_class(roster, arm)`, `joiner_admitted_in(tx, activity_words, learner_id)`, and `InMemoryHeldOut.held_out_for_class`; the rules are `domain/class_held_out.py` (`class_held_out_words`, `grown`, `plan_conflicts`, `joiner_admitted`). Contract tests: `test_held_out_port_contract.py` (the class query's shape and behaviour), `test_class_assembler_contract.py` (add `011`'s factory to `FACTORIES`). **Not built**: the synchronous PostgreSQL implementation (with T041).

`ItemRef` is `curriculum.contracts.ItemRef` (re-exported). The result is the words that the learner's lessons must not include in the plan or
say: the held-out set U of the learner's arm until the delayed test is complete, plus the taught set T once the learner's delay window
is open (OUT-P1 S1); **empty** for a learner who is not enrolled, who withdrew or who completed the delayed test (OUT-D16), and for a
protocol that is not locked. It is a pure read of the enrollment: **nothing is cached** by an implementation (a cached set is the
counterexample to induction of OUT-P1).

- `tx` (amended OUT-2026-11-29, additive; `001`'s [ports.md](../../001-tutoring/contracts/ports.md) lists the call without it): the
  platform's transaction handle (`family.contracts.Tx`). A caller that has one passes it, so that an implementation over PostgreSQL reads
  the enrollment, and takes the child's row lock `FOR SHARE`, **in the lesson's start transaction** (OUT-P1 S1: the delay-window job takes
  the same lock `FOR UPDATE` before it opens the window, so a lesson either reads the set before the window opens and is ended by the job,
  or waits and reads the set that includes T). A caller without one gets a read of its own.
- Built: `application.held_out.HeldOutService` (`async held_out_in(tx, learner_id)` in the caller's outcomes transaction, `async
  held_out(learner_id)`), and `adapters.memory.InMemoryHeldOut`, the synchronous port over the in-memory store.
- **Not built, and what `001` needs**: a synchronous `HeldOutPort` over PostgreSQL that reads `outcomes.enrollment_state` through the
  `tx` it is handed (the assembler's port is synchronous, `HeldOutService` is async). It needs no new rule: the read is the one
  `held_out_refs(protocol, enrollment)` makes, the locking is `lock_child(exclusive=False)`.

**The port's own contract** (`tests/contract/outcomes/test_held_out_port_contract.py`, `FACTORIES`): the module offers `HeldOutPort` under both names and `curriculum.contracts.ItemRef`; the port is a synchronous query of a learner with an optional transaction; an implementation is empty for a learner who is not enrolled and while the protocol is not locked, gives `U`, adds `T` once the delay window is open, is empty again for a child who withdrew or completed, and caches nothing. The in-memory implementation passes, and the real one over PostgreSQL adds its factory.

**The assembler's duties (contract tests `tests/contract/outcomes/test_assembler_contract.py`, `FACTORIES`)**: `001`'s lesson assembler
reads `held_out` in the start transaction; plans only words outside the set; freezes the set into the session as `heldOut` and puts it
into `SessionStarted@v1` (`held_out_refs`); and its concealment never lets a held-out word be said, whatever the utterance, one held-out
word spoiling a sentence of several. `001`'s real assembler adds its factory to `FACTORIES`; the reference assembler of the tests passes
today.

## 2. What outcomes asks of its neighbours (`application/ports.py`)

| Port | From | What a real implementation must provide |
|---|---|---|
| `LessonIndex.sessions(tx, child_id, since)` | `001` | The learner's lessons that are open (paused included), or closed at or after `since`, **read in the caller's transaction** (OUT-I4 S3), each as `SessionFact(session_id, words, concealed, started_at, closed_at)`: `words` the item ids of the frozen plan's objectives and steps, `concealed` the item ids of the `heldOut` frozen into it. An index that cannot be read raises, and nothing is administered |
| `LessonControl.end_session(session_id)` | `001` | `EndSession(ProtocolWindow)` for an open or paused lesson, idempotent, with a typed result: `ENDED`, `ALREADY_CLOSED` or `FAILED` (never an exception that escapes). The window opens only when no lesson remains that could say a taught word (OUT-P1 S3, OUT-D22) |
| `ExpressiveMatcher.grade(transcript, item)` | `001` (TUT-D18) | The deterministic grade of an expressive answer against the item: `CORRECT`, `INCORRECT` or `DOUBTFUL` (a doubtful one never counts as learned and goes to a blind educator) |
| `ChildGateReader.token(child_id)` | `004` | The child gate's `GateToken` for the child, read in the caller's transaction under the gate's share lock (FAM-P1); the enrollment needs `consent_granted`, the scopes and `consent_epoch`. **The real adapter** over `family.contracts.ChildGate.token(tx, child_id)` (synchronous, with `004`'s own `Tx`) must keep the gate row `FOR SHARE` until the outcomes transaction has committed, as `progress/adapters/family.py`'s `FamilyGate.share` does for `progress`: a read that lets the lock go first leaves a window in which a revocation commits between the read and the write. The port as built has no way to say when the outcomes transaction ends, so the adapter either owns that lifetime (a `share(child_id)` context around the unit of work, the way `progress` does) or the services are changed to take one |
| `ExternalFacts.lessons / latencies_ms / incidents(participants)`, `reviews()` | `001`, `005`, `007` | The pilot's lesson rows (`end_kind`, flags), turn latencies, incidents and the educator-reviewed batches, keyed by **participant key**: the argument maps each enrolled child id to its key, and a row must carry the key, never the child id; a lesson's `end_kind` is `EndKind.of_lifecycle(status, reason)` of its `SessionClosed@v1` (a reason it does not know is none: report it, never guess) |
| `CostExports.lines(start, end)` | `009` (PLT-D14) | The platform's cost lines by route and processor for the pilot's days, in integer micro-dollars, each with a category (`model`, `speech`, `infrastructure` are the product's variable cost; any other is reported, not counted) |
| `AnalysisPort.digest`, `run(request)` | this context | `adapters.pinned_analysis.PinnedAnalysis` over `analysis/`: a pure function with a digest of its code (OUT-I5 S2) |
| `CapabilityReports.report()`, `ReleaseVerdicts.verdict()` | `007` | The technical track's benchmarks (partner, configuration hash, metric, value, passed) and the signed release verdict (build digest, passed, hard assertions, rubric floors, safety signed), for the evidence package; absent is reported as "not provided", never guessed. **Built over `007`'s published types** (`adapters/evaluation.py`, `tests/contract/outcomes/test_evaluation_mapping.py`): `release_verdict(RunReport)` (none while the run has no verdict), `capability_report(CapabilityRow...)`, `review_row(ReviewSummary)` and `critical_incidents(ReviewSummary...)` (one critical failure for each item in which an educator found one, SC-OUT-7), and the two adapters `EvaluationReleaseVerdicts` and `EvaluationCapabilityReports`, which take a function that gives the latest report or rows (the composition root makes it from `007`'s services) |

**The class pilot's ports (OUT-2026-12-02, `application/ports.py`)**: `ClassSessions.session(class_id) -> ClassSessionFact | None` (`011`: the plan's words, the held-out refs frozen into the class, the times and the roster with when each child joined and left) and `ClassSummaries.summaries(class_ids) -> tuple[ClassSummary, ...]` (the class-level rows: counts, codes and times, never a word of a child). Fakes: `tests/integration/outcomes/class_fakes.py`; contract tests `test_class_ports_contract.py`. `adapters/facilitation.py` reads `011`'s class stream through `arkacademy.facilitation.contracts.decode_event` (`session_fact`, `summary`; tests `test_facilitation_events.py` with `011`'s own factories). **What `011` does not give yet (reported)**: the held-out refs frozen into the class (`ClassOpened` has none: until it does, the adapter conceals nothing, which postpones a delayed item and never hastens it), the payload builders of `facilitation.session`, latencies (`009`) and the resolution of alerts (`005`); the on-plan time is this context's definition (the session less the episodes from a drift signal to its clearing).

`AssessmentPort` and `CurriculumPort` are `003`'s (`curriculum.contracts`); `Clock` and `IdGenerator` are the shared kernel's.

**What `AssessmentAssets` does not give** (reported to `003`; nothing here widens its types): (1) the instruction a child hears for a *receptive* item: only the expressive description is an asset (`prompt`), so the receptive instruction is a draft English template (`RECEPTIVE_PROMPT`) that names the word by the lexeme of the published item, and a Korean instruction line does not exist (OUT-D21, OUT-Q11); (2) **the second receptive set**: `003`'s reader returns one entry for each published *version* of an item, each with one four-picture set and the expressive description, so a word has one set and the protocol asks for two; the build uses the entries of the pinned version, the first `receptive_sets_per_word` of them as the receptive sets in the order the port gives them, and refuses with `assets_incomplete` when there are fewer (OUT-D29, OUT-Q13); entries of other versions are ignored, and the pinned version's missing while another is published is `assets_version_mismatch`; the expressive description is the first entry of the pinned version that has one; (3) the word's leak spec and lexeme, which
come from `CurriculumPort.items`, not from the asset. An asset that is missing, of another version, of another set, or a lesson picture
is a typed refusal of `begin` (`assets_incomplete`, `assets_version_mismatch`, `assets_wrong_set`, `lesson_pictures_in_assessment`),
and a description that says its own word is `expressive_prompt_leaks` (OUT-I2 (d)).

## 3. The lifecycle consumer (`001`'s topic `tutoring.lifecycle`)

`ExposureConsumer.handle(LifecycleDelivery(topic, event_id, learner_id, session_id, schema, at, payload))` reads one outbox row.
Deliveries arrive at least once and in any order; the ledger has set semantics (OUT-I4 A3).

| `schema` | Read | Effect |
|---|---|---|
| `SessionStarted@v1` | `payload.plan.objectives[].item_ref.item_id` (the plan's words: `001` checks that they are exactly the objectives of its steps), `payload.plan.steps[].objective.item_id` (as `001`'s encoder writes a step; `item_ref` is read as well, and a step without a word, such as a recap, has none: a word that only a step names is still exposure), `payload.held_out_refs[].item_id` (absent means none) | the lesson's words and the words it conceals, at `at` |
| `SessionClosed@v1` | nothing of the payload | the lesson's close, at `at` |
| `SessionPaused@v1`, `SessionResumed@v1` | nothing | ignored: a paused lesson is still open |
| anything else | nothing | dropped as `unknown_schema` (counted, never an exception) |

A delivery whose payload is not of this shape is dropped as `malformed`; one for a child who is not an active enrollee, or whose consent
no longer covers `research`, writes nothing (`not_enrolled`, `not_active`, `research_consent_missing`: data minimization, FAM-P1). The shapes are fixtures in `tests/fixtures/outcomes/lifecycle/*.json` (`tests/contract/outcomes/test_lifecycle_contract.py`): twelve written from [`001`'s session-events.md](../../001-tutoring/contracts/session-events.md), and six recorded on 2026-11-29 with the real encoder of `arkacademy.tutoring.contracts` (`real_*`: a start with and without held-out words, a pause, a resume, a completed close and a close by the protocol window) plus twelve derived from them for the branches of the decoder (a step naming a word that the objectives lack, once under each key, a step or an objective or a held-out reference that is malformed, null or a null entry, steps that are not objects, objectives that are not a list); the two recorded starts were recorded again after `001`'s encoder began to publish each step's objective as `o` (`item@version`) beside `objective` (the derived starts gained it in the same way): the decoder reads `objective` and ignores `o`, which names the same word, and the scan of the fixtures for an address knows an `item@version`. Replace them with rows recorded from the tutoring service when it emits them. `EndKind.of_lifecycle(status, reason)` is the mapping from a `SessionClosed@v1` to the way a lesson ended, for the real `ExternalFacts`.

## 4. Deletion: this context's entry in `004`'s manifest

`adapters/family.py` has `OutcomesPurgeTarget`, a `family.contracts.PurgeTarget` for the schema `outcomes` (`purge(child_id)`, synchronous and idempotent): it runs `outcomes.purge_child` (the child's own rows go; the register keeps the enrollment under a tombstone, OUT-D17, OUT-Q8) and **refuses unless the child gate says `Deleted`** (`PurgeRefused("not_deleted")`; a revocation removes nothing), and refuses a malformed id (`PurgeRefused("invalid")`). The deployment registers it in `family.application.purge.PurgeService`'s `targets`, with a `ChildGateReader` that can read a deleted child's token (the real adapter of T042) and the PostgreSQL store. Test: `tests/integration/outcomes/test_family_adapter.py`.

## 5. Owner-only transitions: the guards, and no performer (OUT-D24)

The lock of the pilot protocol, an enrollment, the offer's record, the acceptance import and the acceptance decision each take an
`OwnerWord` for their own action as an argument and are refused without it (`owner_word_required`). **Nothing in this package constructs
an `OwnerWord`, and nothing contacts a family, sends an offer or charges**: `tests/unit/outcomes/test_owner_only.py` scans the package
and `analysis/` and fails if a production module calls `OwnerWord(...)`, or if the package gains an entry point, a scheduler or a
network client. The owner's console that would make the word is not in this repository. The offer's wording and price are the owner's
and Ark Academy's: the record keeps `terms_ref`, a reference, never text.
