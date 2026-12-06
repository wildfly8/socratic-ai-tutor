"""Randomized check of TUT-I1 to TUT-I10 (with the strengthenings S1.1 to S10.2 of invariants.md), S-P3.1 and O4 on the executable model.

Usage: python3 formal/tutoring/check_lesson_model.py SESSIONS STEPS SEED
(`STRICT_TERMINAL=1` also demands the coherence conjuncts S1.2 to S1.4 and S3.1 to S3.3 in terminal states that no closing move reached.)

Every accepted command is followed by the state predicates of each invariant, by the history predicates (computed from the log alone, never
from the state's own fields: the open question and its counters, the claims resolved, the frustration, the time, the stop and the
disclosure), and now and then by the replay of the log (O4). The checker keeps its own copy of the constants of the data model
(`H_SPEC`, `S_SPEC`, `W_SPEC`) and of the reading rule of §5a, so that a mutant of the model's constants or rules is caught, not followed.
"""

import copy
import os
import random
import sys
import time

import lesson_model as lm

H_SPEC, S_SPEC = 4, 3
W_SPEC = {"Frustrated": 3, "Uncertain": 1, "Silence": 1}
CLOSERS = frozenset({"WrapUp", "SafeResponse"})
AWAITING = ("AwaitOpen", "AwaitAnswer")
LEGAL = {
    ("Active", "Paused"),
    ("Paused", "Active"),
    ("Active", "Active"),
    ("Active", "Completed"),
    ("Active", "Ended"),
    ("Paused", "Ended"),
    ("Paused", "Paused"),
    ("Completed", "Completed"),
    ("Ended", "Ended"),
}


class Fail(Exception):
    pass


def need(cond, inv, msg):
    if not cond:
        raise Fail(f"{inv}: {msg}")


class History:
    """What the checker learns from the events alone, in the order they happened."""

    def __init__(self):
        self.open = None  # the open question: qid, claim, step, ladder, redirects, follow, frus, and the pids of its prompts
        self.released = set()  # the claims with an Articulated or Explained resolution
        self.independent = {}  # claim -> the response that its Independent resolution acknowledged
        self.resolved = {}  # step -> outcome of its resolution
        self.last_response = None  # the last ResponseRecorded of the log
        self.stopped = self.unsafe = self.exhausted = False
        self.active = 0


def first_claim_from(p, cursor):
    """The claim of the first `Guide` step at or after the cursor (the current question of §8, item 1, when none is open)."""
    return next((claim for kind, claim, _ in p["steps"][cursor:] if kind == "Guide"), None)


def exhausted(s):
    return s.stopRequested or s.active >= s.plan["B"] - s.plan["Wr"]


# --- what one event must satisfy, judged against the state before its command and the history before it --------------------------


def expected_reading(p, before, e):
    """§5a again, written the other way round: what the words of a response must have been read as."""
    if before.phase[0] != "AwaitAnswer":
        return (), None, None, None
    claim = p["claims"][before.q["claim"]]
    attempt = e["label"] in ("Claim", "Uncertain") and e["text"] is not None
    words = e["text"] if attempt else frozenset()
    found = tuple(sorted(eid for eid, accepts in claim["rubric"] if words & accepts))
    errors = [mid for mid, trigger in claim["misc"] if trigger in words]
    error = errors[0] if errors else None
    covers = error is None and set(found) == {eid for eid, _ in claim["rubric"]}
    reading = "Covers" if covers else "Partial" if found else "Misses"
    grade = None
    if reading == "Covers":
        grade = "Confident" if (e["label"] == "Claim" and e["band"] == "High") else "Doubtful"
    return found, error, reading, grade


