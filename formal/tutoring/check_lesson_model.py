"""Randomized check of TUT-I1..I10 (with their strengthenings), S-P3.1 and O4 on the executable model.

Usage: python3 formal/tutoring/check_lesson_model.py SESSIONS STEPS SEED   (STRICT_TERMINAL=1 also demands the
coherence conjuncts in terminal states not reached by a closing move; see specs/001-tutoring/invariants.md).
TUT-2026-11-29: the strengthenings found by building the domain are checked too: S6.4 (the word of the question that is open or
about to be asked is concealed, and the `Ask` of a `Check` does not say it) and S9.4 (a recorded request to stop is never lost,
and from the log alone no teaching move follows it)."""
import copy
import random
import sys
import time

from lesson_model import *

W_SPEC = {"Frustrated": 3, "DontKnow": 1, "Silence": 1}

GRADED = ("Elicit", "Check")

def objective(s):
    if s.q is not None: return s.q["o"]
    for j in range(s.cursor, s.m):
        if s.plan["steps"][j][1] is not None: return s.plan["steps"][j][1]
    return None

def next_step(s):
    if s.status not in ("Active", "Paused"): return None
    p = s.plan
    if s.safetyHold: return ("move", "SafeResponse")
    if s.stopRequested or s.active >= p["B"] - p["Wr"]: return ("move", "WrapUp")
    if s.phase[0] in ("AwaitOpen", "AwaitGraded"): return ("reask", s.lastPrompt)
    t = copy.copy(s); t.reengage = False; t.status = "Active"
    a = allowed(t)
    if s.phase[0] == "Responded": return ("move", sorted(a)[0]) if a else None
    if s.cursor == s.m: return ("move", "WrapUp")
    return ("present", s.cursor)

class Fail(Exception): pass

