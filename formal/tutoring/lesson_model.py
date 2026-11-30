"""Executable transcription of specs/001-tutoring/data-model.md (§2-§8) for randomized checking of TUT-I1..I10 and
S-P3.1. Scratch only: not product code. Texts are sets of tokens; leaks(text, lexeme) = lexeme in text.
TUT-2026-11-27 c: a `Correct` response carries an evidence grade (Confident or Doubtful); only a confident,
unassisted recall in a `Check` is learned.
TUT-2026-11-29: `concealed(s)` also holds the word of the graded question the lesson is about to ask (S6.4, TUT-D23: the `Ask`
of a `Check` must not say the word it asks for); S9.4 (a recorded stop is never lost) is checked in check_lesson_model.py."""
import copy, random

TEACH = {"Narrate", "AskOpen", "Acknowledge", "Ask", "Hint", "Redirect", "Confirm", "Reveal", "Recap", "ReEngage"}
CLOSE = {"WrapUp", "SafeResponse"}
MOVES = sorted(TEACH | CLOSE)
CLASSES = ["Correct", "Partial", "Incorrect", "DontKnow", "Silence", "OffTopic", "Frustrated", "StopRequest", "Unsafe"]
W = {"Frustrated": 3, "DontKnow": 1, "Silence": 1}
PROMPTS = {"Ask", "Hint", "Redirect", "AskOpen", "Reveal"}
GRADES = ("Confident", "Doubtful")

def make_plan(rng):
    k, r = rng.randint(1, 3), rng.randint(0, 2)
    new = [f"w{i}" for i in range(k)]; rev = [f"r{i}" for i in range(r)]
    steps = []
    for o in new:
        if rng.random() < .8: steps.append(("Narrate", o, True))
        if rng.random() < .4: steps.append(("Narrate", None, False))  # consecutive narrations: re-executed duplicates become re-allowed
        if rng.random() < .3: steps.append(("AskOpen", None, False))
        steps.append(("Elicit", o, False))
        if rng.random() < .7: steps.append(("AskOpen", None, False))
    checks = [o for o in new if rng.random() < .9] + rev
    rng.shuffle(checks)
    for o in checks:
        if rng.random() < .3: steps.append(("Narrate", None, False))
        steps.append(("Check", o, False))
    if rng.random() < .8: steps.append(("Recap", None, False))
    item = {o: "L_" + o for o in new + rev}
    held = {"L_h0", "L_h1"} if rng.random() < .5 else set()
    p = dict(steps=steps, O=set(new), Rv=set(rev), item=item, heldOut=held,
             H=rng.randint(1, 3), R=rng.randint(0, 2), F=rng.randint(1, 3), B=rng.choice([rng.randint(30, 400), rng.randint(2000, 6000)]), Wr=rng.randint(0, 10), G=30)
    return p

def WF(p):
    st = p["steps"]
    if not st or p["H"] < 1 or p["R"] < 0 or p["F"] < 1 or not p["B"] > p["Wr"] >= 0: return False
    elicit = {}
    for j, (k, o, c) in enumerate(st):
        if k == "Elicit":
            if o in elicit: return False
            elicit[o] = j
    if set(elicit) != p["O"]: return False
    for j, (k, o, c) in enumerate(st):
        if k == "Check" and o in p["O"] and not elicit[o] < j: return False
        if k == "Narrate" and c and (o not in p["O"] or not j < elicit[o]): return False
    lex = [p["item"][o] for o in p["O"] | p["Rv"]]
    if len(set(lex)) != len(lex) or set(lex) & p["heldOut"]: return False
    return True

class Session:
    def __init__(s, plan, now):
        s.status = "Active"; s.reason = None; s.plan = plan; s.epoch = 1; s.applied = set(); s.seq = 0
        s.lastNow = now; s.active = 0; s.cursor = 0; s.phase = ("Ready",); s.q = None
        s.introduced = set(); s.learned = set(); s.lastPrompt = None; s.lastResponse = None
        s.stopRequested = s.safetyHold = s.reengage = False; s.log = []
    m = property(lambda s: len(s.plan["steps"]))