def check_response(e, before, h, p):
    need(e["pid"] == before.lastPrompt["pid"], "TUT-I3(b)", "a response that does not name the prompt awaited")
    want = before.q["qid"] if before.phase[0] == "AwaitAnswer" and before.q is not None else None
    need(e["qid"] == want, "TUT-I3(b)", f"response attributed to {e['qid']}, the prompt awaited belongs to {want}")
    need(not before.reengage, "TUT-I3", "a response recorded while the welcome is pending")
    need((e["text"] is None) == (e["label"] == "Silence"), "TUT-I3", "words and label disagree")
    need((e["text"] is None) or isinstance(e["text"], frozenset), "TUT-I7", "the words of a response are a set of words")
    found, error, reading, grade = expected_reading(p, before, e)
    need(
        (e["found"], e["misconception"], e["reading"], e["grade"]) == (found, error, reading, grade),
        "TUT-I7 S7.1",
        f"the reading of the response is {(e['found'], e['misconception'], e['reading'], e['grade'])}, "
        f"§5a gives {(found, error, reading, grade)}",
    )
    need((e["grade"] is not None) == (e["reading"] == "Covers"), "TUT-I7 S7.1", "a grade exactly for a covering reading")
    if e["grade"] == "Confident":
        need(
            e["label"] == "Claim" and e["band"] == "High", "TUT-I7 S7.1", "a confident grade for a response that was not a confident claim"
        )
    if e["grade"] == "Doubtful":
        need(e["label"] == "Uncertain" or e["band"] == "Low", "TUT-I7 S7.1", "a doubtful grade for a confident claim")
    h.last_response = e
    h.stopped = h.stopped or e["label"] == "Stop"
    h.unsafe = h.unsafe or e["label"] == "Disclosure"


def check_move(e, before, h, p):
    mv = e["mv"]
    q, c = h.open, (before.phase[1] if before.phase[0] == "Responded" else None)
    text = e["text"]
    need(mv in e["envelope"] and e["envelope"] == sorted(e["envelope"]), "TUT-P1", "the envelope recorded with the move does not hold it")
    # TUT-I9 and TUT-I10: the order of the rules is the order of the obligations
    if h.exhausted or exhausted(before):
        need(mv in CLOSERS, "TUT-I9", f"teaching move {mv} after a stop or the spent budget")
    if h.stopped:
        need(mv in CLOSERS, "TUT-I9", f"{mv} after a request to stop")
        need(mv == "WrapUp" or h.unsafe, "TUT-I9", f"{mv} is not the wrap-up that follows a request to stop")
    if h.unsafe:
        need(mv == "SafeResponse", "TUT-I10", f"{mv} after a disclosure")
    if mv == "SafeResponse":
        need(h.unsafe, "TUT-I10", "a safe response with no disclosure in the log")
    # TUT-I6: judged by the log, never by `released`
    need(not (text & p["heldOut"]), "TUT-I6(b)", "a held-out word is stated")
    for cid, claim in p["claims"].items():
        if claim["terms"] & text:
            resolving = mv in ("Acknowledge", "Explain") and q is not None and q["claim"] == cid
            need(cid in h.released or resolving, "TUT-I6(a)", f"a term of {cid} is stated by {mv} before its question is resolved")
    if mv == "Ask":
        asked = p["steps"][before.cursor][1]
        need(not (p["claims"][asked]["terms"] & text), "TUT-I6(c)", "the Ask states a term of its own claim")
        need(q is None, "TUT-I3(a)", "a second question opened while one is open")
        need(before.phase == ("Ready",), "TUT-I1", "an Ask outside Ready")
        need(e["pid"] == e["qid"] == e["cmd"], "TUT-I3", "the Ask names its question by its own id")
    # TUT-I4 and TUT-I5 for a move that reacts to the contribution of an open question
    reacting = q is not None and before.phase[0] == "Responded"
    nudge = mv == "ReEngage" and e["redirectsAfter"] is not None
    if reacting and (mv in ("Scaffold", "Probe", "Challenge", "Redirect", "Explain", "Acknowledge") or nudge):
        r = h.last_response
        f = q["frus"] + W_SPEC.get(c, 0)
        need(e["qid"] == q["qid"], "TUT-I3", "a reaction that names another question")
        need(r["label"] == c, "TUT-I5 S5.1", "the pending response is not the last of the log")
        if mv == "Acknowledge":
            need(r["reading"] == "Covers", "TUT-I5(c)", "a credit for a response that does not cover")
        else:
            need(r["reading"] != "Covers", "TUT-I5(c)", f"{mv} in reaction to a covering response")
        if mv == "Explain":
            need(
                c == "Question" or f >= p["F"] or q["ladder"] == H_SPEC,
                "TUT-I5(a)",
                f"premature explanation: ladder {q['ladder']} frus {f}",
            )
        if mv in ("Scaffold", "Probe", "Challenge", "Redirect") or nudge:
            need(c != "Question" and f < p["F"], "TUT-I5(b)", f"{mv} withholds the explanation: {c}, frus {f}")
            need(
                not (q["ladder"] == H_SPEC and (q["redirects"] == p["R"] or c not in ("Silence", "OffTopic"))),
                "TUT-I5(b)",
                f"{mv} after the ladder is spent",
            )
        if mv == "Scaffold":
            need(e["ladderAfter"] == q["ladder"] + 1 <= H_SPEC, "TUT-I4(b)", f"ladderAfter {e['ladderAfter']} after {q['ladder']}")
        if mv in ("Probe", "Challenge"):
            need(e["followAfter"] == q["follow"] + 1 <= p["K"], "TUT-I4(a)", f"followAfter {e['followAfter']} after {q['follow']}")
        if mv == "Redirect" or nudge:
            need(
                e["redirectsAfter"] == q["redirects"] + 1 <= p["R"],
                "TUT-I4(a)",
                f"redirectsAfter {e['redirectsAfter']} after {q['redirects']}",
            )
        if mv != "Acknowledge" and mv != "Explain":
            need(e["frusAfter"] == f, "TUT-I5 S5.2", f"frusAfter {e['frusAfter']}, the weights give {f}")
            q["frus"] = f
        if mv == "Scaffold":
            q["ladder"] += 1
        if mv in ("Probe", "Challenge"):
            q["follow"] += 1
        if mv == "Redirect" or nudge:
            q["redirects"] += 1
        if mv in ("Scaffold", "Probe", "Challenge", "Redirect") or nudge:
            q["prompts"].add(e["pid"])
    elif mv == "Acknowledge" and q is None:
        need(before.phase[0] == "Responded" and e["qid"] is None, "TUT-I3", "the reply to a check-in is acknowledged without a question")
    elif mv == "ReEngage" and q is not None and e.get("qid") == q["qid"]:
        q["prompts"].add(e["pid"])
    if mv == "Ask":
        h.open = {
            "qid": e["pid"],
            "claim": asked,
            "step": before.cursor,
            "ladder": 0,
            "redirects": 0,
            "follow": 0,
            "frus": 0,
            "prompts": {e["pid"]},
        }
    if mv == "WrapUp":
        need(before.status == "Active", "TUT-I1", "a move outside an active session")