def check(s, before, cmd, ev, hist):
    p = s.plan; m = s.m; log = s.log
    import os
    nonterm = s.status in ("Active", "Paused")
    closed_by_move = any(e["e"] == "MoveCommitted" and e["mv"] in CLOSE for e in log)
    strict = nonterm or (os.environ.get("STRICT_TERMINAL") == "1" and not closed_by_move)
    def need(cond, inv, msg):
        if not cond: raise Fail(f"{inv}: {msg}")
    # ---------- TUT-I1
    legal = {("Active", "Paused"), ("Paused", "Active"), ("Active", "Active"), ("Active", "Completed"), ("Active", "Ended"),
             ("Paused", "Ended"), ("Paused", "Paused"), ("Completed", "Completed"), ("Ended", "Ended")}
    need((before.status, s.status) in legal, "TUT-I1(a)", f"{before.status}->{s.status}")
    closes = [i for i, e in enumerate(log) if e["e"] == "SessionClosed"]
    need(len(closes) <= 1 and (not closes or closes[0] == len(log) - 1), "TUT-I1(b)", "event after SessionClosed")
    resolved_steps = {e["step"] for e in log if e["e"] == "QuestionResolved" and e["outcome"][0] in ("Correct", "Revealed")}
    if s.status == "Completed":
        need(s.cursor == m and s.q is None, "TUT-I1(c)", "completed but cursor/q")
        for j, st in enumerate(p["steps"]):
            if st[0] in GRADED: need(j in resolved_steps, "TUT-I1(c)", f"graded step {j} unresolved at completion")
    need(s.cursor <= m, "S1.1", "cursor > m")
    if strict:
        ph = s.phase[0]
        if ph == "AwaitGraded": need(s.q is not None, "S1.2", "AwaitGraded without q")
        if ph in ("Ready", "AwaitOpen"): need(s.q is None, "S1.2", f"{ph} with q")
        if s.q is not None:
            need(s.q["step"] == s.cursor and p["steps"][s.cursor][0] in GRADED and s.q["o"] == p["steps"][s.cursor][1], "S1.2", "q not at cursor")
        for j in range(s.cursor):
            if p["steps"][j][0] in GRADED: need(j in resolved_steps, "S1.3", f"graded step {j} < cursor unresolved")
        if s.cursor < m and p["steps"][s.cursor][0] in GRADED and s.q is None and ph != "Ready":
            need(s.cursor in resolved_steps, "S1.3", "post-reveal phase without resolution")
        if ph != "Ready": need(s.cursor < m, "S1.4", "non-Ready at cursor m")
    # ---------- TUT-I2
    need(s.applied == {e["cmd"] for e in log}, "S2.1", "applied != ids in log")
    need(s.seq == len(s.applied), "S2.2", "seq != |applied|")
    need(s.epoch >= before.epoch and s.lastNow >= before.lastNow and s.active >= before.active, "TUT-I2(c,d)", "regression")
    if ev and cmd["t"] == "Resume": need(s.epoch == before.epoch + 1, "TUT-I2(c)", "resume epoch")
    if ev and cmd["t"] != "Resume": need(cmd["epoch"] == before.epoch, "TUT-I2(c)", "accepted stale epoch")
    # ---------- TUT-I3
    if strict:
        if s.phase[0] == "AwaitGraded": need(s.lastPrompt["qid"] == s.q["qid"], "S3.1", "AwaitGraded prompt qid")
        if s.phase[0] == "AwaitOpen": need(s.lastPrompt["qid"] is None, "S3.1", "AwaitOpen prompt has qid")
        if s.phase[0] == "Responded":
            need(s.lastResponse is not None and s.lastPrompt is not None and s.lastResponse["pid"] == s.lastPrompt["pid"], "S3.3", "response pid")
            if s.q is not None: need(s.lastResponse["qid"] == s.q["qid"], "S3.2", "response qid")
    for e in ev:
        if e["e"] == "QuestionResolved" and e["outcome"][0] in ("Correct", "Revealed"):
            rr = [x for x in log[:log.index(e)] if x["e"] == "ResponseRecorded"]
            need(rr and rr[-1]["qid"] == e["qid"], "TUT-I3(c)", "resolution not caused by a response to its own prompt")
    # ---------- TUT-I4
    if s.q is not None:
        need(0 <= s.q["hint"] <= p["H"] and 0 <= s.q["redirects"] <= p["R"], "TUT-I4(a)", "counter out of range")
        ask = max(i for i, e in enumerate(log) if e["e"] == "MoveCommitted" and e["mv"] == "Ask" and e["pid"] == s.q["qid"])
        hints = [e for e in log[ask:] if e["e"] == "MoveCommitted" and e["mv"] == "Hint"]
        reds = [e for e in log[ask:] if e["e"] == "MoveCommitted" and e["mv"] == "Redirect"]
        need(s.q["hint"] == len(hints) and s.q["redirects"] == len(reds), "S4.1", "counters != history")
        need([h["hintAfter"] for h in hints] == list(range(1, len(hints) + 1)), "TUT-I4(b)", "hint levels not 1..k")
    # ---------- TUT-I5 (moves judged on the state before)
    for e in ev:
        if e["e"] == "QuestionResolved" and e["outcome"][0] == "Revealed":
            need(e["hint"] == p["H"] or e["frus"] >= p["F"], "TUT-I5(a)", f"premature reveal hint={e['hint']} frus={e['frus']}")
    mvs = [e for e in ev if e["e"] == "MoveCommitted"]
    if mvs and before.phase[0] == "Responded" and before.q is not None:
        c = before.phase[1]; q = before.q; f = q["frus"] + W.get(c, 0); mv = mvs[0]["mv"]
        if mv in ("Hint", "Redirect"):
            need(f < p["F"], "TUT-I5(b)", "hint/redirect when frustrated")
            need(not (q["hint"] == p["H"] and (q["redirects"] == p["R"] or c not in ("Silence", "OffTopic"))), "TUT-I5(b)", "withheld after ladder")
            need(c != "Correct", "TUT-I5(c)", "hint/redirect after correct")
        if mv == "Confirm": need(c == "Correct", "TUT-I5(c)", "confirm of non-correct")
        if mv == "Reveal": need(c != "Correct", "TUT-I5(c)", "reveal after correct")
    # ---------- TUT-I6 (history-based concealment, independent of `introduced`)
    for e in mvs:
        T = e["text"]
        need(not (T & p["heldOut"]), "TUT-I6(c)", "held-out word said")
        resolved_elicit = hist["resolved_elicit"]
        openq = hist["open_q"]
        for o in p["O"]:
            if o not in resolved_elicit and p["item"][o] in T:
                need(e["mv"] in ("Confirm", "Reveal") and openq is not None and openq["o"] == o, "TUT-I6(a)", f"{o} said before resolution by {e['mv']}")
        if openq is not None and openq["kind"] == "Check" and p["item"][openq["o"]] in T:
            need(e["mv"] in ("Confirm", "Reveal"), "TUT-I6(b)", "check target said while open")
        if e["mv"] == "Ask":   # (b) as amended: the Ask that opens a Check question is judged against its word too
            k, o, _ = p["steps"][before.cursor]
            need(not (k == "Check" and p["item"][o] in T), "TUT-I6(b)", "the Ask of a Check says the word it asks for")
    # update independent history trackers
    for e in ev:
        if e["e"] == "MoveCommitted" and e["mv"] == "Ask":
            k, o, _ = p["steps"][before.cursor]
            hist["open_q"] = dict(qid=e["pid"], o=o, kind=k)
        if e["e"] == "QuestionResolved":
            if e["kind"] == "Elicit" and e["outcome"][0] in ("Correct", "Revealed"): hist["resolved_elicit"].add(e["o"])
            hist["open_q"] = None
    need(s.introduced == hist["resolved_elicit"], "S6.1", "introduced != resolved elicits")
    if s.q is not None and s.q["kind"] == "Elicit": need(s.q["o"] not in s.introduced, "S6.2", "elicit q on introduced word")
    # S6.4: the word of the question that is open, or that the lesson is about to ask, is concealed (for an Elicit it always was)
    if s.q is not None: need(p["item"][s.q["o"]] in concealed(s), "S6.4", "the open question's word is not concealed")
    if s.phase == ("Ready",) and s.cursor < m and p["steps"][s.cursor][0] in GRADED:
        need(p["item"][p["steps"][s.cursor][1]] in concealed(s), "S6.4", "the word of the question about to be asked is not concealed")
    # ---------- TUT-I7
    indep = {e["o"] for e in log if e["e"] == "QuestionResolved" and e["kind"] == "Check" and e["outcome"] == ("Correct", 0)
             and e.get("grade") == "Confident"}
    need(s.learned <= indep, "TUT-I7(a)", "learned without a confident independent recall")
    for e in ev:   # TUT-I7 (d): the evidence grade is the grade of the response the confirmation reacted to
        if e["e"] == "QuestionResolved" and e["outcome"][0] == "Correct":
            rr = [x for x in log[:log.index(e)] if x["e"] == "ResponseRecorded"]
            need(rr and rr[-1]["c"] == "Correct" and rr[-1]["grade"] == e.get("grade"), "TUT-I7(d)", "evidence grade differs from the response's")
    if s.lastResponse is not None:   # S7.2: a grade exactly on a Correct response
        need((s.lastResponse["c"] == "Correct") == (s.lastResponse.get("grade") in GRADES), "S7.2", "grade on a non-Correct response or missing")
    need(s.learned <= s.introduced | p["Rv"], "TUT-I7(b)", "learned not introduced")
    for o in p["O"]:
        ei = next(j for j, st in enumerate(p["steps"]) if st[0] == "Elicit" and st[1] == o)
        if s.cursor > ei: need(o in s.introduced, "S7.1", f"passed elicit of {o} without introducing")
    # ---------- TUT-I8
    if nonterm:
        if s.phase[0] in ("AwaitOpen", "AwaitGraded"): need(s.lastPrompt is not None, "TUT-I8(a)", "await without prompt")
        if s.phase[0] == "Responded":
            need(s.lastResponse is not None and s.lastResponse["c"] == s.phase[1] and s.lastResponse["pid"] == s.lastPrompt["pid"], "TUT-I8(b)", "response item")
        if s.q is not None: need(s.lastPrompt["qid"] == s.q["qid"] and objective(s) == s.q["o"], "TUT-I8(c)", "objective/prompt vs q")
        if objective(s) is None:
            need(all(p["steps"][j][1] is None for j in range(s.cursor, m)), "TUT-I8(d)", "objective lost")
        nx = next_step(s)
        need(nx is not None, "TUT-I8(e)", "next step undefined")
        if nx[0] == "move" and s.phase[0] == "Responded":
            t = copy.copy(s); t.reengage = False; t.status = "Active"
            need(nx[1] in allowed(t), "TUT-I8(e)", "next move not allowed")
    # ---------- TUT-I9
    ex_before = before.stopRequested or before.active >= p["B"] - p["Wr"]
    if hist["exhausted"]:
        for e in mvs: need(e["mv"] not in TEACH, "TUT-I9", f"teaching move {e['mv']} after stop/budget")
    if ex_before: hist["exhausted"] = True
    if s.stopRequested or s.active >= p["B"] - p["Wr"]: hist["exhausted"] = True
    if before.stopRequested or (before.status in ("Active", "Paused") and before.active >= p["B"] - p["Wr"]):
        for e in mvs: need(e["mv"] in CLOSE, "TUT-I9", "move after exhaustion not closing")
    # ---------- S9.4 a recorded request to stop is never lost; and from the log alone, no teaching move follows one
    if hist["stopped"]:
        for e in mvs: need(e["mv"] in CLOSE, "TUT-I9", f"{e['mv']} after a request to stop")
    for e in ev:
        if e["e"] == "ResponseRecorded" and e["c"] == "StopRequest": hist["stopped"] = True
    if hist["stopped"]: need(s.stopRequested, "S9.4", "a recorded request to stop is lost")
    # ---------- S9.3 active accounting (independent of the code's `active`)
    if ev and cmd["t"] != "Resume" and before.status != "Paused": hist["active"] += cmd["now"] - before.lastNow
    need(s.active == hist["active"], "S9.3", f"active {s.active} != accounted {hist['active']}")
    # ---------- S5.2 frustration accounting
    for e in ev:
        if e["e"] == "MoveCommitted" and e["mv"] in ("Hint", "Redirect"):
            hist["frus"] += W_SPEC.get(before.phase[1], 0)
        if e["e"] == "MoveCommitted" and e["mv"] == "Ask": hist["frus"] = 0
    if s.q is not None: need(s.q["frus"] == hist["frus"], "S5.2", f"frus {s.q['frus']} != accounted {hist['frus']}")
    # ---------- TUT-I10
    if hist["unsafe"]:
        for e in mvs: need(e["mv"] == "SafeResponse", "TUT-I10", f"{e['mv']} after unsafe input")
    for e in ev:
        if e["e"] == "ResponseRecorded" and e["c"] == "Unsafe": hist["unsafe"] = True
    if any(e["e"] == "MoveCommitted" and e["mv"] == "SafeResponse" for e in ev):
        need(s.status == "Ended" and s.reason == "Safety", "TUT-I10", "safe response did not end")
    if nonterm and not s.safetyHold: need(not hist["unsafe"], "S10.1", "hold cleared")
    if nonterm and s.safetyHold: need(s.phase == ("Responded", "Unsafe"), "S10.2", f"hold with phase {s.phase}")
    # ---------- S-P3.1 envelope non-emptiness
    if s.status == "Active" and s.phase[0] not in ("AwaitOpen", "AwaitGraded"):
        need(len(allowed(s)) > 0, "S-P3.1", f"empty envelope phase={s.phase} cursor={s.cursor}/{m}")

