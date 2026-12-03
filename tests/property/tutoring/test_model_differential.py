"""The domain against the executable model of `formal/tutoring/` (specs/001-tutoring formal/tutoring/README.md): the same random command
sequences go through `decide` and `evolve` of the domain and through `decide` and `apply` of the model, and after every command they
must agree on whether it was accepted, rejected or a duplicate, on the events it produced, and on every field of the state; every J of
the oracles holds on the domain's side.

The model is a second, independent transcription of the data model (production code never imports it, and it never imports production
code; it is loaded here by path). One thing differs on purpose and is handled in the open:

* the model has neither variants, nor spelled-out forms, nor transliterations (a text is a set of tokens), so the texts of this test
  say a word of the plan as a whole word only.

The model carries the amendments of TUT-2026-11-28 b since TUT-2026-11-29 (S6.4: `concealed(s)` holds the word of the question about to be
asked; S9.4 is a conjunct of its checker); `test_the_model_before_the_amendment_accepts_what_the_domain_refuses` removes S6.4 from the
model in memory and shows the model of before accepting the `Ask` of a `Check` that says its word, which the domain refuses.
"""

from __future__ import annotations

import importlib.util
import random
from functools import cache
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    EndReason,
    EndSession,
    Grade,
    MoveType,
    PauseReason,
    PauseSession,
    PhaseKind,
    RecordResponse,
    ResumeSession,
    StartSession,
    decide,
    evolve,
    rehydrate,
)
from socratic_ai_tutor.tutoring.domain.values import text_hash
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import CONSENT_EPOCH, LEARNER, PLAN_REF, SESSION, at, verdict
from tests.property.tutoring.machine import J
from tests.property.tutoring.strategies import build_plan

C, M = Classification, MoveType
MODEL_PATH = Path(__file__).resolve().parents[3] / "formal" / "tutoring" / "lesson_model.py"
AMENDMENT = '''    elif s.phase == ("Ready",) and s.cursor < s.m and p["steps"][s.cursor][0] in ("Elicit", "Check"): c.add(p["item"][p["steps"][s.cursor][1]])
'''  # S6.4 as the model carries it: the line of `concealed` that hides the word of the question about to be asked


def load_model(amended: bool):
    source = MODEL_PATH.read_text(encoding="utf-8")
    if not amended:
        assert source.count(AMENDMENT) == 1, "the model changed: re-read the amendment S6.4 of TUT-2026-11-28 b"
        source = source.replace(AMENDMENT, "")
    spec = importlib.util.spec_from_file_location("lesson_model_formal" + ("" if amended else "_unamended"), MODEL_PATH)
    module = importlib.util.module_from_spec(spec)
    exec(compile(source, str(MODEL_PATH), "exec"), module.__dict__)
    return module


pytestmark = pytest.mark.skipif(
    not MODEL_PATH.exists(),
    reason="formal/tutoring/lesson_model.py is not in this copy of the repository (tools/run_mutants.py and run_mutmut.py copy only "
           "src, tests and pyproject.toml); the differential test runs in the working tree and in CI")


@cache
def model_module(amended: bool = True):
    return load_model(amended)


# --- the same plan for both ---------------------------------------------------------------------------------------------------


def model_plan(plan) -> dict:
    token = lambda o_: "L_" + o_.item_id  # noqa: E731
    p = plan.params
    return dict(steps=[(s.kind.value, s.o.item_id if s.o else None, s.conceals) for s in plan.steps],
                O={x.item_id for x in plan.new_objectives}, Rv={x.item_id for x in plan.review_objectives},
                item={w.o.item_id: token(w.o) for w in plan.words}, heldOut={token(w.o) for w in plan.held_out},
                H=p.hint_levels, R=p.redirects, F=p.frustration_threshold, B=p.budget_s, Wr=p.wrap_up_reserve_s, G=p.discard_gap_s)


def started(plan):
    domain = decide(None, StartSession("start", 1, at(0), SESSION, LEARNER, PLAN_REF, plan, CONSENT_EPOCH))
    assert isinstance(domain, tuple)
    state = evolve(None, domain[0])
    spec = model_plan(plan)
    assert model_module().WF(spec)
    model = model_module().Session(spec, 0)
    model.applied.add("start")
    model.seq = 1
    model.log.append(dict(e="SessionStarted", cmd="start"))
    return state, [domain[0]], model


def words(plan, tokens: list[str]) -> str:
    """A tutor text whose words are the tokens: a token `L_x` is the lexeme of word `x`."""
    lexeme = {"L_" + w.o.item_id: w.leak.lexeme for w in (*plan.words, *plan.held_out)}
    return " ".join(lexeme.get(t, t) for t in tokens)


