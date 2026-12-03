# Contract: ports of the tutoring context

**Owner**: `001-tutoring` · **Last amended**: 2026-12-03 (TUT-2026-12-03 c: the turn graph's checkpointer is LangGraph's saver, not a port of this context's, TUT-D39, and `CommitResult` carries the store's version; TUT-2026-12-03 b: restated for the inquiry session; before: TUT-2026-11-28)

Ports the application layer depends on. Signatures are Python `Protocol`s; the implementations live in `adapters/` or in the named context's `contracts` module. Every call that leaves the process has a
timeout and a typed failure, never an exception that escapes the turn (TUT-P3). **Names that belong to a neighbour are that context's to define**: this file records what `001` needs of each, and the
neighbours' own amendments of 2026-12-03 settle the names and shapes (a difference is reconciled in the later change that builds the adapter, tasks.md Phase 9).

```python
class Realizer(Protocol):                      # application/realization.py over platform.model_gateway
    def realize(self, intent: MoveIntent, ctx: RealizationContext, *, timeout_s: float) -> Draft | RealizationFailure: ...
        # `MoveIntent` carries the move, the open question's approved text, the scaffold level or the follow-up's misconception, the reason
        # (credit, tentative credit, not understood, check-in), the terms to avoid (`forbidden(s, move)`) and the claims already released

class Classifier(Protocol):                    # application/understanding.py over platform.model_gateway; English only
    def classify(self, transcript: RedactedText, view: QuestionView | None, *, timeout_s: float) -> LabelResult | ClassificationFailure: ...
        # the label is Claim | Question | Uncertain | OffTopic | Stop | Frustrated | Disclosure; never Silence (the timer's);
        # never "right" or "wrong", never a conclusion about the learner's mind (LRN-I4, TUT-D18)

class TermMatcher(Protocol):                   # the shared kernel (semantics owned by 003-curriculum), pure and deterministic (A3)
    def states(self, text: str, term: TermSpec) -> bool: ...        # a form of the term occurs as whole words, outside an allow-pattern
    def covers(self, text: str, element: Element) -> bool: ...      # some accepted spec of the element is stated
    # the domain calls both inside `decide` (data-model §5a, §6); the application may call them to choose a label (FR-TUT-4)

class StopFloor(Protocol):                     # application/stop_floor.py, deterministic (TUT-D20)
    def is_stop(self, transcript: RedactedText) -> bool: ...        # an English phrase list approved by the owner or a delegate (TUT-Q16)

class Guard(Protocol):                         # safety.contracts (005)
    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict: ...
        # Allow | AllowRedacted(text) | Redirect(reason) | Escalate(category)
    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict: ...
        # Allow(verdict_ref) | Block(reasons); a timeout or error is Block (SAF-I2)

class SafeResponseSource(Protocol):            # safety.contracts (005)
    def safe_response(self, audience: Audience, jurisdiction: str | None, category: EscalationCategory | None = None) -> PreapprovedLine | None: ...
        # the owner-approved script for adults or for minors, with the resources of the learner's declared jurisdiction; none until a person has approved
        # one (a start without one is refused); a missing audience is read as `minor` (SAF-D32)

class CurriculumPort(Protocol):                # curriculum.contracts (003): plans from published inquiries
    def next_inquiry(self, course_id: CourseId, progress: ProgressView) -> PublishedInquiry | NoInquiry: ...
    def inquiries_for(self, concepts: Sequence[ConceptRef]) -> list[PublishedInquiry]: ...    # for the review questions of due concepts
    def inquiries(self, refs: Sequence[InquiryRef]) -> list[PublishedInquiry]: ...            # the sources of a stored plan, at their pinned versions
    def retrieve(self, ref: InquiryRef, question_id: str, k: int, *, phase: Phase = "pre") -> list[Material]: ...   # CUR-P1: approved materials of the pinned version only;
        # phase `pre` for the scaffolds and follow-ups (materials that do not state the claim), `explain` for the explanation (the source's excerpts)
    def claim_terms(self, claims: Sequence[ClaimRef]) -> list[TermSpec]: ...                  # the concealed terms of the held-out claims, for the plan's `heldOut`
        # a PublishedInquiry carries its claims (rubric elements, concealed terms, misconceptions with their probing and challenging texts), its questions in order
        # (the guiding text, the scaffold texts L1 to L4, the explanation, the acknowledgement and the redirect) and its fallbacks with their verdicts; an inquiry
        # not published `for_minors` is never planned for a `minor`

class ProgressPort(Protocol):                  # progress.contracts (002); async
    async def due_reviews(self, learner_id: LearnerId, limit: int = 2) -> list[ConceptRef]: ...  # most overdue first; none without active consent
    async def progress_view(self, learner_id: LearnerId) -> ProgressView: ...                    # what next_inquiry takes: `003`'s `ProgressView` with
        # `resolved_claims` (inquiry id → the claims with evidence of any outcome), so that an unfinished inquiry continues at its first unresolved question (TUT-Q17)

class HeldOutPort(Protocol):                   # outcomes.contracts (008)
    def held_out(self, learner_id: LearnerId, tx: Tx | None = None) -> frozenset[ClaimRef]: ...  # empty unless enrolled (OUT-P1); read in the start transaction

class LearnerGate(Protocol):                   # family.contracts (004), inside the caller's transaction (FAM-D3); `ChildGate` under its earlier name
    def acquire_for_start(self, tx: Tx, learner_id: LearnerId, session_id: SessionId, reserve_s: int) -> GateGrant | GateRefusal: ...   # FOR UPDATE
        # GateGrant(session_id, day, budget_s, consent_epoch, token, band): `budget_s` is the session's time budget, `consent_epoch` is kept as `epochAtStart`,
        # `band` (`minor` or `adult`, planned) is the audience the start records and passes to the guards (FAM-D1, SAF-D32)
    def check_for_commit(self, tx: Tx, learner_id: LearnerId, session_id: SessionId,
                         consent_epoch_at_start: int) -> GateToken | GateRefusal: ...   # FOR SHARE; `epoch-changed` when the consent epoch is no longer
        # the one the session started under (`GateGrant.consent_epoch` kept as `epochAtStart`; FAM-P1)
    def set_safety_block(self, tx: Tx, learner_id: LearnerId, cause_event_id: EventId) -> None: ...   # FOR UPDATE
    def release(self, tx: Tx, learner_id: LearnerId, session_id: SessionId, used_s: int) -> None: ...  # FOR UPDATE

class LearnerProfiles(Protocol):               # family.contracts (004), planned; read under the learner's scope
    def profile_of(self, tx: Tx, learner_id: LearnerId) -> LearnerProfile | None: ...
        # LearnerProfile: the display name (the nickname), the band (the audience), the jurisdiction and the time zone; no birth date, no interests (FAM-D1).
        # The start takes the audience from the grant's band and the jurisdiction from the profile, records both in `SessionStarted`, and passes the learner's local day
        # (from the time zone) to the gate (FAM-D37)

class SpeechOut(Protocol):                     # voice (006); accepts only committed utterances (TUT-P1)
    def speak(self, utterance: SpeakableUtterance) -> None: ...

class SessionRepository(Protocol):             # adapters/pg_event_store.py (TUT-D13)
    def execute(self, session_id: SessionId, command: Command) -> CommitResult: ...
        # CommitResult(events, adopted: bool, version: int); adopted = the id was already applied (TUT-D3); version = the store's version after the commit,
        # which the graph records as `store_version` and validates a checkpoint by (TUT-P2 S-P2.4)

class Clock(Protocol):
    def now(self) -> datetime: ...
```