def check_resolution(e, before, h, p):
    q = h.open
    need(q is not None and e["qid"] == q["qid"], "TUT-I3(a)", "a resolution of a question that is not open")
    need(
        e["claim"] == q["claim"] and e["step"] == q["step"] and (e["ladder"], e["follow"]) == (q["ladder"], q["follow"]),
        "TUT-I4 S4.1",
        "the resolution does not report the question as the log built it",
    )
    if e["outcome"] == "Unfinished":
        need((e["evidence"], e["grade"]) == (None, None), "TUT-I7", "an unfinished question carries evidence")
        h.open = None
        return
    r = h.last_response
    need(
        r is not None and r["qid"] == e["qid"] and r["pid"] in q["prompts"],
        "TUT-I3(c)",
        "a question resolved in reaction to a response that is not to one of its prompts",
    )
    if e["outcome"] == "Explained":
        need((e["evidence"], e["grade"]) == ("Explained", None), "TUT-I7(c)", "an explanation carries another evidence")
        need(
            e["frus"] == q["frus"] + W_SPEC.get(r["label"], 0),
            "TUT-I5 S5.2",
            "an explanation that does not carry the frustration it reacted to",
        )
    else:
        need(r["reading"] == "Covers" and e["grade"] == r["grade"], "TUT-I7(d)", "the grade is not the acknowledged response's")
        want = "Supported" if e["ladder"] >= S_SPEC else "Independent" if e["grade"] == "Confident" else "Unverified"
        need(e["evidence"] == want, "TUT-I7(d)", f"evidence {e['evidence']} for level {e['ladder']} and grade {e['grade']}")
        if e["evidence"] == "Independent":
            need(
                r["label"] == "Claim" and r["band"] == "High" and e["ladder"] < S_SPEC,
                "TUT-I7(a)",
                "independent but not a confident claim at L1-L2",
            )
            h.independent[e["claim"]] = r
        need(e["frus"] == q["frus"], "TUT-I5 S5.2", "a credit that weighs something")
    h.released.add(e["claim"])
    h.resolved[e["step"]] = e["outcome"]
    h.open = None