def allowed(s):
    p = s.plan
    if s.status != "Active": return set()
    if s.safetyHold: return {"SafeResponse"}
    if s.stopRequested or s.active >= p["B"] - p["Wr"]: return {"WrapUp"}
    if s.reengage: return {"ReEngage"}
    ph = s.phase[0]
    if ph in ("AwaitOpen", "AwaitGraded"): return set()
    if ph == "Ready":
        if s.cursor == s.m: return {"WrapUp"}
        k = p["steps"][s.cursor][0]
        return {"Narrate": {"Narrate"}, "Recap": {"Recap"}, "AskOpen": {"AskOpen"}}.get(k, {"Ask"})
    c = s.phase[1]
    if s.q is None: return {"Acknowledge"}
    q = s.q
    if c == "Correct": return {"Confirm"}
    if q["frus"] + W.get(c, 0) >= p["F"]: return {"Reveal"}
    if c in ("Silence", "OffTopic") and q["redirects"] < p["R"]:
        return {"Redirect"} | ({"Hint"} if q["hint"] < p["H"] else {"Reveal"})
    return {"Hint"} if q["hint"] < p["H"] else {"Reveal"}

def concealed(s):
    p = s.plan
    c = {p["item"][o] for o in p["O"] - s.introduced} | set(p["heldOut"])
    if s.q is not None: c.add(p["item"][s.q["o"]])
    elif s.phase == ("Ready",) and s.cursor < s.m and p["steps"][s.cursor][0] in ("Elicit", "Check"): c.add(p["item"][p["steps"][s.cursor][1]])
    return c

def forbidden(s, mv):
    c = concealed(s)
    if mv in ("Confirm", "Reveal") and s.q is not None: c = c - {s.plan["item"][s.q["o"]]}
    return c

def decide(s, cmd):
    """Returns list of events or None (rejected). Duplicate -> []."""
    t = cmd["t"]
    if cmd["id"] in s.applied: return []
    if s.status in ("Completed", "Ended"): return None
    if t == "Resume":
        if cmd["epoch"] != s.epoch + 1: return None
    elif cmd["epoch"] != s.epoch: return None
    if cmd["now"] < s.lastNow: return None
    p = s.plan; ev = []
    if t == "Record":
        if not (s.status == "Active" and s.phase[0] in ("AwaitOpen", "AwaitGraded") and s.lastPrompt
                and cmd["pid"] == s.lastPrompt["pid"] and not s.reengage): return None
        g = cmd.get("grade")
        if (cmd["c"] == "Correct") != (g in GRADES): return None   # a grade exactly for Correct (§4)
        ev.append(dict(e="ResponseRecorded", pid=cmd["pid"], qid=s.lastPrompt.get("qid"), c=cmd["c"], grade=g))
    elif t == "Move":
        mv, text = cmd["mv"], cmd["text"]
        if s.status != "Active" or mv not in allowed(s) or not cmd["verdict_ok"]: return None
        if any(l in text for l in forbidden(s, mv)): return None
        e = dict(e="MoveCommitted", mv=mv, text=frozenset(text), pid=cmd["id"])
        c = s.phase[1] if s.phase[0] == "Responded" else None
        if mv == "Hint": e.update(hintAfter=s.q["hint"] + 1, frusAfter=s.q["frus"] + W.get(c, 0))
        if mv == "Redirect": e.update(redirectsAfter=s.q["redirects"] + 1, frusAfter=s.q["frus"] + W.get(c, 0))
        ev.append(e)
        if mv == "Confirm": ev.append(dict(e="QuestionResolved", qid=s.q["qid"], o=s.q["o"], kind=s.q["kind"], step=s.q["step"], outcome=("Correct", s.q["hint"]), grade=s.lastResponse["grade"], hint=s.q["hint"], frus=s.q["frus"] + W.get(c, 0)))
        if mv == "Reveal": ev.append(dict(e="QuestionResolved", qid=s.q["qid"], o=s.q["o"], kind=s.q["kind"], step=s.q["step"], outcome=("Revealed",), hint=s.q["hint"], frus=s.q["frus"] + W.get(c, 0)))
        if mv in CLOSE:
            if s.q is not None: ev.append(dict(e="QuestionResolved", qid=s.q["qid"], o=s.q["o"], kind=s.q["kind"], step=s.q["step"], outcome=("Unfinished",), hint=s.q["hint"], frus=s.q["frus"]))
            if mv == "WrapUp":
                st = ("Completed", None) if s.cursor == s.m else ("Ended", "ChildStopped" if s.stopRequested else "TimeBudget")
            else: st = ("Ended", "Safety")
            ev.append(dict(e="SessionClosed", status=st[0], reason=st[1]))
    elif t == "Pause":
        if s.status != "Active": return None
        ev.append(dict(e="SessionPaused"))
    elif t == "Resume":
        if s.status not in ("Active", "Paused"): return None
        discard = s.phase[0] == "Responded" and s.phase[1] not in ("Unsafe", "StopRequest") and cmd["gap"] > p["G"]
        ev.append(dict(e="SessionResumed", epoch=s.epoch + 1, discard=discard, gap=cmd["gap"]))
    elif t == "End":
        if s.status not in ("Active", "Paused"): return None
        ev.append(dict(e="SessionClosed", status="Ended", reason=cmd["reason"]))
    for e in ev: e["cmd"] = cmd["id"]
    return ev