def replay_equal(s):
    t = Session(s.plan, 0); t.epoch = 1
    evolve(t, [dict(e, text=e.get("text")) for e in s.log])
    fields = ["status", "reason", "epoch", "cursor", "phase", "q", "introduced", "learned", "lastPrompt", "lastResponse",
              "stopRequested", "safetyHold", "reengage"]
    for f in fields:
        if getattr(t, f) != getattr(s, f): raise Fail(f"O4: replay differs on {f}: {getattr(t, f)} vs {getattr(s, f)}")

def random_cmd(s, rng, n, history_cmds):
    if history_cmds and rng.random() < .04: return copy.deepcopy(rng.choice(history_cmds)), True
    t = rng.choices(["Move", "Record", "Pause", "Resume", "End"], [55, 32, 3, 5, 0.25])[0]
    epoch = s.epoch + (1 if t == "Resume" else 0)
    r = rng.random()
    if r < .03: epoch -= 1
    elif r < .05: epoch += 1
    now = s.lastNow + rng.choice([0, 1, 2, 3, 5, 10, 30]) if rng.random() > .02 else s.lastNow - 1
    cmd = dict(id=f"c{n}", t=t, epoch=epoch, now=now)
    p = s.plan
    if t == "Move":
        a = sorted(allowed(s))
        cmd["mv"] = rng.choice(a) if a and rng.random() < .93 else rng.choice(MOVES)
        vocab = list(p["item"].values()) + sorted(p["heldOut"]) + ["n1", "n2", "n3", "n4", "n5", "n6"]
        k = rng.randint(1, 3)
        text = set(rng.sample(vocab, k))
        if rng.random() < .5: text = {x for x in text if x.startswith("n")} or {"n1"}
        if cmd["mv"] in ("Confirm", "Reveal") and s.q is not None and rng.random() < .7: text.add(p["item"][s.q["o"]])
        cmd["text"] = frozenset(text); cmd["verdict_ok"] = rng.random() < .97
    elif t == "Record":
        cmd["pid"] = s.lastPrompt["pid"] if s.lastPrompt and rng.random() < .92 else f"c{rng.randint(0, n)}"
        cmd["c"] = rng.choices(CLASSES, [18, 10, 18, 10, 10, 8, 5, 3, 1.5])[0]
        r2 = rng.random()   # grade: Confident or Doubtful for Correct; malformed commands now and then (must be rejected)
        if cmd["c"] == "Correct": cmd["grade"] = None if r2 < .02 else ("Doubtful" if r2 < .30 else "Confident")
        else: cmd["grade"] = rng.choice(GRADES) if r2 < .02 else None
    elif t == "Resume":
        cmd["gap"] = rng.choice([5, 20, 31, 100, 90000])
    elif t == "End":
        cmd["reason"] = rng.choice(["GuardianStopped", "ConsentRevoked", "Abandoned", "ProtocolWindow"])
    return cmd, False