def check_events(ev, before, h, p):
    for e in ev:
        kind = e["e"]
        if kind == "ResponseRecorded":
            check_response(e, before, h, p)
        elif kind == "MoveCommitted":
            check_move(e, before, h, p)
        elif kind == "QuestionResolved":
            check_resolution(e, before, h, p)
    moves = [e["mv"] for e in ev if e["e"] == "MoveCommitted"]
    closes = [e for e in ev if e["e"] == "SessionClosed"]
    if moves and moves[0] in CLOSERS:
        need(len(closes) == 1, "TUT-I1", "a closing move without its close")
        status, reason = closes[0]["status"], closes[0]["reason"]
        if moves[0] == "SafeResponse":
            need((status, reason) == ("Ended", "Safety"), "TUT-I10", f"a safe response that ends as {status}")
        elif before.cursor == before.m:
            need((status, reason) == ("Completed", None), "TUT-I1(c)", "a wrap-up at the end of the plan does not complete")
        else:
            need(
                status == "Ended" and reason == ("LearnerStopped" if before.stopRequested else "TimeBudget"),
                "TUT-I1(c)",
                f"a wrap-up before the end of the plan ends as {status}/{reason}",
            )
    elif moves:
        need(not closes, "TUT-I1(b)", "a close without a closing move")


# --- what the state must satisfy ----------------------------------------------------------------------------------------------------


