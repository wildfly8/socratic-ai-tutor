"""The domain against the executable model of `formal/tutoring/` (specs/001-tutoring, formal/tutoring/README.md, T155): the same random
command sequences go through `decide` and `evolve` of the domain and through `decide` and `evolve` of the model, and after every command
they must agree on whether it was accepted, rejected or a duplicate, on the events it produced (every field the data model names), on every
field of the state, on the envelope, the policy, the concealed words and the resume context; every J of the oracles holds on the domain's
side, and the state is the fold of its log.

The model is a second, independent transcription of the data model, written from it and not from the code (production code never imports
it, and it never imports production code: it is loaded here by path). What differs on purpose is handled in the open: the model has no
term matcher (a text is a set of words, a term spec is one word), so the texts of this test say the words of the plan as whole words only,
and its plans are built here into real plans, with the neutral fallbacks of the factories; WF5 (the fallbacks) is the assembler's, so the
agreement on a plan's well-formedness is about WF1 to WF4.
"""

from __future__ import annotations

import random
import sys
from functools import cache
from importlib import util
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Band,
    Claim,
    CommitMove,
    Element,
    EndReason,
    EndSession,
    HeldOut,
    InquiryRef,
    Label,
    Misconception,
    MoveType,
    PauseReason,
    PauseSession,
    PlanParams,
    RecordResponse,
    ResumeSession,
    SessionPlan,
    StartSession,
    Step,
    StepKind,
    allowed,
    decide,
    evolve,
    forbidden,
    policy,
    rehydrate,
    resume,
)
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import CONSENT_EPOCH, INQ, LEARNER, POLICY, SESSION, at, plan_of, ref, sources_of, term, verdict
from tests.property.tutoring.machine import J

FORMAL = Path(__file__).resolve().parents[3] / "formal" / "tutoring"
HELD = InquiryRef("inq-held", 1)
GENERIC = {"Terminal": "terminal", "StaleEpoch": "stale_epoch", "ClockRegression": "clock_regression", "SessionExists": "session_exists"}

pytestmark = pytest.mark.skipif(
    not (FORMAL / "lesson_model.py").exists(),
    reason="formal/tutoring/lesson_model.py is not in this copy of the repository (tools/run_mutants.py and run_mutmut.py copy only "
           "src, tests and pyproject.toml); the differential test runs in the working tree and in CI")


@cache
def formal() -> tuple[ModuleType, ModuleType]:
    """The model and its checker, loaded by path; the checker imports the model as `lesson_model`, so it is there while they load."""
    loaded = []
    saved = sys.modules.pop("lesson_model", None)
    try:
        for name in ("lesson_model", "check_lesson_model"):
            spec = util.spec_from_file_location(name, FORMAL / f"{name}.py")
            assert spec is not None and spec.loader is not None
            module = util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            loaded.append(module)
    finally:
        for name in ("lesson_model", "check_lesson_model"):
            sys.modules.pop(name, None)
        if saved is not None:
            sys.modules["lesson_model"] = saved
    return loaded[0], loaded[1]


# --- the same plan for both ---------------------------------------------------------------------------------------------------


def real_claim(cid: str, claim: dict) -> Claim:
    rubric = tuple(Element(eid, tuple(term(w) for w in sorted(accepts))) for eid, accepts in claim["rubric"])
    misconceptions = tuple(Misconception(mid, term(trigger)) for mid, trigger in claim["misc"])
    return Claim(ref(cid), claim["concepts"], rubric, tuple(term(w) for w in sorted(claim["terms"])), misconceptions)


def real_plan(spec: dict) -> SessionPlan | None:
    """The model's plan as the domain's, with neutral fallbacks (a plan that no code could run on is none: a rubric element without a word)."""
    try:
        claims = [real_claim(cid, c) for cid, c in spec["claims"].items()]
    except ValueError:
        return None
    steps = [Step(StepKind.GUIDE, INQ, question=f"q-{claim}", claim=claim, review=review) if kind == "Guide" else Step(StepKind(kind), INQ)
             for kind, claim, review in spec["steps"]]
    held = tuple(HeldOut(ref(f"h{i}", HELD), (term(w),)) for i, w in enumerate(sorted(spec["heldOut"])))
    params = PlanParams(spec["R"], spec["K"], spec["F"], spec["B"], spec["Wr"], spec["G"])
    sources = sources_of(steps, claims)
    try:
        return plan_of(steps, claims, held_out=held, params=params, sources=sources)
    except (KeyError, LookupError, ValueError):  # a plan whose steps name a claim it does not hold has no fallbacks to derive
        return plan_of(steps, claims, held_out=held, params=params, fallbacks=(), sources=sources)