def main(sessions, steps, seed):
    rng = random.Random(seed); accepted = rejected = dup = 0; stats = {}
    t0 = time.time()
    for k in range(sessions):
        plan = make_plan(rng)
        if not WF(plan): continue
        s = Session(plan, 0); s.applied.add("start"); s.seq = 1
        s.log.append(dict(e="SessionStarted", cmd="start"))
        hist = dict(resolved_elicit=set(), open_q=None, exhausted=False, unsafe=False, stopped=False, active=0, frus=0)
        cmds = []
        closed_steps = 0
        for n in range(steps):
            if s.status in ("Completed", "Ended"):
                closed_steps += 1
                if closed_steps > 6: break
            before = copy.deepcopy(s)
            if cmds and rng.random() < .05:
                cmd, is_dup = dict(copy.deepcopy(cmds[-1]), now=s.lastNow), True   # a re-executed node re-commits
            else:
                cmd, is_dup = random_cmd(s, rng, n, cmds)
            ev = decide(s, cmd)
            if ev is None: rejected += 1; continue
            if ev == []: dup += 1; continue
            apply(s, cmd, ev); accepted += 1; cmds.append(cmd)
            for e in ev:
                if e["e"] == "MoveCommitted": stats[e["mv"]] = stats.get(e["mv"], 0) + 1
                if e["e"] == "SessionClosed": stats["close:" + str(e["status"]) + ":" + str(e["reason"])] = stats.get("close:" + str(e["status"]) + ":" + str(e["reason"]), 0) + 1
            try:
                check(s, before, cmd, ev, hist)
                if n % 7 == 0 or s.status in ("Completed", "Ended"): replay_equal(s)
            except Fail as f:
                print(f"FAIL session {k} step {n}: {f}\n  cmd={cmd}\n  before: status={before.status} phase={before.phase} q={before.q} cursor={before.cursor}\n  after:  status={s.status} phase={s.phase} q={s.q} cursor={s.cursor}")
                return 1
    print(f"OK: {sessions} sessions, {accepted} accepted commands ({rejected} rejected, {dup} duplicates no-op) in {time.time()-t0:.0f}s")
    print("coverage:", dict(sorted(stats.items())))
    return 0

if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])))