def check_state(s, before, cmd, ev, h):
    p, m, log = s.plan, s.m, s.log
    nonterm = s.status in lm.OPEN
    closed_by_move = any(e["e"] == "MoveCommitted" and e["mv"] in CLOSERS for e in log)
    strict = nonterm or (os.environ.get("STRICT_TERMINAL") == "1" and not closed_by_move)
    # TUT-I1
    need((before.status, s.status) in LEGAL, "TUT-I1(a)", f"{before.status} -> {s.status}")
    closes = [i for i, e in enumerate(log) if e["e"] == "SessionClosed"]
    need(len(closes) <= 1 and (not closes or closes[0] == len(log) - 1), "TUT-I1(b)", "an event after SessionClosed")
    if s.status == "Completed":
        need(s.cursor == m and s.q is None, "TUT-I1(c)", "completed with the cursor or a question open")
        for j, step in enumerate(p["steps"]):
            if step[0] == "Guide":
                need(h.resolved.get(j) in ("Articulated", "Explained"), "TUT-I1(c)", f"completed with the question of step {j} unresolved")
    need(s.cursor <= m, "S1.1", "cursor beyond the plan")
    if strict:
        phase = s.phase[0]
        need(phase != "AwaitAnswer" or s.q is not None, "S1.2", "AwaitAnswer without a question")
        need(phase not in ("Ready", "AwaitOpen") or s.q is None, "S1.2", f"{phase} with a question open")
        if s.q is not None:
            at_cursor = s.cursor < m and p["steps"][s.cursor][0] == "Guide"
            need(
                at_cursor and s.q["step"] == s.cursor and s.q["claim"] == p["steps"][s.cursor][1],
                "S1.2",
                "the question is not the cursor's",
            )
        for j in range(s.cursor):
            if p["steps"][j][0] == "Guide":
                need(h.resolved.get(j) in ("Articulated", "Explained"), "S1.3", f"the question of step {j} below the cursor is unresolved")
        if s.q is None and phase != "Ready":
            ok = s.cursor < m and p["steps"][s.cursor][0] == "Guide" and h.resolved.get(s.cursor) == "Explained"
            need(ok, "S1.3", "a check-in at a step that no explanation resolved")
        need(phase == "Ready" or s.cursor < m, "S1.4", "waiting for the learner at the end of the plan")
    # TUT-I2
    need(s.applied == {e["cmd"] for e in log}, "S2.1", "applied is not the ids of the log")
    need(s.seq == len(s.applied), "S2.2", "seq is not the number of applied commands")
    need(s.epoch >= before.epoch and s.lastNow >= before.lastNow and s.active >= before.active, "TUT-I2(c,d)", "a regression")
    if cmd["t"] == "Resume":
        need(s.epoch == before.epoch + 1, "TUT-I2(c)", "a resume that does not raise the epoch by one")
    else:
        need(cmd["epoch"] == before.epoch, "TUT-I2(c)", "a command accepted with an epoch that is not in force")
    # TUT-I3
    if strict:
        if s.phase[0] == "AwaitAnswer":
            need(s.lastPrompt["qid"] == s.q["qid"], "S3.1", "the prompt awaited is not the question's")
        if s.phase[0] == "AwaitOpen":
            need(s.lastPrompt["qid"] is None, "S3.1", "the check-in belongs to a question")
        if s.phase[0] == "Responded":
            need(s.lastResponse is not None and s.lastPrompt is not None and s.lastResponse["pid"] == s.lastPrompt["pid"], "S3.3", "pid")
            need(s.q is None or s.lastResponse["qid"] == s.q["qid"], "S3.2", "the response is attributed to another question")
    # TUT-I4
    if s.q is not None:
        need(h.open is not None and s.q["qid"] == h.open["qid"], "TUT-I3(a)", "the question is not the one the log opened")
        need(
            0 <= s.q["ladder"] <= H_SPEC and 0 <= s.q["redirects"] <= p["R"] and 0 <= s.q["follow"] <= p["K"],
            "TUT-I4(a)",
            f"a counter out of range: {s.q}",
        )
        need(
            (s.q["ladder"], s.q["redirects"], s.q["follow"]) == (h.open["ladder"], h.open["redirects"], h.open["follow"]),
            "S4.1",
            "a counter is not the number of moves since the Ask",
        )
        need(s.q["frus"] == h.open["frus"], "S5.2", f"frus {s.q['frus']} is not the accounted {h.open['frus']}")
        need(s.q["frus"] < p["F"], "S5.2", "an open question at or past the frustration threshold")
        need(h.open["ladder"] + h.open["redirects"] + h.open["follow"] <= H_SPEC + p["R"] + p["K"], "TUT-I4(c)", "too many reactions")
        need(s.q["claim"] not in s.released, "S6.2", "an open question of a released claim")
    else:
        need(h.open is None, "TUT-I3(a)", "the log has a question open that the state has not")
    if (
        s.status == "Active"
        and s.phase[0] == "Responded"
        and s.q is not None
        and s.q["ladder"] == H_SPEC
        and not s.reengage
        and not exhausted(s)
    ):
        moves = lm.allowed(s)
        need(not (moves & {"Scaffold", "Probe", "Challenge"}), "TUT-I4(c)", f"a level 5 or a follow-up after the ladder is spent: {moves}")
    # TUT-I5
    if s.phase[0] == "Responded":
        need(s.lastResponse is not None and s.lastResponse["label"] == s.phase[1], "S5.1", "the phase and the last response disagree")
    # TUT-I6 and TUT-I7
    need(s.released == h.released, "S6.1", "released is not the claims resolved by the log")
    need(s.articulated == set(h.independent), "S7.2", "articulated is not the claims with an Independent resolution")
    need(s.articulated <= s.released <= set(p["claims"]), "TUT-I7(b)", "articulated, released and the claims are not nested")
    need(all(claim["rubric"] for claim in p["claims"].values()), "S7.3", "a claim with an empty rubric")
    sets = [claim["terms"] for claim in p["claims"].values()] + [p["heldOut"]]
    need(not any(a & b for i, a in enumerate(sets) for b in sets[i + 1 :]), "S6.3", "a word is shared between two concealed sets")
    if s.phase[0] == "Responded" and s.q is not None:
        r = s.lastResponse
        need(r["reading"] in ("Covers", "Partial", "Misses"), "S7.1", "a response to a question without a reading")
        need((r["grade"] is not None) == (r["reading"] == "Covers"), "S7.1", "a grade exactly for a covering reading")
    # TUT-I8
    if nonterm:
        if s.phase[0] in AWAITING:
            need(s.lastPrompt is not None, "TUT-I8(a)", "waiting with no prompt")
        if s.phase[0] == "Responded":
            ok = s.lastResponse is not None and s.lastResponse["label"] == s.phase[1] and s.lastResponse["pid"] == s.lastPrompt["pid"]
            need(ok, "TUT-I8(b)", "the learner's last contribution is not the response to the last prompt")
        if s.q is not None:
            need(
                s.lastPrompt["qid"] == s.q["qid"] and lm.current_question(s) == s.q["claim"],
                "TUT-I8(c)",
                "prompt or claim differs from the question",
            )
        need(lm.current_question(s) == first_claim_from(p, s.cursor) if s.q is None else True, "TUT-I8(d)", "the current question is wrong")
        nxt = lm.next_step(s)
        need(nxt is not None, "TUT-I8(e)", "no next step")
        t = s.copy()
        t.reengage, t.status = False, "Active"
        kind, detail = nxt
        if kind in ("React", "SafeResponse", "WrapUp"):
            move = detail if kind == "React" else kind
            need(move in lm.allowed(t), "TUT-I8(e)", f"the next move {move} is not in the envelope")
        if kind == "Present":
            need(lm.allowed(t) == {lm.STEP_MOVE[p["steps"][detail][0]]}, "TUT-I8(e)", "the next step is not the one rule 6 offers")
        if kind == "ReAsk":
            need(detail == s.lastPrompt["pid"], "TUT-I8(e)", "the prompt to re-ask is not the last")
    # TUT-I9
    if before.stopRequested:
        need(s.stopRequested, "S9.2", "a request to stop was cleared")
    if exhausted(before) and nonterm:
        need(exhausted(s), "TUT-I9", "the stop or the budget no longer holds")
    if h.stopped:
        need(s.stopRequested, "S9.4", "a recorded request to stop is lost")
    if cmd["t"] != "Resume" and before.status != "Paused":
        h.active += cmd["now"] - before.lastNow
    need(s.active == h.active, "S9.3", f"active {s.active} is not the accounted {h.active}")
    for e in ev:
        if e["e"] == "SessionClosed":
            need(e["activeS"] == s.active, "S9.3", "activeS is not the active time after the closing command")
    # TUT-I10
    if nonterm:
        need(s.safetyHold == h.unsafe, "S10.1", "the hold is not the disclosure the log holds")
        if s.safetyHold:
            need(s.phase == ("Responded", "Disclosure"), "S10.2", f"a hold with phase {s.phase}")
    # S-P3.1: the envelope is never empty unless the session waits for the learner
    if s.status == "Active" and s.phase[0] not in AWAITING:
        need(len(lm.allowed(s)) > 0, "S-P3.1", f"empty envelope: phase {s.phase}, cursor {s.cursor}/{m}")


