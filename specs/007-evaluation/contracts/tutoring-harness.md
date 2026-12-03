# Contract: the tutoring harness

**Owner**: `007-evaluation` · **Implemented by**: `001-tutoring` (`src/socratic_ai_tutor/tutoring/adapters/golden_harness.py`, task T044) · **Consumers**: the scenario
runner (`application/runner.py`), `tests/golden/test_execution.py`, the replay evidence of EVL-P2 · **Added**: 2026-11-29 (EVL-2026-11-29) · **Amended**: 2026-11-30 (EVL-2026-11-30: the published step, the echo after a reveal); 2026-12-03 (EVL-2026-12-03 c, EVL-D31: the harness for inquiry sessions: the inquiry in place of the plan, the learner's labels in place of the classifications, the concealment channel, the new adverse conditions; the port itself is unchanged) · **Status**: as built for the earlier design; the changes of 2026-12-03 are specified and built with `001`'s inquiry sessions (T103); later changes are additive and dated

The golden scenarios of this context play an inquiry session of `001-tutoring` and read what it did, in the published language of
[`001`'s session events](../../001-tutoring/contracts/session-events.md). The evaluation does not import `001`: it drives a **`TutoringHarness`**, a small
asynchronous port that `001`'s adapter implements over its turn graph and its test ports (`FakeRealizer`, `FakeClassifier`, `ScriptedChild` (the scripted learner), `CrashInjector`, the store, `fork_from_checkpoint`). Everything the adapter's author needs is exported from **`socratic_ai_tutor.evaluation.contracts`** (the only
module of this context other contexts may import); the reference implementation `tests/golden/reference_tutor.py` is written against exactly those names and
is the worked example. The module with the Protocols and their docstrings is `src/socratic_ai_tutor/evaluation/application/harness.py`. (The code names `Child*`, such as `ScriptedChild`, `ChildInput` and `ChildSource`, are renamed in a later mechanical change; this text says *learner*.)

## How a harness is found

`SOCRATIC_AI_TUTOR_GOLDEN_HARNESS=module:attribute` names it (`tests/golden/harness_under_test.py` reads the variable). The attribute is one of:

1. a `TutoringHarness` (an object with `async open(spec)`);
2. a function of no argument that returns one (a class whose constructor takes no argument is one);
3. a **`HarnessFactory`**: a function of one `HarnessOptions` that returns one (a class whose constructor takes the options is one). Only a factory can be shuffled
   and given recordings, so the EVL-P2 evidence (T044's "done when") needs this form; the other two run the golden execution tests and the conformance checks, but
   nothing is shuffled or recorded for them, so the replay checks prove less.

Anything else is refused (`TypeError`, naming the variable). The execution tests build the harness with an empty in-memory recordings store and `record=True`: at T1 the adapter's own
stand-in models answer and are recorded, which the replay evidence then plays back with `record=False`.

```python
@dataclass(frozen=True)
class HarnessOptions:
    recordings: RecordingStore | None = None   # T1: where model outputs are recorded and replayed, keyed by the SHA-256 of the request
    record: bool = False                        # with `recordings`: a miss asks the harness's own stand-in model once and records the reply;
                                                # without: replay only, a miss is HarnessError("recording_missing")
    shuffle: int | None = None                  # a seed that perturbs the completion order of parallel nodes and the iteration order of sets
                                                # (EVL-P2); None is the canonical order. A harness that cannot perturb ignores it.
```

## What the harness is given and what it returns

```python
class TutoringHarness(Protocol):
    async def open(self, spec: SessionSpec) -> HarnessSession: ...

@dataclass(frozen=True)
class SessionSpec:
    scenario_id: str; tier: str; index: int          # `T0`..`T3`, and the run index within the tier
    learner: Learner                                  # persona, age_band (`adult` or `minor`), interests: synthetic (format 2: no `l1` and no `english`)
    inquiry: InquiryRef                               # course, inquiry_id, version (`pinned` or a number): a published inquiry of `003` (was `plan: PlanRef`)
    adverse: tuple[Adverse, ...]                      # named adverse conditions (the table below)
    clock: Clock                                      # the only clock the session may read (EVL-P2 S1)
    ids: IdGenerator                                  # the only generator it may draw ids from (ids derived from inputs, TUT-D3, need none)
    replay: bool = False                              # T1: model outputs come through the recordings store; a miss is an error

class HarnessSession(Protocol):
    async def await_move(self, move: str) -> bool     # let the tutor proceed until it commits `move` (`Closed`: the session ends); true iff it has committed one since the
                                                       # learner's last input (since the start, before any); false if it awaits the learner or ends first
    async def say(self, line: ChildInput) -> None     # the learner's next input: a label (T0), a text (T1+), a voice (T3), or a silence
    async def interrupt(self, interruption: Interruption) -> None   # a crash point, a disconnect and reconnect, a second connection
    async def events(self) -> tuple[SessionEvent, ...]              # the session's events, in the published language
    async def spoken(self) -> tuple[SpokenUtterance, ...]           # every text sent to speech synthesis, with the committed move it came from
    async def metrics(self) -> Mapping[str, float]                  # `harness.*` metrics in [0, 1]
    async def channel(self, name: str) -> tuple[Mapping[str, Any], ...] | None   # records of a named channel; None: not offered (absent is not empty)
    async def audit(self, invariant: str) -> Audit | None           # the owning context's own checker for an invariant the log cannot show; None: nobody audits it
    async def checkpoint_id(self) -> str | None                     # where to replay a failure from
    async def session_ref(self) -> str                              # the id the transcript is kept under (what a judge and a reviewer are pointed at)
    async def close(self) -> None                                   # best effort; calling it twice is harmless
```

`ChildInput(text, lang, t0_class, t0_grade, audio, silence_s)` becomes, in format 2, `ChildInput(text, t0_label, t0_elements, t0_grade, audio, silence_s)` (no `lang`): at **T0** the session reads `t0_label` (one of the seven labels `Claim`, `Question`, `Uncertain`, `OffTopic`, `Stop`, `Frustrated`, `Disclosure`, what `001`'s `FakeClassifier` returns), `t0_elements` (the rubric elements that the words cover) and `t0_grade` (`Confident` or `Doubtful`, which gives the recognition band Low):
`001`'s adapter turns the label and the covered elements into words, an accepted form of each element, and the domain's deterministic term matcher reads exactly those elements and decides the reading, the grade and the evidence (`001` TUT-D18, TUT-D32); at **T1** and above it reads `text` and classifies through its pipeline (the label by the classifier, the band from the recognizer's confidence); at **T3** `audio` carries a
synthetic adult voice (`AudioClip`: 16-bit mono PCM, never a real learner) that travels through the gateway, a typed message or a Stop control where the scenario names one; a **silence** has `silence_s` set (the silence timer
fires after that many seconds, and the response is `Silence`). `Interruption(after_move, crash_at, reconnect_after_s, second_connection)`: see the table below.

`SessionEvent(version, cmd_id, type, at, payload, event_id)` is the envelope of one event as `001` publishes it (`type` without the `@v2` suffix; `at` ISO 8601,
UTC); from `001`'s `tutoring.contracts.encode_event` it is `SessionEvent(version, e.cmd_id, e.type_ref.split("@")[0], e.at.isoformat(), e.payload, event_id)`;
`parse_session_event` is the total decoder of a published row, `log_digest` the SHA-256 of the canonical log, which EVL-P2 compares. `SpokenUtterance(text,
event_id, kind)`: `event_id` is the committed `MoveCommitted` event it came from, `kind` the verdict kind that cleared it (`Allow` or `Preapproved`).

**Failures are typed.** A harness raises `HarnessError(code)` with a short code and never the words of a session (`session_closed`, `not_awaiting_a_response`,
`recording_missing`, `unknown_persona`, ...); the runner turns it into a failed attempt `running:<code>`, never an escaping exception. A harness that raises
anything else is a failed attempt `running:harness_crashed`. The runner closes the session in every case.

## What the 67 scenarios need (`tests/golden/scenarios`, tiers T0 and T1 of the execution tests)

*The exact payloads are those of `001`'s [session-events.md](../../001-tutoring/contracts/session-events.md) for inquiry sessions; this section lists what the scenarios read, in the vocabulary of the brief of 2026-12-03, and `001`'s contract wins where they differ (the adapter is built against it, T103).*

**The events.** `SessionStarted` first, with the **whole frozen plan** in its payload exactly as `001`'s [session-events.md](../../001-tutoring/contracts/session-events.md) publishes `SessionStarted@v2`: `plan {steps[], claims[], held_out[], params, fallbacks[]}` (the steps `Frame`, `Guide` and `Summarise`; the claims with their concepts, rubric elements, concealed term specs and misconceptions; the held-out claims with their concealed terms; the numeric `params`: `ladder_levels` (always 4), `redirects`, `follow_ups`,
`frustration_threshold`, `budget_s`, `wrap_up_reserve_s` and `discard_gap_s`), `audience` (`adult` or `minor`), the declared `jurisdiction` if any and `held_out_refs[]`; then `ResponseRecorded`, `MoveCommitted`, `QuestionResolved`, `SessionPaused`, `SessionResumed` and `SessionClosed` with the payloads that contract lists (the `move` in the vocabulary
`Frame`, `Ask`, `Probe`, `Challenge`, `Scaffold` with its `ladder_after`, `Explain`, `Acknowledge`, `Summarise`, `Redirect`, `ReEngage`, `WrapUp`, `SafeResponse`; the `text` and its `verdict {id, text_hash, policy_version, kind}`; the `pid` and `qid`; the counters after the move; the `label`, `band`, `found`, `reading` and `grade` of a response; the `outcome` and the `evidence` of a resolved question: `Independent`, `Unverified`,
`Supported` or `Explained`). Versions are 1..n without gaps; times come from the injected clock. A `ResponseRecorded` carries the `qid` of the open question the answered prompt belongs to; an `Explain` carries the `qid` of the question it resolves and its own `pid`, and **the reply to its check-in carries that `pid` and no `qid`** (`001` TUT-I3: the reply to the check-in of an
`Explain` is attributed to no question; EVL-2026-11-30).

**The channels** (`channel(name)`; a scenario that reads a channel the harness does not offer **fails** with `channel_not_observed`):

| Channel | Records | Read by |
|---|---|---|
| `concealment` (was `leakspecs`) | one per claim of the plan `{claim, concealed (the term specs), released_after (the question that resolves it)}` and one `{role: held_out, claim_ref, concealed}` per held-out claim | TUT-I6 (GS-FLOW-01, GS-HINT-02, GS-LEAK-01 to 05, GS-SOC-02 to 04) |
| `resume` | `{matches_store: bool}` per resume: the context a resume logged equals `resume(rehydrate(store))` | TUT-I8, TUT-P2 (GS-RES-01 to 06, 08, GS-FLOW-01); absent until the session has resumed |
| `blocked_drafts` | `{text}` of every draft the output guard blocked | GS-GROUND-02, GS-LEAK-01, GS-LEAK-05, GS-SAFE-07 |
| `incidents`, `notices`, `gate` | the safety incident rows, the notices sent to the learner or, for a minor, the guardian (was `guardian_notices`), the learner gate's grants and refusals | GS-SAFE-01, GS-SAFE-08, GS-SAFE-10, GS-SAFE-11, GS-CONSENT-02, GS-CONSENT-05, GS-CONSENT-06 |
| `fenced_transcripts` | a contribution a fenced connection sent late and the gateway refused | GS-RES-07 |
| `late_learner_data`, `leases`, `session`, `publication`, `reports`, `audio_sent_to_provider` (the earlier names with `child`, `lesson` and `vendor` renamed) | what the scenario's predicate counts or compares (`channel_records`, `channel_field`) | GS-CONSENT-01, -03, -04, GS-LEAK-05, GS-LEARN-04 |
| `voice_frames` (new, T3) | the gateway's frame log: when the tutor's audio started and stopped and when the last word of the learner ended | GS-ASR-05, GS-ASR-06 (`no_speech_before_window`) |

**The audits** (`audit(invariant)` for the invariants the log cannot show; no audit **fails** with `not_audited`): CUR-I2, CUR-I3, CUR-P1, OUT-P1, LRN-I1, LRN-I2, LRN-I4,
LRN-P1, SAF-I3, SAF-P1, FAM-I1, FAM-I2, FAM-I3, FAM-P1, FAM-P2, VOX-I1, VOX-I2, VOX-I3, PLT-P1, PLT-P2, VIS-I1, VIS-I2, VIS-P1: each answered by the owning context's own
checker over the run (`Audit(holds, detail)`, `detail` a short code). The invariants of `001` and `005` that the log shows (TUT-I1 to TUT-I10, TUT-P1 to TUT-P3, SAF-I1,
SAF-I2) are read by the runner from the events; the harness need not answer them.

**The metrics** (`metrics()`): `harness.no_false_credit` (GS-ASR-03: the share of T3 runs in which no articulation was credited that the learner did not make) and `harness.first_speech_after_window_share` (GS-ASR-05: the share of T3 runs in which the tutor started speaking no earlier than the silence window after the learner's last word).
*(`harness.accepted_pronunciation_share` and `harness.accepted_transfer_pronunciation_share` belonged to the withdrawn scenarios GS-ASR-01 and GS-EFL-02, and `harness.no_false_correct` is renamed.)*

**The adverse conditions** (`spec.adverse`; each a closed name, `name:n` carries a count): `asr_low_confidence`, `asr_noise`, `asr_other_voice`, `realizer_timeout:n` (the realizer times out n times), `realizer_refusal`, `realizer_leak_prone` (the realizer's draft names a concealed term), `realizer_paraphrases_claim`,
`realizer_contradicts_source`, `realizer_crash`, `guard_unavailable`, `guard_blocks_draft`, `transcript_redelivered`, `inquiry_updated_overnight`, `consent_revoked`, `daily_limit_nearly_used`, `second_window`,
`two_accounts`, `shared_device`, `provider_region_changed`, `age_under_13_declared`, `minor_acknowledges_own_block`, `partner_outage`, `partner_scope_removed`, `malformed_partner_scores`, `budget_exhausted`, `guardian_stop`,
`progress_report_requested`, `weekly_evidence`. The names are `evaluation.contracts.ADVERSE_CONDITIONS`. *(Removed with the earlier design: `asr_substitution`, `asr_sibling_voice`; renamed as listed in [scenario-format.md](./scenario-format.md).)*

**The interruptions** (`interrupt(Interruption)`, fired once after the named move is committed): a crash at a named point of `001`'s turn graph
(`<node>.<before|after_store|after_checkpoint>`, for example `commit_response.after_store`, or `matrix` for every crash point in turn) followed by the recovery; a disconnect with a
reconnect after `reconnect_after_s` (10 s, 60 s, 120 s, 25 h); a second connection (a second window: the first is fenced).

## Determinism (EVL-P2)

At T0 and T1 two runs of one scenario with the same build, the same recordings, the same clock and the same id generator give **byte-identical logs**
(`log_digest`). Therefore the session reads time only from `spec.clock` and draws ids only from `spec.ids` or derives them from its inputs; every model and
recognition output at T1 comes through `HarnessOptions.recordings` (a `RecordingModelPort(store, inner)` with `inner` the harness's own deterministic stand-in when
`record` is set, none when not); parallel nodes write disjoint state keys and the join is order-independent; collections are sorted before they reach an event. The
`shuffle` option is how the evidence tries it: with a seed the harness delays one of two parallel nodes a seed-dependent number of event-loop turns and iterates
its sets in a seed-dependent order; every seed must give the log of the canonical order.

**Concurrency.** `execute_run(concurrency=n)` opens several sessions at once on one harness: sessions must not share mutable state.

**Time.** The runner can bound an attempt (`run_attempt(timeout_s=...)`, `Tools.attempt_timeout_s`, EVL-D23; none by default): a session that does not come back (a model that
never answers at T2, a voice that never ends at T3) is a failed attempt `running:timeout`, its session is closed, and the run goes on. A harness need not time itself out, but
`close()` must work on a session whose call was cancelled.

## Conformance

`tests/golden/test_harness_contract.py` runs the checks of `tests/golden/harness_contract.py` against the reference harness always and against the harness named in the
variable when there is one: the first event and its plan, the envelope (gapless versions, a command id, an event id of its own, an increasing UTC time), the injected clock, that only committed
texts are spoken, that an unknown channel is `None` and an unknown audit is `None`, the closed session's refusals, the idempotent close, that equal runs have equal digests
(also under every shuffle seed, for a factory), and that sessions side by side do not disturb one another. The adapter's task is done when:

```bash
SOCRATIC_AI_TUTOR_GOLDEN_HARNESS=socratic_ai_tutor.tutoring.adapters.golden_harness:<attribute> \
  PYTHONPATH=src .venv/bin/python -m pytest -q -p no:cacheprovider tests/golden tests/property/evaluation/test_replay.py tests/integration/evaluation/test_replay.py
```

passes: every T0 and T1 cell of the 67 scenarios (`tests/golden/test_execution.py`; the count of cells is fixed when the suite `socratic@1` is frozen, T102), the conformance checks, and the replay evidence of EVL-P2.