def said(words: frozenset[str] | None) -> str | None:
    return None if words is None else " ".join(sorted(words))


def domain_command(plan: SessionPlan, cmd: dict) -> object:
    cid, epoch, now = cmd["id"], cmd["epoch"], at(cmd["now"])
    kind = cmd["t"]
    if kind == "Start":
        return StartSession(cid, epoch, now, SESSION, LEARNER, plan, CONSENT_EPOCH)
    if kind == "Move":
        text = said(cmd["text"]) or ""
        judged = {"ok": verdict(text), "none": None, "hash": verdict(text + " other"), "kind": verdict(text, kind="Refused"),
                  "revoked": verdict(text)}[cmd["verdict"]]
        revoked = frozenset({POLICY}) if cmd["verdict"] == "revoked" else frozenset()
        return CommitMove(cid, epoch, now, MoveType(cmd["mv"]), text, judged, revoked)
    if kind == "Record":
        text = said(cmd["text"])
        return RecordResponse(cid, epoch, now, cmd["pid"], RedactedText(text) if text is not None else None, Label(cmd["label"]), Band(cmd["band"]))
    if kind == "Pause":
        return PauseSession(cid, epoch, now, PauseReason(cmd["reason"]))
    if kind == "Resume":
        return ResumeSession(cid, epoch, now, f"conn-{cid}", cmd["gap"])
    return EndSession(cid, epoch, now, EndReason(cmd["reason"]))


# --- what to compare -------------------------------------------------------------------------------------------------------


def view(e) -> dict:
    """An event of the domain, as the data model names its fields."""
    kind = type(e).__name__
    if kind == "ResponseRecorded":
        return {"e": kind, "pid": e.pid, "qid": e.qid, "label": e.label.value, "band": e.band.value, "found": tuple(e.found),
                "misconception": e.misconception, "reading": e.reading and e.reading.value, "grade": e.grade and e.grade.value}
    if kind == "MoveCommitted":
        return {"e": kind, "mv": e.move.value, "pid": e.pid, "qid": e.qid, "ladderAfter": e.ladder_after, "redirectsAfter": e.redirects_after,
                "followAfter": e.follow_after, "frusAfter": e.frus_after, "misconception": e.misconception,
                "envelope": [m.value for m in e.envelope], "reason": e.policy_reason}
    if kind == "QuestionResolved":
        return {"e": kind, "qid": e.qid, "claim": e.claim.claim_id, "concepts": tuple(e.concepts), "step": e.step, "review": e.review,
                "outcome": e.outcome.value, "evidence": e.evidence and e.evidence.value, "grade": e.grade and e.grade.value, "ladder": e.ladder,
                "follow": e.follow, "frus": e.frus}
    if kind == "SessionClosed":
        return {"e": kind, "status": e.status.value, "reason": e.reason and e.reason.value, "activeS": e.active_s}
    if kind == "SessionPaused":
        return {"e": kind, "reason": e.reason.value}
    return {"e": kind, "epoch": e.epoch, "gap": e.gap_s, "discard": e.discard}


def model_view(e: dict) -> dict:
    return {k: v for k, v in e.items() if k not in ("cmd", "at", "text", "band") or (k == "band" and e["e"] == "ResponseRecorded")}


def words_of(text) -> frozenset[str] | None:
    if text is None:
        return None
    return frozenset((text.reveal() if isinstance(text, RedactedText) else text).split())


def same(state, model) -> None:
    """Every field of the state, as the model has it."""
    assert (state.status.value, state.end_reason.value if state.end_reason else None) == (model.status, model.reason)
    assert (state.cursor, state.epoch, state.stop_requested, state.safety_hold, state.reengage, state.seq, state.version) == (
        model.cursor, model.epoch, model.stopRequested, model.safetyHold, model.reengage, model.seq, len(model.log))
    assert state.active.total_seconds() == model.active and (state.last_now - at(0)).total_seconds() == model.lastNow
    assert state.applied == model.applied
    assert (state.phase.kind.value, *([state.phase.label.value] if state.phase.label else [])) == model.phase
    assert {c.claim_id for c in state.released} == model.released and {c.claim_id for c in state.articulated} == model.articulated
    assert [view(e) for e in state.resolutions] == [model_view(e) for e in model.resolutions]
    if model.q is None:
        assert state.q is None
    else:
        q = model.q
        assert (state.q.qid, state.q.step, state.q.claim.claim_id, state.q.ladder, state.q.redirects, state.q.follow, state.q.frus) == (
            q["qid"], q["step"], q["claim"], q["ladder"], q["redirects"], q["follow"], q["frus"])
    if model.lastPrompt is None:
        assert state.last_prompt is None
    else:
        p = model.lastPrompt
        assert (state.last_prompt.pid, state.last_prompt.move.value, state.last_prompt.qid, words_of(state.last_prompt.text)) == (
            p["pid"], p["move"], p["qid"], p["text"])
    if model.lastResponse is None:
        assert state.last_response is None
    else:
        r, d = model.lastResponse, state.last_response
        assert (d.pid, d.qid, d.label.value, tuple(d.found), d.misconception, d.band.value, d.reading and d.reading.value,
                d.grade and d.grade.value, d.stale, words_of(d.text)) == (
            r["pid"], r["qid"], r["label"], tuple(r["found"]), r["misconception"], r["band"], r["reading"], r["grade"], r["stale"], r["text"])