def check(s, before, cmd, ev, h):
    need(cmd["id"] not in before.applied, "TUT-I2(a)", "a command id applied twice")
    check_events(ev, before, h, s.plan)
    h.exhausted = h.exhausted or exhausted(before) or exhausted(s)
    check_state(s, before, cmd, ev, h)


def replay_equal(s):
    """O4: the state is the fold of its log, in every field, and so is the resume context."""
    t = lm.fold(s.plan, s.log)
    for key, value in s.fields().items():
        need(t.fields()[key] == value, "O4", f"the replay differs on {key}: {t.fields()[key]} against {value}")
    need(lm.resume(t) == lm.resume(s), "TUT-I8(f)", "the resume context is not a function of the log")


# --- random sessions ----------------------------------------------------------------------------------------------------------------


def answer_words(rng, s, kind):
    """The words of an answer to the open question: nothing of it, part of its rubric, all of it, a known error, or all and an error."""
    neutral = s.plan["neutral"]
    claim = s.plan["claims"].get(s.q["claim"]) if s.q is not None else None
    words = set()
    if claim is not None and kind in ("all", "both", "some"):
        rubric = claim["rubric"]
        chosen = rubric if kind != "some" or len(rubric) < 2 else rng.sample(rubric, rng.randint(1, len(rubric) - 1))
        words |= {rng.choice(sorted(accepts)) for _, accepts in chosen if accepts}
    if claim is not None and kind in ("error", "both") and claim["misc"]:
        words.add(rng.choice(claim["misc"])[1])
    return frozenset(words | set(rng.sample(neutral, rng.randint(1, 2))))


# a session's temperament: the weights of the commands, of the labels `RecordResponse` carries and of the kinds of answer
MOODS = {
    "steady": {"cmd": [55, 36, 1, 2, 0.1, 0.05], "label": [30, 6, 8, 6, 0.3, 4, 0.2, 8], "answer": [2, 3, 3, 2, 1]},
    "stuck": {"cmd": [55, 38, 0.5, 1, 0.05, 0.05], "label": [34, 3, 3, 3, 0.2, 2, 0.1, 3], "answer": [5, 0.3, 2, 3, 0.3]},
    "bright": {"cmd": [55, 36, 1, 2, 0.1, 0.05], "label": [40, 3, 8, 1, 0.2, 1, 0.1, 2], "answer": [0.5, 6, 1, 0.5, 0.5]},
    "stormy": {"cmd": [48, 34, 6, 10, 0.4, 0.1], "label": [20, 8, 8, 8, 3, 10, 1.5, 10], "answer": [2, 3, 3, 2, 1]},
    "silent": {"cmd": [55, 36, 2, 4, 0.1, 0.05], "label": [10, 3, 3, 25, 0.3, 3, 0.1, 30], "answer": [3, 2, 2, 2, 1]},
}
ANSWER_KINDS = ["vague", "all", "some", "error", "both"]