def both(rng: random.Random, plan, model, state, n: int, history: list):
    """A random command, valid or not, as a pair: the domain's and the model's."""
    spec = model.plan
    kind = rng.choices(["Move", "Record", "Pause", "Resume", "End"], [55, 32, 3, 5, 0.25])[0]
    epoch = model.epoch + (1 if kind == "Resume" else 0)
    r = rng.random()
    epoch = max(1, epoch + (-1 if r < .03 else 1 if r < .05 else 0))  # an epoch is at least 1: epoch 0 is no command
    now = model.lastNow + rng.choice([0, 1, 2, 3, 5, 10, 30]) if rng.random() > .02 else model.lastNow - 1
    cid = f"c{n}"
    if history and rng.random() < .04:  # a redelivery of an earlier command, with its own id
        cid = rng.choice(history)[0]["id"]
    common = dict(id=cid, t=kind, epoch=epoch, now=now)
    if kind == "Move":
        allowed = sorted(model_module().allowed(model))
        mv = rng.choice(allowed) if allowed and rng.random() < .93 else rng.choice(model_module().MOVES)
        vocab = list(spec["item"].values()) + sorted(spec["heldOut"]) + ["alpha", "beta", "gamma"]
        text = set(rng.sample(vocab, rng.randint(1, 3)))
        if rng.random() < .5:
            text = {x for x in text if not x.startswith("L_")} or {"alpha"}
        if mv in ("Confirm", "Reveal") and model.q is not None and rng.random() < .7:
            text.add(spec["item"][model.q["o"]])
        if (mv == "Ask" and model.cursor < model.m and rng.random() < .3  # the case of the amendment: the word of the step asked
                and spec["steps"][model.cursor][1] is not None):
            text.add(spec["item"][spec["steps"][model.cursor][1]])
        ok = rng.random() < .97
        model_cmd = dict(common, mv=mv, text=frozenset(text), verdict_ok=ok)
        said = words(plan, sorted(text))
        judged = verdict(said) if ok else None
        domain_cmd = CommitMove(cid, epoch, at(now), MoveType(mv), said, judged, frozenset())
    elif kind == "Record":
        pid = model.lastPrompt["pid"] if model.lastPrompt and rng.random() < .92 else f"c{rng.randint(0, n)}"
        c = rng.choices(model_module().CLASSES, [18, 10, 18, 10, 10, 8, 5, 3, 1.5])[0]
        r2 = rng.random()
        grade = (None if r2 < .02 else "Doubtful" if r2 < .30 else "Confident") if c == "Correct" else (rng.choice(model_module().GRADES) if r2 < .02 else None)
        model_cmd = dict(common, pid=pid, c=c, grade=grade)
        domain_cmd = RecordResponse(cid, epoch, at(now), pid, RedactedText("a synthetic answer"), Classification(c), grade and Grade(grade))
    elif kind == "Pause":
        model_cmd = common
        domain_cmd = PauseSession(cid, epoch, at(now), PauseReason.NO_RESPONSE)
    elif kind == "Resume":
        gap = rng.choice([5, 20, 31, 100, 90000])
        model_cmd = dict(common, gap=gap)
        domain_cmd = ResumeSession(cid, epoch, at(now), f"conn-{n}", gap)
    else:
        reason = rng.choice(["GuardianStopped", "ConsentRevoked", "Abandoned", "ProtocolWindow"])
        model_cmd = dict(common, reason=reason)
        domain_cmd = EndSession(cid, epoch, at(now), EndReason(reason))
    return domain_cmd, model_cmd


def same(state, model) -> None:
    """Every field of the state, as the model has it."""
    assert (state.status.value, state.end_reason.value if state.end_reason else None) == (model.status, model.reason)
    assert (state.cursor, state.epoch, state.stop_requested, state.safety_hold, state.reengage) == (
        model.cursor, model.epoch, model.stopRequested, model.safetyHold, model.reengage)
    assert state.active.total_seconds() == model.active and (state.last_now - at(0)).total_seconds() == model.lastNow
    assert (state.seq, len(state.applied)) == (model.seq, len(model.applied)) and state.applied == model.applied
    phase = (state.phase.kind.value,) + ((state.phase.classification.value,) if state.phase.kind is PhaseKind.RESPONDED else ())
    assert phase == model.phase
    assert {x.item_id for x in state.introduced} == model.introduced and {x.item_id for x in state.learned} == model.learned
    if model.q is None:
        assert state.q is None
    else:
        q = model.q
        assert (state.q.qid, state.q.step, state.q.o.item_id, state.q.kind.value, state.q.hint, state.q.redirects, state.q.frus) == (
            q["qid"], q["step"], q["o"], q["kind"], q["hint"], q["redirects"], q["frus"])
    if model.lastPrompt is None:
        assert state.last_prompt is None
    else:
        assert (state.last_prompt.pid, state.last_prompt.move.value, state.last_prompt.qid) == (
            model.lastPrompt["pid"], model.lastPrompt["move"], model.lastPrompt["qid"])
    if model.lastResponse is None:
        assert state.last_response is None
    else:
        r = model.lastResponse
        assert (state.last_response.pid, state.last_response.qid, state.last_response.classification.value,
                state.last_response.grade and state.last_response.grade.value, state.last_response.stale) == (
            r["pid"], r["qid"], r["c"], r["grade"], r["stale"])


