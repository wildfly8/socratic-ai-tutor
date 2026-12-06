# Contract: learner progress (the evidence it consumes and the language it publishes)

**Owner**: `002-learner-progress` · **Consumers**: `001-tutoring` (due reviews and the progress view), `004-family` (the report, served to the learner and, for a minor, to the guardian), `003-curriculum` (the `ProgressView` it takes) · **Last amended**: 2026-12-03 (LRN-2026-12-03 c: built, the status below; before: LRN-2026-12-03 b, new file; the earlier language was in `progress/contracts/__init__.py` and in spec.md)

**Status**: built (LRN-2026-12-03 c, T063). The module `progress.contracts` holds the types below and nothing of the earlier language: `WordProgress`, `DatedWord`, `GuardianReportView`, `GuardianReports`, `Language`, `WordStateName` and `ItemRef` are gone (`tests/contract/progress/test_conformity.py`
checks that, and that the types agree with `003`'s `ConceptRef`, `ClaimRef` and `ConceptLabels`). The report's audience is `Audience = "learner" | "guardian"` (an unknown one is `UnknownAudience`); there is no language. Names that `001`, `003` and `004` must adopt are confirmed by their owners in
their own amendments; the files outside this context that still use the earlier names are listed in tasks.md T067.

## 1. What this context consumes

| From | What | Where it is defined |
|---|---|---|
| `001-tutoring` | `QuestionResolved@v2` on the topic `tutoring.evidence` (not `Unfinished`); `SessionClosed@v2` on `tutoring.lifecycle` (`SessionStarted@v2`, `SessionPaused@v2` and `SessionResumed@v2` travel on the same topic and are ignored here); every outbox row carries the envelope and the learner id | [session-events.md](../../001-tutoring/contracts/session-events.md) |
| `004-family` | the learner gate (`LearnerGate.token`, `FOR SHARE`, status and scope), the `family.deletion` event through `PurgeTarget`, and the learner's declared time zone (FAM-D37) through a port that `004` publishes (LRN-Q4) | `family.contracts` |
| `003-curriculum` | `ConceptRef`, `ConceptLabels` (the labels of concepts for the report's text), and the shape of `curriculum.contracts.ProgressView` | [curriculum-api.md](../../003-curriculum/contracts/curriculum-api.md) |
| `009-platform` | the outbox relay, the database, the scheduler | `platform.outbox`, `platform.db`, `platform.contracts.jobs` |

**What progress requires of `001`'s events** (so that the mapping of data-model §4 is total): on every `QuestionResolved@v2` that is not `Unfinished`, a non-empty `concepts[]` of concept ids, a `claim {inquiry_id, version, claim_id}` and an `evidence` of `Independent`, `Unverified`,
`Supported` or `Explained`, decided by `001`'s domain (TUT-I7); on every `SessionClosed@v2`, `status` and `active_s` (its `reason`, `LearnerStopped` and the others, is read by no one here: a stop, a budget end, a safety end and a revocation are all `Ended`); on every row, the `learner_id`, the `event_id` and the `at` time. Progress never asks for a transcript, a classification, a grade or a scaffold level, and drops them if
they come.

**Delivery**: at least once, in any order, possibly duplicated (the relay, A3 of invariants.md); the consumer is idempotent by `(event_id, concept_id)` for evidence and by `event_id` for session facts, and applies an event wholly or not at all (A5).

## 2. What this context publishes (`progress.contracts`)

Plain immutable data and `Protocol`s; the module imports the standard library, the shared kernel and the contracts of the contexts it conforms to (`curriculum.contracts`).

```python
@dataclass(frozen=True)
class ConceptProgress:
    concept_id: str
    inquiry_id: str                        # the inquiry and version in which the concept was last met, as `001` carries them on a claim
    inquiry_version: int
    state: Literal["Met", "Practicing", "Understood"]
    confidence: Literal["low", "high"]     # derived (LRN-D15); a concept with evidence is never "none"
    box: int                               # Leitner box 1 to 5
    last_at: datetime                      # UTC: the time of the last evidence
    next_review_at: datetime               # UTC

@dataclass(frozen=True)
class ProgressView:
    learner_id: str
    concepts: tuple[ConceptProgress, ...]                  # the concepts with evidence, by concept id
    resolved_claims: Mapping[str, tuple[str, ...]]         # inquiry id -> the claim ids the learner has evidence for, whatever the outcome

    def concept(self, concept_id: str) -> ConceptProgress | None: ...
    def met(self) -> frozenset[str]: ...
    def understood(self) -> frozenset[str]: ...
    def for_curriculum(self) -> CurriculumProgressView: ...   # curriculum.contracts.ProgressView: resolved_claims and met_concepts, ids only

class ProgressPort(Protocol):                       # what 001's session assembly reads (001's ports.md)
    async def due_reviews(self, learner_id: str, limit: int = 2) -> list[ConceptRef]: ...   # most overdue first; none for a learner whose consent is not active
    async def progress_view(self, learner_id: str) -> ProgressView: ...                      # empty for a learner whose consent is not active

DueReviews = ProgressPort                           # the name some relation tables use for the same port

@dataclass(frozen=True)
class DatedConcept:
    concept_id: str
    day: date                                       # the learner's local day

@dataclass(frozen=True)
class ReportView:
    """What a report states, and nothing else: no feeling, attention, effort, difficulty, comparison, score, percentage, ranking, streak or
    text that a model wrote (LRN-I4). The fields are those of the report the progress context stores, fact for fact."""
    learner_id: str
    cut_off: int
    period: ReportPeriodView | None                 # the sessions and minutes are those of this period; none: the whole history
    met: tuple[DatedConcept, ...]
    articulated: tuple[DatedConcept, ...]           # concepts put into the learner's own words (an independent articulation), with the first such day
    understood: tuple[str, ...]
    sessions_completed: int
    active_minutes: int                             # whole minutes

Audience = Literal["learner", "guardian"]

class LearnerReports(Protocol):                     # what 004's learner screen and guardian portal serve
    async def view(self, scope: LearnerScope | GuardianScope, learner_id: str, period: ReportPeriodView | None = None) -> ReportView: ...
        # raises ScopeError for a learner who is not in the scope: the learner themself, or the guardian of a minor
    async def text(self, scope: LearnerScope | GuardianScope, learner_id: str, audience: Audience, period: ReportPeriodView | None = None,
                   name: Nickname | None = None) -> str: ...
        # the same report from the fixed English templates (LRN-D6); the guardian's copy names the learner
```

`ConceptRef` is `curriculum.contracts`' (progress conforms to it). The scopes are `009-platform`'s (`shared.scope`, PLT-P2): a learner reads only their own report and a guardian only the report of a minor in their scope; any other request is `ScopeError` and the report
service is not even called. A learner whose consent is not active is served nothing (FAM-I3, FAM-P1).

## 3. Rules

- **No model on the report path** (LRN-I4 S4.3): the text is a fixed template over the typed fields, and `progress` may not import the model gateway (an import-linter contract).
- **Closed fields**: a consumer receives the typed fields above and no free text; a field that states a feeling, a score or a comparison does not exist and cannot be added without an amendment that re-proves LRN-I4.
- **Ids only across contexts**: `for_curriculum()` gives `003` concept and claim ids and nothing about the learner (no state, no time, no box).
- **A concept without a label** is left out of a report's text and no text is made for it (`ConceptLabels` answers only for published concepts).
- **Additive change**: a new optional field in the same type; anything else is a new type and an amendment of the consumers.