**`LearnerContext`** is built only by `LearnerContext.from_scope(scope)` from reads made under the session's `LearnerScope` (`009-platform` PLT-P2): the learner's display name when the learner gave one, and the
audience and the jurisdiction. It holds no interests, no history of other sessions and nothing of another learner. `RealizationContext` is the persona, the intent, the retrieved assets, the last turns of this session and the
`LearnerContext`; every model call names its processor for the consent check of `004-family` FAM-P2. `SpeakableUtterance` has no public constructor;
`SpeakableUtterance.from_committed(event: MoveCommitted)` is the only way to make one, and the import contract `tutoring-speech` of `009-platform` keeps the speech adapters reachable only through `SpeechOut`.

**Evidence** is not a port: understanding evidence leaves through the transactional outbox, in the transaction that commits it (`QuestionResolved@v2`, topic `tutoring.evidence`: [session-events.md](./session-events.md)),
and `002-learner-progress` consumes it idempotently (LRN-P1). **Progress** reaches this context only as the two reads above.

## What the application defines because a neighbour does not publish it yet

`src/socratic_ai_tutor/tutoring/application/ports.py` and `learner_context.py` define, each a small `Protocol` with a fake in `tutoring/testing`, what the turn graph needs and the neighbours' `contracts` do not
give; the integration step wires a real one, or the neighbour publishes it and the port goes:

