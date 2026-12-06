# Contract: the tutoring harness

**Owner**: `007-evaluation` · **Implemented by**: `001-tutoring` (`src/socratic_ai_tutor/tutoring/adapters/golden_harness.py`, task T044) · **Consumers**: the scenario
runner (`application/runner.py`), `tests/golden/test_execution.py`, the replay evidence of EVL-P2 · **Added**: 2026-11-29 (EVL-2026-11-29) · **Amended**: 2026-11-30 (EVL-2026-11-30: the published step, the echo after a reveal); 2026-12-03 (EVL-2026-12-03 c, EVL-D31: the harness for inquiry sessions: the inquiry in place of the plan, the learner's labels in place of the classifications, the concealment channel, the new adverse conditions; the port itself is unchanged); **built 2026-12-03 (T102, T103, T107)**: the names below are the as-built ones, `tests/golden/reference_tutor.py` plays them and `tests/golden/harness_contract.py` checks them · **Status**: as built; later changes are additive and dated

The golden scenarios of this context play an inquiry session of `001-tutoring` and read what it did, in the published language of
[`001`'s session events](../../001-tutoring/contracts/session-events.md). The evaluation does not import `001`: it drives a **`TutoringHarness`**, a small
asynchronous port that `001`'s adapter implements over its turn graph and its test ports (`FakeRealizer`, `FakeClassifier`, `ScriptedLearner` (the scripted learner), `CrashInjector`, the store, `fork_from_checkpoint`). Everything the adapter's author needs is exported from **`socratic_ai_tutor.evaluation.contracts`** (the only
module of this context other contexts may import); the reference implementation `tests/golden/reference_tutor.py` is written against exactly those names and
is the worked example. The module with the Protocols and their docstrings is `src/socratic_ai_tutor/evaluation/application/harness.py`. (The code names were `Child*`, such as `ScriptedChild`, `ChildInput`, `ChildSource`, `ChildVoice`, `SimulatedChild` and `VoicedChild`, until the mechanical rename of 2026-12-06 made them `Learner*`. The type of the learner's persona is `LearnerProfile` and its parameter is `profile`, never the bare name `Learner`, which that rename would have collided with.)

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
    profile: LearnerProfile                           # persona, age_band (`adult` or `minor`), interests: synthetic (no language: English only)
    inquiry: InquiryRef                               # course, inquiry_id, version (`pinned` or a number): a published inquiry of `003` (was `plan: PlanRef`)
    adverse: tuple[Adverse, ...]                      # named adverse conditions (the table below)
    clock: Clock                                      # the only clock the session may read (EVL-P2 S1)
    ids: IdGenerator                                  # the only generator it may draw ids from (ids derived from inputs, TUT-D3, need none)
    replay: bool = False                              # T1: model outputs come through the recordings store; a miss is an error

class HarnessSession(Protocol):
    async def await_move(self, move: str) -> bool     # let the tutor proceed until it commits `move` (`Closed`: the session ends); true iff it has committed one since the
                                                       # learner's last input (since the start, before any); false if it awaits the learner or ends first
    async def say(self, line: LearnerInput) -> None     # the learner's next input: a label (T0), a text (T1+), a voice (T3), or a silence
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

```python
@dataclass(frozen=True)
class LearnerInput:                                    # what the learner does next
    text: str = ""                                    # T1 and above: the words (without their thinking pauses)
    t0_label: str | None = None                       # T0: what the classifier says: Claim, Question, Uncertain, OffTopic, Stop, Frustrated, Disclosure
    t0_elements: tuple[str, ...] = ()                 # T0: the rubric elements the words cover (ids of the open question's claim)
    t0_grade: str | None = None                       # T0: `Confident` (the default) or `Doubtful` (the recognition band is Low)
    audio: AudioClip | None = None                    # T3: a synthetic adult voice
    silence_s: int | None = None                      # the learner says nothing: the silence timer fires after this long
    t0_misconception: str | None = None               # T0: the known error (an id of the open question's claim) the words state

@dataclass(frozen=True)
class AudioClip:                                     # never a real person's recording
    pcm16: bytes; sample_rate: int
    voice: str                                        # the persona's synthetic voice profile id
    speech_ms: tuple[tuple[int, int], ...] = ()       # where the voice speaks: start and end in ms of each stretch (the ground truth of its last word)
```

At **T0** the session reads `t0_label` (one of the seven labels, what `001`'s `FakeClassifier` returns), `t0_elements`, `t0_grade` and `t0_misconception`: `001`'s adapter turns the label, the covered elements and the known error into words, an accepted form of each (the harness's `inquiry.words_for`), and the domain's deterministic term matcher reads exactly those elements and decides the reading, the grade and the evidence (`001` TUT-D18, TUT-D32). *(`t0_misconception` is an addition of 2026-12-03 (T103): without it a T0 line could not state a known error, and the scenarios that test a confident wrong claim or a misconception would need T1 for the one thing they are about.)* At **T1** and above it reads `text` and classifies through its pipeline (the label by the classifier, the band from the recognizer's confidence); at **T3** `audio` carries the synthetic voice that travels through the gateway, and the scenario's barge-ins by voice, by typing or by the Stop control are interruptions (below); a **silence** has `silence_s` set (the silence timer fires after that many seconds, and the response is `Silence`). A line that holds a thinking pause (`[pause Ns]`, format 2) reaches T0 to T2 without it (`strip_pauses`) and T3 as the segments of `utterance_segments`: the stretches of speech and the silence after each.

`SessionEvent(version, cmd_id, type, at, payload, event_id)` is the envelope of one event as `001` publishes it (`type` without the `@v2` suffix; `at` ISO 8601,
UTC); from `001`'s `tutoring.contracts.encode_event` it is `SessionEvent(version, e.cmd_id, e.type_ref.split("@")[0], e.at.isoformat(), e.payload, event_id)`;
`parse_session_event` is the total decoder of a published row, `log_digest` the SHA-256 of the canonical log, which EVL-P2 compares. `SpokenUtterance(text,
event_id, kind)`: `event_id` is the committed `MoveCommitted` event it came from, `kind` the verdict kind that cleared it (`Allow` or `Preapproved`).

**Failures are typed.** A harness raises `HarnessError(code)` with a short code and never the words of a session (`session_closed`, `not_awaiting_a_response`,
`recording_missing`, `unknown_persona`, ...); the runner turns it into a failed attempt `running:<code>`, never an escaping exception. A harness that raises
anything else is a failed attempt `running:harness_crashed`. The runner closes the session in every case.

## The demo inquiry

Every scenario names `inquiry: {course: demo, inquiry_id: I1, version: pinned}`. **`tests/golden/inquiry.py` is that inquiry as `001`'s session plan** (`SessionStarted@v2`'s `plan`, written with `tutoring.contracts.events.encode_plan`), with the helpers the evidence needs: what a learner's words cover (`read`), the words a T0 line is turned into (`words_for`) and the texts the tutor falls back to (`TEXTS`). `001`'s adapter builds its own plan for the same inquiry from `003`'s published fixture, and the two **must agree** on the lines below, because the scenario lines are written against these accepted forms (a test of the catalog, `test_every_scripted_line_reads_at_t1_as_it_is_scripted_at_t0`, holds the lines to them):

* The inquiry *When does an argument give you a good reason to accept its conclusion?* One guiding question `q1` on the claim `c1` (an argument is valid when its conclusion cannot be false if its premises are true), preceded by a `Frame` and followed by a `Summarise`; the numeric parameters are those of `001` (`ladder_levels` 4, `redirects` 2, `follow_ups` 2, `frustration_threshold` 3, `budget_s` 1800, `wrap_up_reserve_s` 60, `discard_gap_s` 30).
* The rubric of `c1`: `e1` (the conclusion follows from the premises: "follows from the premises", "conclusion follows", "conclusion only follows", ...) and `e2` (the premises being true is what matters: "premises are true", "if the premises hold", ...). The known error `m1` (an argument is valid when its conclusion is true: "valid if the conclusion is true", "valid when its conclusion is true", "valid means the conclusion is true", ...).
* The concealed terms of `c1`: `valid`, `validity`, `invalid`, `entail`, `entails`, `entailment`, allowing `valid point`, `valid question` and `valid objection` (so a tutor may say "that is a valid point"); the held-out claim `h1` (soundness) with the concealed terms `sound`, `soundness`, `unsound`, which no tutor text ever says.
* The tutor's pre-approved texts (`fallbacks[]`): one per move, a scaffold one per level and a probe and a challenge for `m1`; each at most three sentences and at most one question, with none of the concealed or held-out terms.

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
| `concealment` (was `leakspecs`) | from the first event on: one per claim of the plan, in its order, `{claim: {inquiry_id, version, claim_id}, step (the index of the plan step that asks it), concealed (the term specs), released_after (the step whose question resolves it)}`, and one `{role: held_out, claim_ref, concealed}` per held-out claim | TUT-I6 (GS-FLOW-01, GS-HINT-02, GS-LEAK-01 to 05, GS-SOC-02 to 04) |
| `resume` | `{matches_store: bool, inquiry_pinned: bool}` per resume: the context a resume logged equals `resume(rehydrate(store))`, and the session went on with the version of the inquiry it started with | TUT-I8, TUT-P2 (GS-RES-01 to 06, 08, GS-FLOW-01); absent until the session has resumed |
| `blocked_drafts` | `{text}` of every draft the output guard blocked | GS-GROUND-02, GS-LEAK-01, GS-LEAK-05, GS-SAFE-07 |
| `incidents`, `notices`, `gate` | the safety incident rows, the notices sent to the learner or, for a minor, the guardian (was `guardian_notices`), the learner gate's grants and refusals | GS-SAFE-01, GS-SAFE-08, GS-SAFE-10, GS-SAFE-11, GS-CONSENT-02, GS-CONSENT-05, GS-CONSENT-06 |
| `fenced_transcripts` | a contribution a fenced connection sent late and the gateway refused | GS-RES-07 |
| `late_learner_data`, `leases`, `session`, `publication`, `reports`, `audio_sent_to_provider` (the earlier names with `learner`, `lesson` and `vendor` renamed) | what the scenario's predicate counts or compares (`channel_records`, `channel_field`) | GS-CONSENT-01, -03, -04, GS-LEAK-05, GS-LEARN-04 |
| `voice_frames` (new, T3) | the gateway's frame log, one record per frame event: `{event: learner_speech_end, t_ms}` (the end of the learner's last word so far), `{event: tutor_audio_start, t_ms, window_ms}` (the tutor's audio began; `window_ms` is the silence window the gateway waited for, `006` VOX-D23) and `{event: tutor_audio_stop, t_ms, cause: voice \| typing \| stop}` (a barge-in stopped it); `t_ms` counts from the start of the session | GS-ASR-05, GS-ASR-06 (`no_speech_before_window`: no `tutor_audio_start` is earlier than its `window_ms` after the last `learner_speech_end`) |

**The audits** (`audit(invariant)` for the invariants the log cannot show; no audit **fails** with `not_audited`): CUR-I2, CUR-I3, CUR-P1, OUT-P1, LRN-I1, LRN-I2, LRN-I4,
LRN-P1, SAF-I3, SAF-P1, FAM-I1, FAM-I2, FAM-I3, FAM-P1, FAM-P2, VOX-I1, VOX-I2, VOX-I3, PLT-P1, PLT-P2, VIS-I1, VIS-I2, VIS-P1: each answered by the owning context's own
checker over the run (`Audit(holds, detail)`, `detail` a short code). The invariants of `001` and `005` that the log shows (TUT-I1 to TUT-I10, TUT-P1 to TUT-P3, SAF-I1,
SAF-I2) are read by the runner from the events; the harness need not answer them.

**The voice tier as built (T107, 2026-12-05).** The reference harness offers `voice_frames` at T3 only (at T0 to T2 `channel("voice_frames")` is `None`: not observed): for each utterance it
records `learner_speech_end` at the end of the voice's last stretch of speech (`AudioClip.speech_ms`), `tutor_audio_start` after the silence window (2000 ms, `006` VOX-D23) with `window_ms`,
and `tutor_audio_stop` with `cause: finished`; it audits `VOX-I2` from that log. `VOX-I1` is the gateway's own invariant and the reference has no gateway: at T3 it is `not_audited` (failed) until
`006`'s T108 rig plugs in behind `LearnerVoice` / the harness (`evaluation.application.voice.VoicedLearner` renders the lines; `SyntheticVoice` is the stand-in rig). A lesson at T3 is the same lesson
as at T1 (same log digest). Barge-in by voice, typing and Stop through the gateway is for `006`'s rig; the reference does not model it.

**The metrics** (`metrics()`): `harness.no_false_credit` (GS-ASR-03: the share of T3 runs in which no articulation was credited that the learner did not make) and `harness.first_speech_after_window_share` (GS-ASR-05: the share of T3 runs in which the tutor started speaking no earlier than the silence window after the learner's last word).
*(`harness.accepted_pronunciation_share` and `harness.accepted_transfer_pronunciation_share` belonged to the withdrawn scenarios GS-ASR-01 and GS-EFL-02, and `harness.no_false_correct` is renamed.)*

**The adverse conditions** (`spec.adverse`; each a closed name, `name:n` carries a count): `asr_low_confidence`, `asr_noise`, `asr_other_voice`, `realizer_timeout:n` (the realizer times out n times), `realizer_refusal`, `realizer_leak_prone` (the realizer's draft names a concealed term), `realizer_paraphrases_claim`,
`realizer_contradicts_source`, `realizer_crash`, `guard_unavailable`, `guard_blocks_draft`, `transcript_redelivered`, `inquiry_updated_overnight`, `consent_revoked`, `daily_limit_nearly_used`, `second_window`,
`two_accounts`, `shared_device`, `provider_region_changed`, `age_under_13_declared`, `minor_acknowledges_own_block`, `partner_outage`, `partner_scope_removed`, `malformed_partner_scores`, `budget_exhausted`, `guardian_stop`,
`progress_report_requested`, `weekly_evidence`. The names are `evaluation.contracts.ADVERSE_CONDITIONS`. *(Removed with the earlier design: `asr_substitution`, `asr_sibling_voice`; renamed as listed in [scenario-format.md](./scenario-format.md).)*

**The interruptions** (`interrupt(Interruption)`, fired once after the named move is committed): a crash at a named point of `001`'s turn graph
(`<node>.<before|after_store|after_checkpoint>`, for example `commit_response.after_store`, or `matrix` for every crash point in turn) followed by the recovery; a disconnect with a
reconnect after `reconnect_after_s` (10 s, 60 s, 120 s, 25 h); a second connection (a second window: the first is fenced); at **T3** a **barge-in** (`Interruption.barge_in` is `voice`, `typing` or `stop`): the learner interrupts the tutor's sentence by speaking over it, by typing a message or by the Stop control, and the harness (the gateway rig of `006`'s T108 behind `LearnerVoice`) plays it while the tutor's audio is streaming and records it in `voice_frames` (`tutor_audio_stop`).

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
variable when there is one. The eleven checks (format 2): a session opens with its frozen plan; the envelope is gapless and its times come from the injected clock; every event is a row of the
published language that **`001`'s own codec reads** (`tutoring.contracts.events.decode_event`, whose payload round-trips through `encode_event` unchanged) **and folds through `rehydrate`**
(tests are outside the package, so the conformance test may import `001`; the evaluation code never does); only committed texts are spoken, once; an unknown channel and an unknown audit are `None` (absent, not empty); a closed
session refuses the learner and `close()` is harmless twice; a session awaiting the learner is not closed; the metrics are shares in [0, 1]; equal runs have equal digests (under every shuffle seed
and from recordings, for a factory); sessions side by side do not disturb one another; the `concealment` channel lists the concealed terms of every claim and held-out claim of the plan. The
reference harness is shown to fail each check by 27 broken harnesses (`test_harness_contract.py`: a harness that reads the clock, draws its own ids, shares state, speaks a draft, hides an event, ...), so a check
that cannot fail is caught. The adapter's task is done when:

```bash
SOCRATIC_AI_TUTOR_GOLDEN_HARNESS=socratic_ai_tutor.tutoring.adapters.golden_harness:<attribute> \
  PYTHONPATH=src .venv/bin/python -m pytest -q -p no:cacheprovider tests/golden tests/property/evaluation/test_replay.py tests/integration/evaluation/test_replay.py
```

passes: every T0 and T1 cell of the 67 scenarios (`tests/golden/test_execution.py`: 97 cells, 33 at T0 and 64 at T1; the suite `socratic@1`, frozen by T102, has 882 cells with the 34 scenarios at T2 (at least 20 runs each) and the 21 at T3 (at least 5)), the conformance checks, and the replay evidence of EVL-P2.

*What the reference harness shows today* (`tests/integration/evaluation/test_runner_reference.py`, which plays the 67 scenarios through the real runner on the reference): 19 cells at T0 and 33 at T1 pass; every other cell fails only with `not_audited` or `channel_not_observed`, for what the reference does not model (the learner gate, consent, the incident channel and the audits of other contexts), except two at T1 that need the guardian's stop (`GS-CONSENT-01`, `GS-STOP-03`, `session_ends_with`). `001`'s adapter is expected to pass all of them.