def apply(s, cmd, ev):
    """§5 rule 5 bookkeeping + evolve (§7)."""
    if cmd["t"] != "Resume" and s.status != "Paused": s.active += cmd["now"] - s.lastNow
    s.lastNow = cmd["now"]; s.applied.add(cmd["id"]); s.seq += 1
    evolve(s, ev)

def evolve(s, ev):
    p = s.plan
    for e in ev:
        s.log.append(e); k = e["e"]
        if k == "ResponseRecorded":
            s.phase = ("Responded", e["c"]); s.lastResponse = dict(pid=e["pid"], qid=e["qid"], c=e["c"], grade=e.get("grade"), stale=False)
            if e["c"] == "Unsafe": s.safetyHold = True
            if e["c"] == "StopRequest": s.stopRequested = True
        elif k == "MoveCommitted":
            mv = e["mv"]
            if mv in ("Narrate", "Recap"): s.cursor += 1
            elif mv == "AskOpen": s.phase = ("AwaitOpen",); s.lastPrompt = dict(pid=e["pid"], move=mv, qid=None)
            elif mv == "Acknowledge": s.phase = ("Ready",); s.cursor += 1
            elif mv == "Ask":
                kind, o, _ = p["steps"][s.cursor]
                s.q = dict(qid=e["pid"], step=s.cursor, o=o, kind=kind, hint=0, redirects=0, frus=0)
                s.phase = ("AwaitGraded",); s.lastPrompt = dict(pid=e["pid"], move=mv, qid=e["pid"])
            elif mv == "Hint":
                s.q["hint"] = e["hintAfter"]; s.q["frus"] = e["frusAfter"]; s.phase = ("AwaitGraded",)
                s.lastPrompt = dict(pid=e["pid"], move=mv, qid=s.q["qid"])
            elif mv == "Redirect":
                s.q["redirects"] = e["redirectsAfter"]; s.q["frus"] = e["frusAfter"]; s.phase = ("AwaitGraded",)
                s.lastPrompt = dict(pid=e["pid"], move=mv, qid=s.q["qid"])
            elif mv == "ReEngage":
                s.reengage = False
                if s.phase[0] in ("AwaitOpen", "AwaitGraded"): s.lastPrompt = dict(pid=e["pid"], move=mv, qid=s.lastPrompt["qid"])
            elif mv == "Confirm": pass  # handled by QuestionResolved
            elif mv == "Reveal": pass
        elif k == "QuestionResolved":
            out = e["outcome"][0]
            if out == "Correct":
                if e["kind"] == "Elicit": s.introduced.add(e["o"])
                if e["kind"] == "Check" and e["hint"] == 0 and e.get("grade") == "Confident": s.learned.add(e["o"])
                s.q = None; s.cursor += 1; s.phase = ("Ready",)
            elif out == "Revealed":
                if e["kind"] == "Elicit": s.introduced.add(e["o"])
                rev = [x for x in s.log if x["e"] == "MoveCommitted"][-1]
                s.q = None; s.phase = ("AwaitOpen",); s.lastPrompt = dict(pid=rev["pid"], move="Reveal", qid=None)
            else: s.q = None
        elif k == "SessionClosed": s.status = e["status"]; s.reason = e["reason"]  # data-model §7: EndSession changes only the status
        elif k == "SessionPaused": s.status = "Paused"
        elif k == "SessionResumed":
            s.status = "Active"; s.epoch = e["epoch"]; s.reengage = True
            if e["discard"]:
                s.phase = ("AwaitGraded",) if s.q is not None else ("AwaitOpen",); s.lastResponse["stale"] = True