def same_rules(state, model, lm) -> None:
    """The envelope, the policy, the concealed words and the resume context."""
    assert sorted(m.value for m in allowed(state)) == sorted(lm.allowed(model))
    chosen, expected = policy(state), lm.policy(model)
    assert (chosen and (chosen.move.value, chosen.reason)) == (expected or None)
    for mv in lm.MOVES:
        assert {t.forms[0] for t in forbidden(state, MoveType(mv))} == lm.forbidden(model, mv), mv
    ctx, items = resume(state), lm.resume(model)
    assert (ctx.claim.claim_id if ctx.claim else None) == items["claim"]
    assert (ctx.last_prompt and ctx.last_prompt.pid) == (items["lastPrompt"] and items["lastPrompt"]["pid"])
    assert (ctx.last_response and ctx.last_response.stale) == (items["lastResponse"] and items["lastResponse"]["stale"])
    assert {c.claim_id for c in ctx.released} == items["released"] and {c.claim_id for c in ctx.articulated} == items["articulated"]
    assert [view(e) for e in ctx.outcomes] == [model_view(e) for e in items["outcomes"]]
    nxt = ctx.next
    detail = None if nxt is None else {"ReAsk": nxt.prompt and nxt.prompt.pid, "React": nxt.move and nxt.move.value, "Present": nxt.step}.get(nxt.kind.value)
    assert (nxt and (nxt.kind.value, detail)) == items["next"]


def agree(mine, theirs, lm) -> bool:
    """Whether the domain and the model took the command the same way; True when it was accepted with events."""
    if isinstance(theirs, lm.Rejected):
        assert isinstance(mine, Rejection), (mine, theirs)
        if theirs.code in GENERIC:
            assert mine.code == GENERIC[theirs.code], (mine, theirs)
        return False
    if theirs == []:
        assert mine == (), mine
        return False
    assert isinstance(mine, tuple), (mine, theirs)
    assert [view(e) for e in mine] == [model_view(e) for e in theirs]
    assert all(e.cmd_id == t["cmd"] and e.at == at(t["at"]) for e, t in zip(mine, theirs, strict=True))
    return True


def run(seed: int, steps: int = 150) -> dict:
    lm, check = formal()
    rng = random.Random(seed)
    for _ in range(40):
        spec = lm.make_plan(rng)
        plan = real_plan(spec)
        if plan is not None and lm.WF(spec):
            break
    else:
        return {}
    start = StartSession("start", 1, at(0), SESSION, LEARNER, plan, CONSENT_EPOCH)
    events = decide(None, start)
    assert isinstance(events, tuple)
    state, log = evolve(None, events[0]), [events[0]]
    model = lm.started(spec, {"id": "start", "now": 0})
    mood = check.MOODS[rng.choice(sorted(check.MOODS))]
    seen: dict = {}
    accepted: list[dict] = []
    for n in range(1, steps + 1):
        if state.status.terminal and rng.random() < 0.2:
            break
        cmd = check.random_cmd(model, rng, n, accepted, mood)
        cmd["epoch"] = max(1, cmd["epoch"])  # an epoch is at least 1: epoch 0 is no command
        mine, theirs = decide(state, domain_command(plan, cmd)), lm.decide(model, cmd)
        key = "rejected" if isinstance(theirs, lm.Rejected) else "duplicate" if theirs == [] else None
        if key:
            seen[key] = seen.get(key, 0) + 1
        if not agree(mine, theirs, lm):
            continue
        for e in mine:
            state = evolve(state, e)
            log.append(e)
        lm.apply(model, cmd, theirs)
        accepted.append(cmd)
        same(state, model)
        same_rules(state, model, lm)
        for name, j in J.items():
            assert j(state, tuple(log)), (seed, n, name)
        assert state == rehydrate(log) == o.ref_fold(log)
        for t in theirs:
            for what in (t.get("mv"), f"close:{t['status']}:{t['reason']}" if t["e"] == "SessionClosed" else None,
                         f"resolved:{t['evidence']}" if t["e"] == "QuestionResolved" else None,
                         f"read:{t['reading']}" if t["e"] == "ResponseRecorded" else None):
                if what:
                    seen[what] = seen.get(what, 0) + 1
    return seen