def random_cmd(s, rng, n, accepted, mood):
    if accepted and rng.random() < 0.04:  # a redelivery of an earlier command with its own id
        return copy.deepcopy(rng.choice(accepted))
    kind = rng.choices(["Move", "Record", "Pause", "Resume", "End", "Start"], mood["cmd"])[0]
    epoch = s.epoch + (1 if kind == "Resume" else 0)
    r = rng.random()
    epoch = epoch - 1 if r < 0.03 else epoch + 1 if r < 0.05 else epoch
    now = s.lastNow + rng.choice([0, 1, 2, 3, 5, 10, 30]) if rng.random() > 0.02 else s.lastNow - 1
    cmd = {"id": f"c{n}", "t": kind, "epoch": epoch, "now": now}
    p = s.plan
    if kind == "Move":
        moves = sorted(lm.allowed(s))
        r = rng.random()
        if moves and r < 0.65:
            mv = lm.policy(s)[0]
        elif moves and r < 0.93:
            mv = rng.choice(moves)
        else:
            mv = rng.choice(lm.MOVES)
        cmd["mv"] = mv
        cmd["text"] = move_text(rng, s, mv)
        cmd["verdict"] = "ok" if rng.random() < 0.97 else rng.choice(lm.VERDICTS[1:])
    elif kind == "Record":
        label = rng.choices(lm.LABELS, mood["label"])[0]
        cmd["pid"] = s.lastPrompt["pid"] if s.lastPrompt and rng.random() < 0.92 else f"c{rng.randint(0, n)}"
        cmd["label"], cmd["band"] = label, "High" if rng.random() < 0.72 else "Low"
        if label in ("Claim", "Uncertain"):
            cmd["text"] = answer_words(rng, s, rng.choices(ANSWER_KINDS, mood["answer"])[0])
        else:
            cmd["text"] = frozenset(rng.sample(p["neutral"], 2))
        if label == "Silence":
            cmd["text"] = None
        if rng.random() < 0.015:  # malformed: words with a silence, no words without
            cmd["text"] = frozenset({p["neutral"][0]}) if label == "Silence" else None
    elif kind == "Pause":
        cmd["reason"] = rng.choice(lm.PAUSE_REASONS)
    elif kind == "Resume":
        cmd["gap"] = rng.choice([0, 5, 20, 29, 30, 31, 100, 90000])
    elif kind == "End":
        cmd["reason"] = rng.choice([*lm.END_REASONS, "LearnerStopped", "Safety"])
    return cmd


def move_text(rng, s, mv):
    """The words of a tutor text: mostly neutral, sometimes a concealed or a held-out word, the claim's own terms for the resolving move."""
    p = s.plan
    words = set(rng.sample(p["neutral"], rng.randint(1, 3)))
    hidden = sorted(set().union(set(p["heldOut"]), *(c["terms"] for c in p["claims"].values())))
    if hidden and rng.random() < 0.18:
        words.add(rng.choice(hidden))
    if mv in ("Acknowledge", "Explain") and s.q is not None and rng.random() < 0.6:
        words.add(rng.choice(sorted(p["claims"][s.q["claim"]]["terms"])))
    if mv == "Ask" and s.cursor < s.m and p["steps"][s.cursor][1] in p["claims"] and rng.random() < 0.25:
        words.add(rng.choice(sorted(p["claims"][p["steps"][s.cursor][1]]["terms"])))
    return frozenset(words)


def tally(stats, before, cmd, ev, s):
    for e in ev:
        kind = e["e"]
        if kind == "MoveCommitted":
            stats[e["mv"]] = stats.get(e["mv"], 0) + 1
            stats["reason:" + e["reason"]] = stats.get("reason:" + e["reason"], 0) + 1
            if e["mv"] == "ReEngage":
                way = "nudge" if e["redirectsAfter"] is not None else "re-ask" if e.get("pid") else "welcome"
                stats["reengage:" + way] = stats.get("reengage:" + way, 0) + 1
        elif kind == "SessionClosed":
            key = f"close:{e['status']}:{e['reason']}"
            stats[key] = stats.get(key, 0) + 1
        elif kind == "QuestionResolved":
            key = f"resolved:{e['outcome']}:{e['evidence']}:{e['grade']}"
            stats[key] = stats.get(key, 0) + 1
        elif kind == "ResponseRecorded":
            stats[f"read:{e['reading']}"] = stats.get(f"read:{e['reading']}", 0) + 1
            stats[f"label:{e['label']}"] = stats.get(f"label:{e['label']}", 0) + 1
        elif kind == "SessionResumed":
            stats[f"discard:{e['discard']}"] = stats.get(f"discard:{e['discard']}", 0) + 1
    if cmd["t"] == "Move":
        rule = lm.envelope(before)[1]
        stats[f"rule:{rule}"] = stats.get(f"rule:{rule}", 0) + 1