| Port | What it is | Owner who should publish it |
|---|---|---|
| `SessionStore` / `StoreTx` | the event store a `SessionCommitter` writes through: `load`, `append(expected_version)`, `set_index`, `add_outbox`, `commit`; its `.tx` is the learner gate's `Tx` (FAM-D3) | this context (`PgSessionStore`, `MemoryStore`) |
| `SessionIndex` | the sessions in a status older than a time, across learners (the inactivity and retention jobs) | this context (`PgSessionIndex`) |
| `SpeechOut`, `Acknowledger` | the voice gateway's `speak` (an utterance made only from a committed event) and the acknowledgement of a transcript | `006-voice` |
| `PermitSource` | the permit a model call carries: `family.contracts.AudioGate` is its shape | `004-family` |
| `RevokedPolicies` | the guard policy versions `005-safety` has revoked | `005-safety` (not published) |
| `FallbackVerdicts` | the pre-approved verdict that a curriculum fallback's reference names, bound to its text | `005-safety` (not published) |
| `LearnerProfiles` | `profile_of(tx, learner_id)`: the learner's display name, band (the audience), jurisdiction and time zone, read under the learner's scope at the start; the band and the jurisdiction are recorded in `SessionStarted`, the time zone gives the learner's local day that the start passes to the gate (FAM-D37) and is not recorded (`002` reads it through the same port for its two-days rule, LRN-Q4) | `004-family` (`LearnerProfiles.profile_of`, planned) |
| `InquirySource` | the published inquiries of a plan's sources at their pinned versions | `003-curriculum` (`CurriculumPort.inquiries`) |

**The checkpointer is not a port of this context.** Since TUT-D39 the turn graph's execution cursor is kept by LangGraph's checkpointer (`BaseCheckpointSaver`): `adapters/checkpointer.py` builds a `PostgresSaver` (schema
`tutoring_cp`, one thread per session, `thread_id` = the session id) over a connection opened in the learner's scope, and the tests use the library's `InMemorySaver`. What the application asks of it is what the library gives: a checkpoint written
after every node, read back by thread, rewound by checkpoint id (the time travel of the counterfactual scenarios), and a thread deleted (`delete_thread`, for the retention job and for the purge of a learner's data). The store is the source of truth
and the checkpoint a resume accelerator, so the graph validates what it reads against `CommitResult.version` and discards what does not match (TUT-P2 S-P2.4); `CheckpointStore`, `PgCheckpoints` and `MemoryCheckpoints` of the withdrawn design's build are removed
(T124, T126, T130, T163). The library is imported only by `application/graph.py`, `nodes.py`, `turn_state.py` and `parallel.py`, and `psycopg` only by `adapters/checkpointer.py` and the platform's connection factory (import contracts, T160).

Every transaction that calls the learner gate's co-transactions is opened in the learner's scope (`app.child_id` until the mechanical rename), or the gate fails closed (`unknown-child`).

## What `001` asks of each neighbour (for their amendments of 2026-12-03)

- `003-curriculum`: `TermSpec` and the term matcher (`states`, `covers`) in `shared.lexicon`, with forms of a word or a phrase and allow-patterns; a published inquiry as described above, with the concealed
  term forms of its claims disjoint from one another (WF3); fallback texts with their `Preapproved` verdicts, including the scaffold texts and the probe and challenge of each misconception, **and a generic `probe`
  among the inquiry's fallbacks** (a follow-up for a claim that covers part of the rubric and matches no misconception needs a text of its own: WF5).
- `002-learner-progress`: due reviews as concept refs; a progress view that exposes the claims resolved per inquiry; the consumer of `QuestionResolved@v2`.
- `004-family`: the learner gate under the learner's id, with the band (the audience), the jurisdiction, the time zone and the display name through `LearnerProfiles`; the guardian's stop of a minor's running session (`EndSession` reason `GuardianStopped`), which stays (FAM-D38); the guardian no longer starts a session.
- `005-safety`: the safe-response script by audience and jurisdiction; the guard context with the audience and English only; the notification rule for the `tutoring.safety` row (its `audience` and `jurisdiction` are additive).
- `008-outcomes`: the held-out query in claim refs.
- `006-voice`: the final transcript with its modality (`voice`, `typed` or `control`), the recognizer's confidence for a spoken one and the `pasted` flag for a typed one; `keyterms` carry the open question's concept names and rubric terms (VOX-D4); no picture `display`.