@pytest.mark.invariant("TUT-I1", "pt-trace")
@pytest.mark.invariant("TUT-I2", "pt-trace")
@pytest.mark.invariant("TUT-I3", "pt-trace")
@pytest.mark.invariant("TUT-I4", "pt-trace")
@pytest.mark.invariant("TUT-I5", "pt-trace")
@pytest.mark.invariant("TUT-I6", "pt-trace")
@pytest.mark.invariant("TUT-I7", "pt-trace")
@pytest.mark.invariant("TUT-I8", "pt-trace")
@pytest.mark.invariant("TUT-I9", "pt-trace")
@pytest.mark.invariant("TUT-I10", "pt-trace")
@settings(max_examples=60, deadline=None)
@given(st.integers(0, 2**31))
def test_the_domain_and_the_executable_model_agree_on_random_command_sequences(seed: int) -> None:
    run(seed)


def test_the_sequences_reach_every_move_and_every_close() -> None:
    lm, _ = formal()
    seen: dict = {}
    for seed in range(80):
        for key, count in run(seed).items():
            seen[key] = seen.get(key, 0) + count
    assert set(lm.MOVES) <= set(seen), sorted(set(lm.MOVES) - set(seen))
    for close in ("close:Completed:None", "close:Ended:TimeBudget", "close:Ended:LearnerStopped", "close:Ended:Safety"):
        assert seen.get(close), close
    for outcome in ("resolved:Independent", "resolved:Unverified", "resolved:Supported", "resolved:Explained", "read:Covers", "read:Partial",
                    "read:Misses"):
        assert seen.get(outcome), outcome
    assert seen["rejected"] > 100 and seen["duplicate"] > 0


# --- the plan: WF1 to WF4 ---------------------------------------------------------------------------------------------------


@settings(max_examples=300, deadline=None)
@given(st.integers(0, 2**31))
def test_the_domain_and_the_model_agree_on_whether_a_plan_is_well_formed(seed: int) -> None:
    lm, _ = formal()
    spec = lm.make_plan(random.Random(seed))
    plan = real_plan(spec)
    if plan is None:
        return
    outcome = decide(None, StartSession("start", 1, at(0), SESSION, LEARNER, plan, CONSENT_EPOCH))
    assert isinstance(outcome, tuple) == lm.WF(spec), (spec["defect"], lm.problems(spec), outcome)
    if not lm.WF(spec):
        assert isinstance(outcome, Rejection) and outcome.code == "ill_formed_plan"


def test_every_defect_of_the_model_is_one_the_domain_refuses() -> None:
    lm, _ = formal()
    refused: set[str] = set()
    for seed in range(1500):
        spec = lm.make_plan(random.Random(seed))
        plan = real_plan(spec)
        if spec["defect"] and plan is not None:
            assert isinstance(decide(None, StartSession("start", 1, at(0), SESSION, LEARNER, plan, CONSENT_EPOCH)), Rejection), spec["defect"]
            refused.add(spec["defect"])
    assert {"no-steps", "R<0", "K<0", "F<1", "B<=Wr", "Wr<0", "G<0", "empty-rubric", "claim-asked-twice", "claim-missing", "extra-claim",
            "element-ids", "misconception-ids", "term-shared", "held-out-shared"} <= refused, sorted(refused)


# --- the comparison can fail ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("edit", "what"), [
    (lambda lm, mp: mp.setitem(lm.W, "Uncertain", 2), "the weight of a hedge"),
    (lambda lm, mp: mp.setattr(lm, "H", 3), "the height of the ladder"),
    (lambda lm, mp: mp.setattr(lm, "S", 2), "the level that states the claim"),
])
def test_a_model_that_differs_from_the_domain_is_caught(monkeypatch: pytest.MonkeyPatch, edit, what: str) -> None:
    lm, _ = formal()
    edit(lm, monkeypatch)
    for seed in range(60):
        try:
            run(seed)
        except AssertionError:
            return
    pytest.fail(f"the differential test did not notice a model with another {what}")