def run(seed: int, steps: int = 150) -> dict:
    rng = random.Random(seed)
    layout = (rng.randint(1, 3), rng.randint(0, 2), rng.getrandbits(20),
              (rng.randint(1, 3), rng.randint(0, 2), rng.randint(1, 4), rng.choice([60, 120, 400, 2000]), rng.choice([0, 10, 30]), 30),
              rng.random() < .5, rng.randint(0, 5))
    plan = build_plan(*layout)
    state, log, model = started(plan)
    seen: dict = {}
    accepted = []
    for n in range(steps):
        if state.status.terminal and rng.random() < .2:
            break
        before_state, before_log = state, list(log)
        domain_cmd, model_cmd = both(rng, plan, model, state, n + 1, accepted)
        mine = decide(state, domain_cmd)
        theirs = model_module().decide(model, model_cmd)
        if theirs is None:
            assert isinstance(mine, Rejection), (seed, n, domain_cmd, mine)
            seen["rejected"] = seen.get("rejected", 0) + 1
            continue
        if theirs == []:
            assert mine == (), (seed, n)
            seen["duplicate"] = seen.get("duplicate", 0) + 1
            continue
        assert isinstance(mine, tuple) and [type(e).__name__ for e in mine] == [e["e"] for e in theirs], (seed, n, mine, theirs)
        for e in mine:
            state = evolve(state, e)
            log.append(e)
        model_module().apply(model, model_cmd, theirs)
        accepted.append((model_cmd, mine))
        same(state, model)
        for name, j in J.items():
            assert j(state, tuple(log)), (seed, n, name)
        assert state == rehydrate(log) == o.ref_fold(log)
        for e in theirs:
            if e["e"] == "MoveCommitted":
                seen[e["mv"]] = seen.get(e["mv"], 0) + 1
            if e["e"] == "SessionClosed":
                key = f"close:{e['status']}:{e['reason']}"
                seen[key] = seen.get(key, 0) + 1
        del before_state, before_log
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
@given(st.integers(0, 2 ** 31))
def test_the_domain_and_the_executable_model_agree_on_random_command_sequences(seed: int) -> None:
    run(seed)


def test_the_sequences_reach_every_move_and_every_close() -> None:
    seen: dict = {}
    for seed in range(60):
        for key, count in run(seed).items():
            seen[key] = seen.get(key, 0) + count
    assert {m.value for m in MoveType} <= set(seen), sorted(set(m.value for m in MoveType) - set(seen))
    for close in ("close:Completed:None", "close:Ended:TimeBudget", "close:Ended:ChildStopped", "close:Ended:Safety"):
        assert seen.get(close), close
    assert seen["rejected"] > 100 and seen["duplicate"] > 0


# --- the amendment of TUT-2026-11-28 b, carried by the model since TUT-2026-11-29 -------------------------------------------------


def test_the_model_before_the_amendment_accepts_what_the_domain_refuses() -> None:
    """The `Ask` of the `Check` of brave says brave: the data model as written accepts it, the amended guard refuses it."""
    from tests.property.tutoring.factories import Lesson, brave_plan
    plan = brave_plan()
    spec = model_plan(plan)
    steps = [("Move", "Narrate"), ("Move", "Ask"), ("Record", "Correct"), ("Move", "Confirm"), ("Move", "AskOpen"), ("Record", "Partial"),
             ("Move", "Acknowledge")]
    results = {}
    for label, module in (("unamended", model_module(False)), ("amended", model_module(True))):
        model = module.Session(spec, 0)
        model.applied.add("start")
        for n, (kind, what) in enumerate(steps, start=1):
            cmd = dict(id=f"c{n}", t=kind, epoch=1, now=n)
            if kind == "Move":
                cmd.update(mv=what, text=frozenset({"alpha"}), verdict_ok=True)
                if what == "Confirm":
                    cmd["text"] = frozenset({"L_w-brave"})
            else:
                cmd.update(pid=model.lastPrompt["pid"], c=what, grade="Confident" if what == "Correct" else None)
            events = module.decide(model, cmd)
            assert events, (label, n, kind, what)
            module.apply(model, cmd, events)
        ask = dict(id="c8", t="Move", epoch=1, now=8, mv="Ask", text=frozenset({"L_w-brave"}), verdict_ok=True)
        results[label] = module.decide(model, ask)
    assert results["unamended"] and results["amended"] is None
    L = Lesson(plan, step_s=1)
    for what, text in [(M.NARRATE, "A little bird sat."), (M.ASK, "What is it called?"), (C.CORRECT, None), (M.CONFIRM, "Yes, brave!"),
                       (M.ASK_OPEN, "Tell me more?"), (C.PARTIAL, None), (M.ACKNOWLEDGE, "Lovely.")]:
        assert not isinstance(L.hear(what) if isinstance(what, Classification) else L.say(what, text), Rejection)
    refused = L.say(M.ASK, "What was the word, brave?")
    assert isinstance(refused, Rejection) and refused.code == "leak" and text_hash("x") is not None