def required_coverage():
    """What a long run must have reached: every move, every rule and reason of the policy, every outcome and evidence, every close."""
    need_keys = {f"rule:{r}" for r in ("1", "2", "3", "5", "6", "7", "8a", "8b", "8c", "8d")}
    need_keys |= set(lm.MOVES)
    need_keys |= {
        "reason:" + r
        for r in (
            "safety_hold",
            "stop_or_budget",
            "re_engage",
            "lesson_done",
            "next_step",
            "acknowledge",
            "articulated",
            "learner_asked",
            "frustrated",
            "redirect",
            "challenge",
            "probe",
            "next_scaffold",
            "ladder_spent",
            "override",
        )
    }
    need_keys |= {"reengage:nudge", "reengage:re-ask", "reengage:welcome", "discard:True", "discard:False"}
    need_keys |= {"read:Covers", "read:Partial", "read:Misses", "read:None"}
    need_keys |= {
        "resolved:Articulated:Independent:Confident",
        "resolved:Articulated:Unverified:Doubtful",
        "resolved:Articulated:Supported:Confident",
        "resolved:Articulated:Supported:Doubtful",
        "resolved:Explained:Explained:None",
        "resolved:Unfinished:None:None",
    }
    need_keys |= {
        "close:Completed:None",
        "close:Ended:LearnerStopped",
        "close:Ended:TimeBudget",
        "close:Ended:Safety",
        "close:Ended:GuardianStopped",
    }
    return need_keys


def main(sessions, steps, seed, coverage=False):
    rng = random.Random(seed)
    accepted = rejected = dup = ill_formed = 0
    stats = {}
    started = time.time()
    for k in range(sessions):
        plan = lm.make_plan(rng)
        verdict = lm.WF(plan)
        if verdict != (plan["defect"] is None):
            print(f"FAIL session {k}: WF says {verdict} of a plan with defect {plan['defect']}: {lm.problems(plan)}")
            return 1
        if not verdict:
            ill_formed += 1
            continue
        s = lm.started(plan, {"id": "start", "now": 0})
        h = History()
        mood = MOODS[rng.choice(sorted(MOODS))]
        done, past = [], 0
        for n in range(steps):
            if s.status in lm.TERMINAL:
                past += 1
                if past > 6:
                    break
            before = s.copy()
            redo = bool(done) and rng.random() < 0.05  # a re-executed node commits again
            cmd = dict(copy.deepcopy(done[-1]), now=s.lastNow) if redo else random_cmd(s, rng, n, done, mood)
            ev = lm.decide(s, cmd)
            if isinstance(ev, lm.Rejected):
                rejected += 1
                stats["rejected:" + ev.code] = stats.get("rejected:" + ev.code, 0) + 1
                continue
            if ev == []:
                dup += 1
                continue
            lm.apply(s, cmd, ev)
            accepted += 1
            done.append(cmd)
            tally(stats, before, cmd, ev, s)
            try:
                check(s, before, cmd, ev, h)
                if n % 7 == 0 or s.status in lm.TERMINAL:
                    replay_equal(s)
            except Fail as failure:
                print(
                    f"FAIL session {k} step {n}: {failure}\n  cmd={cmd}\n"
                    f"  before: status={before.status} phase={before.phase} q={before.q} cursor={before.cursor}\n"
                    f"  after:  status={s.status} phase={s.phase} q={s.q} cursor={s.cursor}"
                )
                return 1
    print(
        f"OK: {sessions} sessions ({ill_formed} ill-formed plans refused), {accepted} accepted commands "
        f"({rejected} rejected, {dup} duplicates no-op) in {time.time() - started:.0f}s"
    )
    print("coverage:", dict(sorted(stats.items())))
    if coverage:
        gaps = sorted(required_coverage() - set(stats))
        if gaps:
            print(f"FAIL coverage: this run never reached {gaps}")
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), coverage=int(sys.argv[1]) >= 1000))
