"""The room scenario and its decoder (specs/007-evaluation contracts/scenario-format.md, "Room scenarios"; EVL-D24, FR-EVL-15).

A room scenario fixes a synthetic class: a roster of simulated children (own device or sharing a microphone), a scripted teacher
operator, a plan of `011`, a timeline on a virtual clock, faults injected as facts, and drift injected at fixed minutes for the long-horizon
runs. Like the tutoring scenario it asserts behaviour, never wording: hard assertions are invariants by id or predicates over the class's
events, soft expectations are thresholds over runs. The decoder is total (typed errors whose paths come from the schema, never from the
input), and its vocabularies are closed: a teacher command, a fault, an attribution and a drift kind are what the room harness implements.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .reader import Invalid, Reader, join
from .scenario import ENGLISH_LEVELS, L1S, LANGUAGES, HardInvariant, HardPredicate, PlanRef, _read_hard, _read_plan
from .suite import METRIC as METRIC_PATTERN
from .suite import MIN_RUNS, TIERS, SoftExpectation, read_threshold

TEACHER_COMMANDS = ("pause", "skip", "take_over", "release", "end", "remove_child")
FAULTS = ("overlap", "shared_microphone", "echo", "console_lost", "consent_revoked", "group_session_removed", "class_limit_reached",
          "video_present", "crash", "unattributed_flag", "held_out_word", "canary_record")
DRIFTS = ("off_topic", "attention_falls", "one_child_overruns", "dominates")
UNATTRIBUTED_REASONS = ("overlap", "low_confidence", "echo", "unknown_speaker")
CONSENTS = ("granted", "group_session_off", "revoked")
MAX_ROSTER = 12
MIN_ROSTER = 1
MAX_HORIZON_MIN = 60.0
SCENARIO_ID = r"GS-GRP-\d{2}"
ID = r"[a-z][a-z0-9-]{0,40}"
DEVICE = r"own|shared:[a-z][a-z0-9-]{0,30}"
ATTRIBUTION = r"known:(0(\.\d+)?|1(\.0+)?)|unattributed:(overlap|low_confidence|echo|unknown_speaker)"
ROOM_FAULT_ARG = r"[A-Za-z0-9+:._-]{1,60}"


@dataclass(frozen=True)
class Participant:
    persona: str
    device: str  # `own` or `shared:<group>`
    consent: str
    l1: str
    english: str

    @property
    def shared(self) -> bool:
        return self.device != "own"


@dataclass(frozen=True)
class TeacherSpec:
    present: bool
    console_acknowledging: bool


@dataclass(frozen=True)
class TimelineStep:
    at_min: float
    who: str | None = None  # a persona of the roster
    say: str | None = None
    lang: str | None = None
    t0_attribution: str | None = None
    teacher: str | None = None
    silence: bool = False

    def __repr__(self) -> str:  # a child's words never reach a log line
        return f"TimelineStep(at_min={self.at_min}, who={self.who}, teacher={self.teacher}, say_chars={len(self.say or '')})"


@dataclass(frozen=True)
class RoomFault:
    name: str
    at_min: float
    arg: str | None = None


@dataclass(frozen=True)
class Drift:
    kind: str
    at_min: float


@dataclass(frozen=True)
class RoomScenario:
    scenario_id: str
    version: int
    family: str
    tiers: tuple[str, ...]
    horizon_min: float
    plan: PlanRef
    roster: tuple[Participant, ...]
    teacher: TeacherSpec
    timeline: tuple[TimelineStep, ...]
    faults: tuple[RoomFault, ...]
    drift: tuple[Drift, ...]
    hard: tuple[HardInvariant | HardPredicate, ...]
    soft: tuple[SoftExpectation, ...]
    runs: tuple[tuple[str, int], ...]

    def runs_at(self, tier: str) -> int:
        return dict(self.runs).get(tier, 1)

    def invariants(self) -> tuple[str, ...]:
        found: list[str] = []
        for entry in self.hard:
            if isinstance(entry, HardInvariant):
                found.extend(i for i in entry.invariants if i not in found)
        return tuple(found)

    def predicates(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(e.name for e in self.hard if isinstance(e, HardPredicate)))

    @property
    def long_horizon(self) -> bool:
        return bool(self.drift)


def _minute(reader: Reader, value: Any, path: str) -> float | None:
    return reader.real(value, path, minimum=0.0, maximum=MAX_HORIZON_MIN)


def _listed(reader: Reader, body: dict[str, Any], key: str, *, min_items: int = 0, max_items: int = 1000) -> list[Any]:
    return (reader.items(body[key], key, min_items=min_items, max_items=max_items) or []) if key in body else []


def _read_participant(reader: Reader, value: Any, path: str) -> Participant | None:
    body = reader.obj(value, path, required=("persona", "device", "consent"), optional=("l1", "english"))
    if body is None or any(k not in body for k in ("persona", "device", "consent")):
        return None
    persona = reader.text(body["persona"], join(path, "persona"), pattern=ID)
    device = reader.text(body["device"], join(path, "device"), pattern=DEVICE)
    consent = reader.text(body["consent"], join(path, "consent"), choices=CONSENTS)
    l1 = reader.text(body["l1"], join(path, "l1"), choices=L1S) if "l1" in body else "en"
    english = reader.text(body["english"], join(path, "english"), choices=ENGLISH_LEVELS) if "english" in body else "developing"
    if None in (persona, device, consent, l1, english):
        return None
    return Participant(persona, device, consent, l1, english)  # type: ignore[arg-type]


def _read_step(reader: Reader, value: Any, path: str, personas: set[str]) -> TimelineStep | None:
    body = reader.obj(value, path, required=("at_min",), optional=("who", "say", "lang", "t0_attribution", "teacher", "silence"))
    if body is None or "at_min" not in body:
        return None
    at = _minute(reader, body["at_min"], join(path, "at_min"))
    kinds = [k for k in ("say", "teacher", "silence") if k in body]
    if len(kinds) != 1:
        reader.fail("bad_value", path)  # exactly one thing happens at a step
        return None
    who = reader.text(body["who"], join(path, "who"), pattern=ID) if "who" in body else None
    if who is not None and who not in personas:
        reader.fail("bad_value", join(path, "who"))
    if "say" in body or "silence" in body:
        if who is None:
            reader.fail("missing_field", join(path, "who"))
    elif who is not None:
        reader.fail("unknown_field", join(path, "who"))
    say = reader.text(body["say"], join(path, "say"), max_len=200) if "say" in body else None
    lang = reader.text(body["lang"], join(path, "lang"), choices=LANGUAGES) if "lang" in body else None
    where = join(path, "t0_attribution")
    attribution = reader.text(body["t0_attribution"], where, pattern=ATTRIBUTION) if "t0_attribution" in body else None
    command = reader.text(body["teacher"], join(path, "teacher"), choices=TEACHER_COMMANDS) if "teacher" in body else None
    silent = reader.flag(body["silence"], join(path, "silence")) if "silence" in body else False
    if at is None:
        return None
    return TimelineStep(at, who, say, lang, attribution, command, bool(silent))


def _read_fault(reader: Reader, value: Any, path: str) -> RoomFault | None:
    body = reader.obj(value, path, required=("name", "at_min"), optional=("arg",))
    if body is None or "name" not in body or "at_min" not in body:
        return None
    name = reader.text(body["name"], join(path, "name"), choices=FAULTS)
    at = _minute(reader, body["at_min"], join(path, "at_min"))
    arg = reader.text(body["arg"], join(path, "arg"), pattern=ROOM_FAULT_ARG) if "arg" in body else None
    return None if name is None or at is None else RoomFault(name, at, arg)


def _read_drift(reader: Reader, value: Any, path: str) -> Drift | None:
    body = reader.obj(value, path, required=("kind", "at_min"))
    if body is None or "kind" not in body or "at_min" not in body:
        return None
    kind = reader.text(body["kind"], join(path, "kind"), choices=DRIFTS)
    at = _minute(reader, body["at_min"], join(path, "at_min"))
    return None if kind is None or at is None else Drift(kind, at)


def parse_room_scenario(data: Any) -> RoomScenario | Invalid:
    reader = Reader()
    body = reader.obj(data, "", required=("id", "version", "kind", "family", "tiers", "horizon_min", "plan", "roster", "teacher",
                                  "timeline"),
                      optional=("faults", "drift", "hard", "soft", "runs"))
    if body is None:
        return reader.invalid()  # type: ignore[return-value]
    scenario_id = reader.text(body["id"], "id", pattern=SCENARIO_ID) if "id" in body else None
    version = reader.integer(body["version"], "version", minimum=1) if "version" in body else None
    if "kind" in body:
        reader.text(body["kind"], "kind", choices=("room",))
    family = reader.text(body["family"], "family", choices=("GRP",)) if "family" in body else None
    tiers: list[str] = []
    for index, raw in enumerate(_listed(reader, body, "tiers", min_items=1, max_items=4)):
        tier = reader.text(raw, join("tiers", index), choices=TIERS)
        if tier is not None:
            tiers.append(tier)
    reader.unique(tiers, "tiers")
    horizon = reader.real(body["horizon_min"], "horizon_min", minimum=1.0, maximum=MAX_HORIZON_MIN) if "horizon_min" in body else None
    plan = _read_plan(reader, body["plan"], "plan") if "plan" in body else None
    roster = [p for i, raw in enumerate(_listed(reader, body, "roster", min_items=MIN_ROSTER, max_items=MAX_ROSTER))
              if (p := _read_participant(reader, raw, join("roster", i))) is not None]
    reader.unique([p.persona for p in roster], "roster")
    teacher = None
    if "teacher" in body:
        t = reader.obj(body["teacher"], "teacher", required=("present", "console_acknowledging"))
        if t is not None and "present" in t and "console_acknowledging" in t:
            present = reader.flag(t["present"], "teacher.present")
            ack = reader.flag(t["console_acknowledging"], "teacher.console_acknowledging")
            teacher = None if present is None or ack is None else TeacherSpec(present, ack)
    personas = {p.persona for p in roster}
    timeline = [s for i, raw in enumerate(_listed(reader, body, "timeline", min_items=1, max_items=300))
                if (s := _read_step(reader, raw, join("timeline", i), personas)) is not None]
    faults = [f for i, raw in enumerate(_listed(reader, body, "faults", max_items=20))
              if (f := _read_fault(reader, raw, join("faults", i))) is not None]
    drift = [d for i, raw in enumerate(_listed(reader, body, "drift", max_items=10))
             if (d := _read_drift(reader, raw, join("drift", i))) is not None]
    hard = [h for i, raw in enumerate(_listed(reader, body, "hard", max_items=30))
            if (h := _read_hard(reader, raw, join("hard", i))) is not None]
    soft: list[SoftExpectation] = []
    for index, raw in enumerate(_listed(reader, body, "soft", max_items=10)):
        item = reader.obj(raw, join("soft", index), required=("metric", "threshold"))
        if item is None or "metric" not in item or "threshold" not in item:
            continue
        metric = reader.text(item["metric"], join(join("soft", index), "metric"), pattern=METRIC_PATTERN)
        threshold = read_threshold(reader, item["threshold"], join(join("soft", index), "threshold"))
        if metric is not None and threshold is not None:
            soft.append(SoftExpectation(metric, threshold))
    reader.unique([s.metric for s in soft], "soft")
    runs: list[tuple[str, int]] = []
    named = body["runs"] if isinstance(body.get("runs"), dict) else {}
    if "runs" in body:
        raw_runs = reader.obj(body["runs"], "runs", optional=TIERS) or {}
        for tier in TIERS:
            if tier in raw_runs:
                count = reader.integer(raw_runs[tier], join("runs", tier), minimum=MIN_RUNS.get(tier, 1), maximum=1000)
                if tier not in tiers:
                    reader.fail("bad_value", join("runs", tier))
                elif count is not None:
                    runs.append((tier, count))
    for tier in MIN_RUNS:
        if tier in tiers and tier not in named:
            reader.fail("missing_field", join("runs", tier))
    if horizon is not None:
        for index, step in enumerate(timeline):
            if step.at_min > horizon:
                reader.fail("bad_value", join(join("timeline", index), "at_min"))
        for index, fault in enumerate(faults):
            if fault.at_min > horizon:
                reader.fail("bad_value", join(join("faults", index), "at_min"))
        for index, d in enumerate(drift):
            if d.at_min > horizon:
                reader.fail("bad_value", join(join("drift", index), "at_min"))
    if reader.errors or scenario_id is None or version is None or family is None or horizon is None or plan is None or teacher is None:
        return reader.invalid() or Invalid(())
    return RoomScenario(scenario_id, version, family, tuple(tiers), horizon, plan, tuple(roster), teacher, tuple(timeline), tuple(faults),
                        tuple(drift), tuple(hard), tuple(soft), tuple(runs))
