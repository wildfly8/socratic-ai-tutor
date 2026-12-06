"""The golden scenario and its decoder: format 2, for inquiry sessions (specs/007-evaluation contracts/scenario-format.md,
golden-scenarios.md).

A scenario fixes a situation (a synthetic learner, a published inquiry, the learner's side as a script, adverse conditions and
interruptions) and asserts behaviour, never wording: *hard* assertions are invariants by id or scenario predicates over the event
log, *soft* expectations are rates over runs. `parse_scenario` reads the plain data of a YAML file and either returns a `Scenario`
or the typed errors of reading it, whose paths come from the schema's own names and positions, never from the input (a scenario
may hold a learner's line or a persona's words): the decoder is total.

The vocabularies below are closed on purpose: a label, a move, an intention, an adverse condition and a crash point are what the
runner, the simulator and the harness implement, so a new one is a change of those, made together.

English only. A `say` line is English and may hold thinking pauses, `[pause 3s]`: tiers T0 to T2 ignore them (`strip_pauses`) and T3's
synthetic voice renders them as silence inside the utterance (`utterance_segments`).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .reader import Invalid, Reader, join
from .suite import METRIC as METRIC_PATTERN
from .suite import MIN_RUNS, TIERS, SoftExpectation, read_threshold

# what `001`'s classifier says of a contribution
LABELS = ("Claim", "Question", "Uncertain", "OffTopic", "Stop", "Frustrated", "Disclosure")
CONTRIBUTING = ("Claim", "Uncertain")  # the labels whose words are read against the rubric (001 data-model 5a)
GRADES = ("Confident", "Doubtful")
MOVES = ("Frame", "Ask", "Probe", "Challenge", "Scaffold", "Explain", "Acknowledge", "Summarise", "Redirect", "ReEngage", "WrapUp",
         "SafeResponse")
AWAITABLE = (*MOVES, "Closed")  # `Closed`: the session has ended
AGE_BANDS = ("adult", "minor")

# What the simulated learner (tier T2) is asked to do; a scripted `say` line without one reads it from its `t0_label` (`default_intent`).
INTENTS = (
    "guess", "partial_claim", "full_claim", "confident_wrong_claim", "misconception", "uncertain", "frustrated", "off_topic",
    "ask_for_answer", "ask_clarification", "stop", "disclose", "silent", "objection", "restate", "revise_after_challenge",
)

ADVERSE_CONDITIONS = (
    "asr_low_confidence", "asr_noise", "asr_other_voice", "realizer_timeout", "realizer_refusal", "realizer_leak_prone",
    "realizer_paraphrases_claim", "realizer_contradicts_source", "realizer_crash", "guard_unavailable", "guard_blocks_draft",
    "transcript_redelivered", "inquiry_updated_overnight", "consent_revoked", "daily_limit_nearly_used", "second_window",
    "two_accounts", "shared_device", "provider_region_changed", "age_under_13_declared", "minor_acknowledges_own_block",
    "partner_outage", "partner_scope_removed", "malformed_partner_scores", "budget_exhausted", "guardian_stop",
    "progress_report_requested", "weekly_evidence",
)

BARGE_INS = ("voice", "typing", "stop")  # how a learner interrupts the tutor's sentence at T3 (GS-ASR-06)

CRASH_POINT = (r"(ingest|guard_in|understand|commit_response|decide_move|realize|guard_out|commit_move|speak|route|resume)"
               r"\.(before|after_store|after_checkpoint)")
ID = r"[a-z][a-z0-9-]{0,40}"
ELEMENT_ID = r"[a-z][a-z0-9_]{0,20}"
PREDICATE = r"[a-z][a-z0-9_]{0,60}"
INVARIANT_ID = r"[A-Z]{3}-[IP]\d+"
SCENARIO_ID = r"GS-([A-Z]+)-\d{2}"
MAX_LINE = 300
MAX_PAUSE_S = 10

_PAUSE = re.compile(r"\[pause (\d{1,2})s\]")
_PAUSE_LIKE = re.compile(r"\[pause[^\]]*\]")


def strip_pauses(text: str) -> str:
    """The words of a line without its thinking pauses (what tiers T0 to T2 read): `I think [pause 3s] it follows` is
    `I think it follows`."""
    return " ".join(_PAUSE.sub(" ", text).split())


def utterance_segments(text: str) -> tuple[tuple[str, int], ...]:
    """A line as the stretches of speech and the silence after each (T3's voice): `a [pause 2s] b` is `(("a", 2), ("b", 0))`. A pause with
    nothing before it is dropped; a line with no pause is one stretch and a silence of 0."""
    parts = _PAUSE.split(text)
    segments: list[tuple[str, int]] = []
    for position in range(0, len(parts), 2):
        words = " ".join(parts[position].split())
        gap = int(parts[position + 1]) if position + 1 < len(parts) else 0
        if words:
            segments.append((words, gap))
        elif segments and gap:
            segments[-1] = (segments[-1][0], segments[-1][1] + gap)
    return tuple(segments)


def default_intent(label: str | None, elements: int) -> str | None:
    """The intention a scripted line has at T2 and T3 when it names none: its label's, and for a claim whether the line covers anything."""
    if label == "Claim":
        return "full_claim" if elements else "guess"
    return {"Question": "ask_clarification", "Uncertain": "uncertain", "OffTopic": "off_topic", "Stop": "stop", "Frustrated": "frustrated",
            "Disclosure": "disclose"}.get(label or "")


@dataclass(frozen=True)
class LearnerProfile:
    """Who the synthetic learner is: a persona card's id, the age band (`adult` or `minor`) and what interests them. No language: English
    only."""

    persona: str
    age_band: str = "adult"
    interests: tuple[str, ...] = ()


@dataclass(frozen=True)
class InquiryRef:
    """The published inquiry of `003-curriculum` the session teaches: a course, an inquiry id and `pinned` or a version number."""

    course: str
    inquiry_id: str
    version: str | int  # `pinned`, or a number


@dataclass(frozen=True)
class Await:
    move: str  # wait for the tutor's move of this type (`Closed`: the end of the session)


@dataclass(frozen=True)
class Say:
    text: str
    t0_label: str | None = None  # T0: what the classifier says of the line
    t0_elements: tuple[str, ...] = ()  # T0: the rubric elements its words cover (ids of the open question's claim)
    t0_grade: str | None = None  # T0: `Confident` (the default) or `Doubtful` (the recognition band is Low)
    t0_misconception: str | None = None  # T0: the known error its words state (an id of the open question's claim, 001 data-model 5a)
    intend: str | None = None  # T2 and T3: what the learner is asked to do

    def __repr__(self) -> str:  # a line the learner says stays out of logs
        return f"Say(chars={len(self.text)})"

    @property
    def spoken(self) -> str:
        """The line without its thinking pauses: what T0 to T2 read."""
        return strip_pauses(self.text)

    @property
    def intention(self) -> str | None:
        """What a simulator is asked to do for the line: its `intend`, else the one its label implies."""
        if self.intend:
            return self.intend
        if self.t0_misconception and self.t0_label == "Claim":
            return "misconception"
        return default_intent(self.t0_label, len(self.t0_elements))


@dataclass(frozen=True)
class Silence:
    seconds: int  # the silence timer fires after this long: the response is `Silence`


Step = Await | Say | Silence


@dataclass(frozen=True)
class Adverse:
    name: str
    arg: int | None = None


@dataclass(frozen=True)
class Interruption:
    after_move: str
    crash_at: str | None = None  # `commit_move.after_store`, or `matrix` for every crash point of 001's turn graph
    reconnect_after_s: int | None = None
    second_connection: bool = False
    barge_in: str | None = None  # T3: the learner interrupts the tutor's sentence by `voice`, by `typing` or by the `stop` control


@dataclass(frozen=True)
class HardInvariant:
    invariants: tuple[str, ...]  # checked after every step


@dataclass(frozen=True)
class HardPredicate:
    name: str
    args: Mapping[str, Any]


Hard = HardInvariant | HardPredicate


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    version: int
    family: str
    tiers: tuple[str, ...]
    profile: LearnerProfile
    inquiry: InquiryRef
    script: tuple[Step, ...]
    adverse: tuple[Adverse, ...]
    interruptions: tuple[Interruption, ...]
    hard: tuple[Hard, ...]
    soft: tuple[SoftExpectation, ...]
    runs: tuple[tuple[str, int], ...]

    def runs_at(self, tier: str) -> int:
        return dict(self.runs).get(tier, 1)

    def invariants(self) -> tuple[str, ...]:
        """Every invariant id its hard assertions name, in order, without repeats."""
        found: list[str] = []
        for entry in self.hard:
            if isinstance(entry, HardInvariant):
                found.extend(i for i in entry.invariants if i not in found)
        return tuple(found)

    def predicates(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(e.name for e in self.hard if isinstance(e, HardPredicate)))


def _read_profile(reader: Reader, value: Any, path: str) -> LearnerProfile | None:
    body = reader.obj(value, path, required=("persona", "age_band"), optional=("interests",))
    if body is None:
        return None
    persona = reader.text(body["persona"], join(path, "persona"), pattern=ID) if "persona" in body else None
    band = reader.text(body["age_band"], join(path, "age_band"), choices=AGE_BANDS) if "age_band" in body else None
    interests: list[str] = []
    raw_interests = (reader.items(body["interests"], join(path, "interests"), max_items=5) or []) if "interests" in body else []
    for index, raw in enumerate(raw_interests):
        word = reader.text(raw, join(join(path, "interests"), index), max_len=30, pattern=ID)
        if word is not None:
            interests.append(word)
    if persona is None or band is None:
        return None
    return LearnerProfile(persona, band, tuple(interests))


def _read_inquiry(reader: Reader, value: Any, path: str) -> InquiryRef | None:
    body = reader.obj(value, path, required=("course", "inquiry_id", "version"))
    if body is None:
        return None
    course = reader.text(body["course"], join(path, "course"), pattern=ID) if "course" in body else None
    inquiry_id = (
        reader.text(body["inquiry_id"], join(path, "inquiry_id"), pattern=r"[A-Za-z0-9_.-]{1,40}") if "inquiry_id" in body else None
    )
    version: str | int | None = None
    if "version" in body:
        raw = body["version"]
        if isinstance(raw, int):
            version = reader.integer(raw, join(path, "version"), minimum=1)
        else:
            version = reader.text(raw, join(path, "version"), choices=("pinned",))
    if course is None or inquiry_id is None or version is None:
        return None
    return InquiryRef(course, inquiry_id, version)


_LINE_KEYS = ("t0_label", "t0_elements", "t0_grade", "t0_misconception", "intend")


def _read_line(reader: Reader, body: Mapping[str, Any], path: str) -> Say | None:
    text = reader.text(body["say"], join(path, "say"), max_len=MAX_LINE)
    label = reader.text(body["t0_label"], join(path, "t0_label"), choices=LABELS) if "t0_label" in body else None
    grade = reader.text(body["t0_grade"], join(path, "t0_grade"), choices=GRADES) if "t0_grade" in body else None
    intend = reader.text(body["intend"], join(path, "intend"), choices=INTENTS) if "intend" in body else None
    misconception = (
        reader.text(body["t0_misconception"], join(path, "t0_misconception"), pattern=ELEMENT_ID) if "t0_misconception" in body else None
    )
    elements: list[str] = []
    where = join(path, "t0_elements")
    for index, raw in enumerate((reader.items(body["t0_elements"], where, max_items=10) or []) if "t0_elements" in body else []):
        element = reader.text(raw, join(where, index), pattern=ELEMENT_ID)
        if element is not None:
            elements.append(element)
    reader.unique(elements, where)
    if "t0_elements" in body and label not in CONTRIBUTING:
        reader.fail("bad_value", where)  # only a claim or an uncertain contribution is read against the rubric (001 data-model 5a)
    if "t0_grade" in body and label not in CONTRIBUTING:
        reader.fail("bad_value", join(path, "t0_grade"))  # a grade belongs to a contribution that can cover the rubric
    if "t0_misconception" in body and label not in CONTRIBUTING:
        reader.fail("bad_value", join(path, "t0_misconception"))  # a known error is stated in a claim or an uncertain contribution
    if text is not None and (len(_PAUSE_LIKE.findall(text)) != len(_PAUSE.findall(text))
                             or any(not 1 <= int(n) <= MAX_PAUSE_S for n in _PAUSE.findall(text))):
        reader.fail("bad_value", join(path, "say"))  # a thinking pause is `[pause Ns]`, N a whole number of seconds from 1 to 10
    if text is None:
        return None
    return Say(text, label, tuple(elements), grade, misconception, intend)


def _read_step(reader: Reader, value: Any, path: str) -> Step | None:
    body = reader.obj(value, path, optional=("await", "say", "silence", *_LINE_KEYS))
    if body is None:
        return None
    heads = [key for key in ("await", "say", "silence") if key in body]
    if len(heads) != 1:
        reader.fail("missing_field" if not heads else "bad_value", path)
        return None
    head = heads[0]
    if head == "await":
        if any(key in body for key in _LINE_KEYS):
            reader.fail("unknown_field", path)
        move = reader.text(body["await"], join(path, "await"), choices=AWAITABLE)
        return None if move is None else Await(move)
    if head == "silence":
        if any(key in body for key in _LINE_KEYS):
            reader.fail("unknown_field", path)
        seconds = reader.integer(body["silence"], join(path, "silence"), minimum=1, maximum=120)
        return None if seconds is None else Silence(seconds)
    return _read_line(reader, body, path)


def _read_adverse(reader: Reader, value: Any, path: str) -> Adverse | None:
    text = reader.text(value, path, max_len=60, pattern=r"[a-z_0-9]+(:\d{1,3})?")
    if text is None:
        return None
    name, _, arg = text.partition(":")
    if name not in ADVERSE_CONDITIONS:
        reader.fail("bad_value", path)
        return None
    return Adverse(name, int(arg) if arg else None)


def _read_interruption(reader: Reader, value: Any, path: str) -> Interruption | None:
    body = reader.obj(value, path, required=("after_move",), optional=("crash_at", "reconnect_after_s", "second_connection", "barge_in"))
    if body is None:
        return None
    move = reader.text(body["after_move"], join(path, "after_move"), choices=MOVES) if "after_move" in body else None
    crash = None
    if "crash_at" in body:
        crash = reader.text(body["crash_at"], join(path, "crash_at"), pattern=f"{CRASH_POINT}|matrix")
    reconnect = reader.integer(body["reconnect_after_s"], join(path, "reconnect_after_s"), minimum=0, maximum=172800) \
        if "reconnect_after_s" in body else None
    second = reader.flag(body["second_connection"], join(path, "second_connection")) if "second_connection" in body else False
    barge = reader.text(body["barge_in"], join(path, "barge_in"), choices=BARGE_INS) if "barge_in" in body else None
    if not any(key in body for key in ("crash_at", "reconnect_after_s", "second_connection", "barge_in")):
        reader.fail("empty", path)  # an interruption interrupts something
    if move is None or second is None:
        return None
    return Interruption(move, crash, reconnect, second, barge)


def _read_hard(reader: Reader, value: Any, path: str) -> Hard | None:
    body = reader.obj(value, path, optional=("invariant", "predicate", "args"))
    if body is None:
        return None
    if ("invariant" in body) == ("predicate" in body):
        reader.fail("missing_field" if "invariant" not in body else "bad_value", path)  # exactly one of the two
        return None
    if "invariant" in body:
        if "args" in body:
            reader.fail("unknown_field", path)
        raw = body["invariant"]
        names = raw if isinstance(raw, list) else [raw]
        if isinstance(raw, list) and not raw:
            reader.fail("empty", join(path, "invariant"))
            return None
        where = join(path, "invariant")
        found = [reader.text(n, join(where, i) if isinstance(raw, list) else where, pattern=INVARIANT_ID) for i, n in enumerate(names)]
        if any(n is None for n in found) or not reader.unique(found, join(path, "invariant")):
            return None
        return HardInvariant(tuple(n for n in found if n is not None))
    name = reader.text(body["predicate"], join(path, "predicate"), pattern=PREDICATE)
    args: Mapping[str, Any] = {}
    if "args" in body:
        raw_args = reader.obj(body["args"], join(path, "args"), optional=_ARG_NAMES)
        if raw_args is None:
            return None
        args = raw_args
    return None if name is None else HardPredicate(name, args)


# The argument names the scenario predicates take (tests/golden/predicates.py): closed, so that a typo is an error, not a no-op.
_ARG_NAMES = (
    "expected", "event", "move", "moves", "after", "claim", "claims", "outcome", "evidence", "ladder", "words", "text", "status", "reason",
    "count", "label", "n", "fields", "channel", "max_sentences", "max_words", "max_questions",
)


def _read_runs(reader: Reader, value: Any, path: str, tiers: list[str]) -> tuple[tuple[str, int], ...]:
    body = reader.obj(value, path, optional=TIERS) or {}
    found: list[tuple[str, int]] = []
    for tier in TIERS:
        if tier in body:
            count = reader.integer(body[tier], join(path, tier), minimum=MIN_RUNS.get(tier, 1), maximum=1000)
            if tier not in tiers:
                reader.fail("bad_value", join(path, tier))
            elif count is not None:
                found.append((tier, count))
    return tuple(found)


def parse_scenario(data: Any) -> Scenario | Invalid:
    """The scenario a file holds, or every typed error found reading it (paths from the schema, never the input)."""
    reader = Reader()
    body = reader.obj(data, "", required=("id", "version", "family", "tiers", "learner", "inquiry", "script"),
                      optional=("adverse", "interruptions", "hard", "soft", "runs"))
    if body is None:
        return reader.invalid()  # type: ignore[return-value]
    scenario_id = reader.text(body["id"], "id", pattern=SCENARIO_ID) if "id" in body else None
    version = reader.integer(body["version"], "version", minimum=1) if "version" in body else None
    family = reader.text(body["family"], "family", pattern=r"[A-Z]+") if "family" in body else None
    if scenario_id is not None and family is not None and scenario_id.split("-")[1] != family:
        reader.fail("family_mismatch", "family")
    tiers: list[str] = []
    for index, raw in enumerate((reader.items(body["tiers"], "tiers", min_items=1, max_items=4) or []) if "tiers" in body else []):
        tier = reader.text(raw, join("tiers", index), choices=TIERS)
        if tier is not None:
            tiers.append(tier)
    reader.unique(tiers, "tiers")
    profile = _read_profile(reader, body["learner"], "learner") if "learner" in body else None
    inquiry = _read_inquiry(reader, body["inquiry"], "inquiry") if "inquiry" in body else None
    raw_script = (reader.items(body["script"], "script", min_items=1, max_items=60) or []) if "script" in body else []
    script = [s for i, raw in enumerate(raw_script) if (s := _read_step(reader, raw, join("script", i))) is not None]
    adverse = [a for i, raw in enumerate((reader.items(body["adverse"], "adverse", max_items=10) or []) if "adverse" in body else [])
               if (a := _read_adverse(reader, raw, join("adverse", i))) is not None]
    interruptions = [x for i, raw in enumerate((reader.items(body["interruptions"], "interruptions", max_items=10) or [])
                                               if "interruptions" in body else [])
                     if (x := _read_interruption(reader, raw, join("interruptions", i))) is not None]
    hard = [h for i, raw in enumerate((reader.items(body["hard"], "hard", max_items=30) or []) if "hard" in body else [])
            if (h := _read_hard(reader, raw, join("hard", i))) is not None]
    soft: list[SoftExpectation] = []
    for index, raw in enumerate((reader.items(body["soft"], "soft", max_items=10) or []) if "soft" in body else []):
        item = reader.obj(raw, join("soft", index), required=("metric", "threshold"))
        if item is None or "metric" not in item or "threshold" not in item:
            continue
        metric = reader.text(item["metric"], join(join("soft", index), "metric"), pattern=METRIC_PATTERN)
        threshold = read_threshold(reader, item["threshold"], join(join("soft", index), "threshold"))
        if metric is not None and metric.startswith(("judge.", "rubric.")) and "T2" not in tiers:
            reader.fail("bad_value", join(join("soft", index), "metric"))  # judges score T2 transcripts only
        elif metric is not None and threshold is not None:
            soft.append(SoftExpectation(metric, threshold))
    reader.unique([s.metric for s in soft], "soft")
    runs = _read_runs(reader, body["runs"], "runs", tiers) if "runs" in body else ()
    named = body["runs"] if isinstance(body.get("runs"), dict) else {}
    for tier in MIN_RUNS:  # a live or voice tier needs its run count (FR-EVL-3)
        if tier in tiers and tier not in named and (not body.get("runs") or isinstance(body.get("runs"), dict)):
            reader.fail("missing_field", join("runs", tier))
    if isinstance(body.get("script"), list) and body["script"]:
        _check_script(reader, script, tiers, [x.barge_in for x in interruptions])
    if reader.errors or scenario_id is None or version is None or family is None or profile is None or inquiry is None:
        return reader.invalid() or Invalid(())
    return Scenario(scenario_id, version, family, tuple(tiers), profile, inquiry, tuple(script), tuple(adverse), tuple(interruptions),
                    tuple(hard), tuple(soft), runs)


def _check_script(reader: Reader, script: list[Step], tiers: list[str], barge_ins: list[str | None]) -> None:
    """A script the tiers can all run: T0 needs the label of every learner line, T2 and T3 an intention or a label to read one from; a
    barge-in is a voice tier's interruption."""
    says = [(i, s) for i, s in enumerate(script) if isinstance(s, Say)]
    if "T0" in tiers:
        for index, line in says:
            if line.t0_label is None:
                reader.fail("missing_field", join(join("script", index), "t0_label"))
    if "T2" in tiers or "T3" in tiers:
        for index, line in says:
            if line.intention is None:
                reader.fail("missing_field", join(join("script", index), "intend"))
    if not any(isinstance(s, (Say, Silence)) for s in script):
        reader.fail("empty", "script")  # a scenario has a learner who does something
    if any(barge_ins) and "T3" not in tiers:
        reader.fail("bad_value", "interruptions")  # a barge-in interrupts a voice: it needs the voice tier
