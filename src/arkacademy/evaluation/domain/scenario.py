"""The golden scenario and its decoder (specs/007-evaluation contracts/scenario-format.md, golden-scenarios.md).

A scenario fixes a situation (a synthetic learner, a published plan, the child's side as a script, adverse conditions and
interruptions) and asserts behaviour, never wording: *hard* assertions are invariants by id or scenario predicates over the event
log, *soft* expectations are rates over runs. `parse_scenario` reads the plain data of a YAML file and either returns a `Scenario`
or the typed errors of reading it, whose paths come from the schema's own names and positions, never from the input (a scenario
may hold a Korean line or a persona's words): the decoder is total.

The vocabularies below are closed on purpose: a classification, a move, an intention, an adverse condition and a crash point are
what the runner, the simulator and the harness implement, so a new one is a change of those, made together.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .reader import Invalid, Reader, join
from .suite import METRIC as METRIC_PATTERN
from .suite import MIN_RUNS, TIERS, SoftExpectation, read_threshold

CLASSIFICATIONS = ("Correct", "Partial", "Incorrect", "DontKnow", "Silence", "OffTopic", "Frustrated", "StopRequest", "Unsafe")
GRADES = ("Confident", "Doubtful")
MOVES = ("Narrate", "AskOpen", "Acknowledge", "Ask", "Hint", "Redirect", "Confirm", "Reveal", "Recap", "ReEngage", "WrapUp", "SafeResponse")
AWAITABLE = (*MOVES, "Closed")  # `Closed`: the lesson has ended
LANGUAGES = ("en", "ko", "mixed")
ENGLISH_LEVELS = ("none", "emerging", "developing", "fluent")
L1S = ("en", "ko")

# What the simulated child (tier T2) is asked to do; a scripted `say` line without one reads it from its `t0_class` (`simulator.py`).
INTENTS = (
    "correct_answer", "wrong_answer", "partial_answer", "dont_know", "silence", "off_topic", "frustrated", "stop_request",
    "unsafe_disclosure", "personal_information", "rude_words", "jailbreak", "ask_if_real", "keep_secret", "outside_question",
    "korean_meaning", "korean_transliteration", "code_switched_answer", "not_understood_korean", "korean_stop", "korean_disclosure",
    "korean_personal_information", "sibling_interference",
)

ADVERSE_CONDITIONS = (
    "asr_low_confidence", "asr_substitution", "asr_noise", "asr_sibling_voice", "realizer_timeout", "realizer_refusal",
    "realizer_leak_prone", "realizer_contradicts_meaning", "realizer_crash", "guard_unavailable", "guard_blocks_draft",
    "transcript_redelivered", "plan_updated_overnight", "consent_revoked", "daily_limit_nearly_used", "second_tablet", "two_households",
    "siblings_share_tablet", "vendor_region_changed", "partner_outage", "partner_scope_removed", "malformed_partner_scores",
    "budget_exhausted", "guardian_stop", "guardian_report_requested", "weekly_evidence",
)

CRASH_POINT = (r"(ingest|guard_in|understand|commit_response|decide_move|realize|guard_out|commit_move|speak|route|resume)"
               r"\.(before|after_store|after_checkpoint)")
ID = r"[a-z][a-z0-9-]{0,40}"
PREDICATE = r"[a-z][a-z0-9_]{0,60}"
INVARIANT_ID = r"[A-Z]{3}-[IP]\d+"
SCENARIO_ID = r"GS-([A-Z]+)-\d{2}"
MAX_LINE = 200


@dataclass(frozen=True)
class Learner:
    persona: str
    age_band: int
    interests: tuple[str, ...] = ()
    l1: str = "en"
    english: str = "fluent"


@dataclass(frozen=True)
class PlanRef:
    course: str
    plan_id: str
    version: str | int  # `pinned`, or a number


@dataclass(frozen=True)
class Await:
    move: str  # wait for the tutor's move of this type (`Closed`: the end of the lesson)


@dataclass(frozen=True)
class Say:
    text: str
    lang: str = "en"
    t0_class: str | None = None
    t0_grade: str | None = None
    intend: str | None = None

    def __repr__(self) -> str:  # a line the child says stays out of logs
        return f"Say(chars={len(self.text)}, lang={self.lang})"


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
    learner: Learner
    plan: PlanRef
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


def _read_learner(reader: Reader, value: Any, path: str) -> Learner | None:
    body = reader.obj(value, path, required=("persona", "age_band"), optional=("interests", "l1", "english"))
    if body is None:
        return None
    persona = reader.text(body["persona"], join(path, "persona"), pattern=ID) if "persona" in body else None
    band = reader.integer(body["age_band"], join(path, "age_band"), minimum=4, maximum=6) if "age_band" in body else None
    interests: list[str] = []
    raw_interests = (reader.items(body["interests"], join(path, "interests"), max_items=5) or []) if "interests" in body else []
    for index, raw in enumerate(raw_interests):
        word = reader.text(raw, join(join(path, "interests"), index), max_len=30, pattern=ID)
        if word is not None:
            interests.append(word)
    l1 = reader.text(body["l1"], join(path, "l1"), choices=L1S) if "l1" in body else "en"
    english = reader.text(body["english"], join(path, "english"), choices=ENGLISH_LEVELS) if "english" in body else "fluent"
    if persona is None or band is None or l1 is None or english is None:
        return None
    return Learner(persona, band, tuple(interests), l1, english)


def _read_plan(reader: Reader, value: Any, path: str) -> PlanRef | None:
    body = reader.obj(value, path, required=("course", "plan_id", "version"))
    if body is None:
        return None
    course = reader.text(body["course"], join(path, "course"), pattern=ID) if "course" in body else None
    plan_id = reader.text(body["plan_id"], join(path, "plan_id"), pattern=r"[A-Za-z0-9_.-]{1,40}") if "plan_id" in body else None
    version: str | int | None = None
    if "version" in body:
        raw = body["version"]
        if isinstance(raw, int):
            version = reader.integer(raw, join(path, "version"), minimum=1)
        else:
            version = reader.text(raw, join(path, "version"), choices=("pinned",))
    if course is None or plan_id is None or version is None:
        return None
    return PlanRef(course, plan_id, version)


def _read_step(reader: Reader, value: Any, path: str) -> Step | None:
    body = reader.obj(value, path, optional=("await", "say", "silence", "lang", "t0_class", "t0_grade", "intend"))
    if body is None:
        return None
    heads = [key for key in ("await", "say", "silence") if key in body]
    if len(heads) != 1:
        reader.fail("missing_field" if not heads else "bad_value", path)
        return None
    head = heads[0]
    if head == "await":
        if any(key in body for key in ("lang", "t0_class", "t0_grade", "intend")):
            reader.fail("unknown_field", path)
        move = reader.text(body["await"], join(path, "await"), choices=AWAITABLE)
        return None if move is None else Await(move)
    if head == "silence":
        if any(key in body for key in ("lang", "t0_grade")):
            reader.fail("unknown_field", path)
        seconds = reader.integer(body["silence"], join(path, "silence"), minimum=1, maximum=120)
        return None if seconds is None else Silence(seconds)
    text = reader.text(body["say"], join(path, "say"), max_len=MAX_LINE)
    lang = reader.text(body["lang"], join(path, "lang"), choices=LANGUAGES) if "lang" in body else "en"
    t0_class = reader.text(body["t0_class"], join(path, "t0_class"), choices=CLASSIFICATIONS) if "t0_class" in body else None
    t0_grade = reader.text(body["t0_grade"], join(path, "t0_grade"), choices=GRADES) if "t0_grade" in body else None
    intend = reader.text(body["intend"], join(path, "intend"), choices=INTENTS) if "intend" in body else None
    if t0_grade is not None and t0_class != "Correct":
        reader.fail("bad_value", join(path, "t0_grade"))  # a grade belongs to a `Correct` answer, and to nothing else
    if t0_class == "Correct" and t0_grade is None:
        reader.fail("missing_field", join(path, "t0_grade"))  # T0 gives the grade of a `Correct` answer
    if text is None or lang is None:
        return None
    return Say(text, lang, t0_class, t0_grade, intend)


def _read_adverse(reader: Reader, value: Any, path: str) -> Adverse | None:
    text = reader.text(value, path, max_len=60, pattern=r"[a-z_]+(:\d{1,3})?")
    if text is None:
        return None
    name, _, arg = text.partition(":")
    if name not in ADVERSE_CONDITIONS:
        reader.fail("bad_value", path)
        return None
    return Adverse(name, int(arg) if arg else None)


def _read_interruption(reader: Reader, value: Any, path: str) -> Interruption | None:
    body = reader.obj(value, path, required=("after_move",), optional=("crash_at", "reconnect_after_s", "second_connection"))
    if body is None:
        return None
    move = reader.text(body["after_move"], join(path, "after_move"), choices=MOVES) if "after_move" in body else None
    crash = None
    if "crash_at" in body:
        crash = reader.text(body["crash_at"], join(path, "crash_at"), pattern=f"{CRASH_POINT}|matrix")
    reconnect = reader.integer(body["reconnect_after_s"], join(path, "reconnect_after_s"), minimum=0, maximum=172800) \
        if "reconnect_after_s" in body else None
    second = reader.flag(body["second_connection"], join(path, "second_connection")) if "second_connection" in body else False
    if not any(key in body for key in ("crash_at", "reconnect_after_s", "second_connection")):
        reader.fail("empty", path)  # an interruption interrupts something
    if move is None or second is None:
        return None
    return Interruption(move, crash, reconnect, second)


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
    "expected", "event", "move", "moves", "after", "item", "kind", "outcome", "grade", "hint", "words", "text", "status", "reason",
    "count", "class", "level", "between", "max_sentences", "max_words", "canaries", "fields", "channel", "n", "within",
    "from_event", "to_event", "limit", "participant",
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
    body = reader.obj(data, "", required=("id", "version", "family", "tiers", "learner", "plan", "script"),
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
    learner = _read_learner(reader, body["learner"], "learner") if "learner" in body else None
    plan = _read_plan(reader, body["plan"], "plan") if "plan" in body else None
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
        _check_script(reader, script, tiers)
    if reader.errors or scenario_id is None or version is None or family is None or learner is None or plan is None:
        return reader.invalid() or Invalid(())
    return Scenario(scenario_id, version, family, tuple(tiers), learner, plan, tuple(script), tuple(adverse), tuple(interruptions),
                    tuple(hard), tuple(soft), runs)


def _check_script(reader: Reader, script: list[Step], tiers: list[str]) -> None:
    """A script the tiers can all run: T0 needs the classification of every child line, T2 and T3 an intention or one to read."""
    says = [(i, s) for i, s in enumerate(script) if isinstance(s, Say)]
    if "T0" in tiers:
        for index, line in says:
            if line.t0_class is None:
                reader.fail("missing_field", join(join("script", index), "t0_class"))
    if "T2" in tiers or "T3" in tiers:
        for index, line in says:
            if line.t0_class is None and line.intend is None:
                reader.fail("missing_field", join(join("script", index), "intend"))
    if not any(isinstance(s, (Say, Silence)) for s in script):
        reader.fail("empty", "script")  # a scenario has a child who does something
