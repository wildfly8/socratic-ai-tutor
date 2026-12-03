"""Curated mutants of specs/001-tutoring/invariants.md applied to the executable model: each must be killed.
TUT-2026-11-29: `TUT-I6/mu-6` (the amendment S6.4 removed again) and `TUT-I9/S9.4` (a mutant of the model's own: the response that
records a request to stop forgets to raise the flag, the counterexample of the second amendment; invariants.md lists no patch for it)."""
import contextlib
import importlib
import io
import sys
import types

import lesson_model as base

MUTANTS = [
  ("TUT-I1/mu-1", 'st = ("Completed", None) if s.cursor == s.m else', 'st = ("Completed", None) if not s.stopRequested else'),
  ("TUT-I1/mu-2", [('if s.status in ("Completed", "Ended"): return None', 'if s.status == "Ended": return None'),
                   ('if s.status not in ("Active", "Paused"): return None\n        discard', 'if s.status == "Ended": return None\n        discard')]),
  ("TUT-I1/mu-3", '    if s.q is None: return {"Acknowledge"}\n', '    return {"Acknowledge"}\n'),
  ("TUT-I2/mu-1", 'if cmd["id"] in s.applied: return []', 'pass'),
  ("TUT-I2/mu-2", 'elif cmd["epoch"] != s.epoch: return None', 'elif cmd["epoch"] < s.epoch: return None'),
  ("TUT-I2/mu-3", 'ev.append(dict(e="SessionResumed", epoch=s.epoch + 1,', 'ev.append(dict(e="SessionResumed", epoch=s.epoch,'),
  ("TUT-I2/mu-4", 'if cmd["now"] < s.lastNow: return None', 'pass'),
  ("TUT-I3/mu-1", 'and cmd["pid"] == s.lastPrompt["pid"] and not s.reengage', 'and not s.reengage'),
  ("TUT-I3/mu-3", 's.q = None; s.phase = ("AwaitOpen",)', 's.phase = ("AwaitOpen",)'),
  ("TUT-I3/mu-4", 's.phase = ("AwaitGraded",) if s.q is not None else ("AwaitOpen",); s.lastResponse["stale"] = True', 's.phase = ("AwaitOpen",); s.lastResponse["stale"] = True'),
  ("TUT-I4/mu-1", 'return {"Hint"} if q["hint"] < p["H"] else {"Reveal"}\n', 'return {"Hint"} if q["hint"] <= p["H"] else {"Reveal"}\n'),
  ("TUT-I4/mu-2", 'e.update(hintAfter=s.q["hint"] + 1,', 'e.update(hintAfter=s.q["hint"] + (2 if W.get(c, 0) else 1),'),
  ("TUT-I4/mu-4", 'q["redirects"] < p["R"]', 'q["redirects"] <= p["R"]'),
  ("TUT-I5/mu-1", 'if q["frus"] + W.get(c, 0) >= p["F"]: return {"Reveal"}', 'if q["frus"] >= p["F"]: return {"Reveal"}'),
  ("TUT-I5/mu-2", '    if q["frus"] + W.get(c, 0) >= p["F"]: return {"Reveal"}\n', ''),
  ("TUT-I5/mu-3", 'return {"Hint"} if q["hint"] < p["H"] else {"Reveal"}\n', 'return {"Hint", "Reveal"} if q["hint"] < p["H"] else {"Reveal"}\n'),
  ("TUT-I5/mu-4", 'if c == "Correct": return {"Confirm"}', 'if c in ("Correct", "Partial"): return {"Confirm"}'),
  ("TUT-I6/mu-1", 'for o in p["O"] - s.introduced} | set(p["heldOut"])', 'for o in p["O"] - s.introduced}'),
  ("TUT-I6/mu-2", 'if mv in ("Confirm", "Reveal") and s.q is not None: c = c - ', 'if s.q is not None: c = c - '),
  ("TUT-I6/mu-3", 's.q = dict(qid=e["pid"], step=s.cursor, o=o, kind=kind, hint=0, redirects=0, frus=0)',
                  's.q = dict(qid=e["pid"], step=s.cursor, o=o, kind=kind, hint=0, redirects=0, frus=0); s.introduced.add(o) if kind == "Elicit" else None'),
  ("TUT-I6/mu-6", '    elif s.phase == ("Ready",) and s.cursor < s.m and p["steps"][s.cursor][0] in ("Elicit", "Check"): c.add(p["item"][p["steps"][s.cursor][1]])\n', ''),
  ("TUT-I7/mu-1", 'if e["kind"] == "Check" and e["hint"] == 0 and e.get("grade") == "Confident": s.learned.add(e["o"])', 'if e["kind"] == "Check" and e.get("grade") == "Confident": s.learned.add(e["o"])'),
  ("TUT-I7/mu-2", 'if e["kind"] == "Elicit": s.introduced.add(e["o"])\n                rev =', 'if e["kind"] == "Elicit": s.introduced.add(e["o"])\n                if e["kind"] == "Check": s.learned.add(e["o"])\n                rev ='),
  ("TUT-I7/mu-3", 'if e["kind"] == "Check" and e["hint"] == 0 and e.get("grade") == "Confident": s.learned.add(e["o"])', 'if e["hint"] == 0 and e.get("grade") == "Confident": s.learned.add(e["o"])'),
  ("TUT-I7/mu-5", 'if e["kind"] == "Check" and e["hint"] == 0 and e.get("grade") == "Confident": s.learned.add(e["o"])', 'if e["kind"] == "Check" and e["hint"] == 0: s.learned.add(e["o"])'),
  ("TUT-I7/mu-6", 'grade=s.lastResponse["grade"], hint=s.q["hint"]', 'grade="Confident", hint=s.q["hint"]'),
  ("TUT-I8/mu-1", 's.lastResponse = dict(pid=e["pid"], qid=e["qid"]', 's.lastResponse = dict(pid=e["qid"], qid=e["qid"]'),
  ("TUT-I8/mu-2", 'rev = [x for x in s.log if x["e"] == "MoveCommitted"][-1]\n                s.q = None; s.phase = ("AwaitOpen",); s.lastPrompt = dict(pid=rev["pid"], move="Reveal", qid=None)',
                  's.q = None; s.phase = ("AwaitOpen",)'),
  ("TUT-I8/mu-4", 's.phase = ("AwaitGraded",) if s.q is not None else ("AwaitOpen",); s.lastResponse["stale"] = True', 's.phase = ("Ready",); s.lastResponse["stale"] = True'),
  ("TUT-I9/mu-1", '    if s.stopRequested or s.active >= p["B"] - p["Wr"]: return {"WrapUp"}\n    if s.reengage: return {"ReEngage"}\n',
                  '    if s.reengage: return {"ReEngage"}\n    if s.stopRequested or s.active >= p["B"] - p["Wr"]: return {"WrapUp"}\n'),
  ("TUT-I9/mu-2", 's.status = "Active"; s.epoch = e["epoch"]; s.reengage = True', 's.status = "Active"; s.epoch = e["epoch"]; s.reengage = True; s.stopRequested = False'),
  ("TUT-I9/mu-3", 'if s.stopRequested or s.active >= p["B"] - p["Wr"]: return {"WrapUp"}', 'if s.stopRequested or s.active >= p["B"]: return {"WrapUp"}'),
  ("TUT-I9/mu-4", 'if cmd["t"] != "Resume" and s.status != "Paused": s.active +=', 'if cmd["t"] not in ("Resume", "Move") and s.status != "Paused": s.active +='),
  ("TUT-I9/S9.4", 'if e["c"] == "StopRequest": s.stopRequested = True', 'if e["c"] == "StopRequest": pass'),
  ("TUT-I10/mu-1", '    if s.safetyHold: return {"SafeResponse"}\n    if s.stopRequested or s.active >= p["B"] - p["Wr"]: return {"WrapUp"}\n    if s.reengage: return {"ReEngage"}\n',
                   '    if s.stopRequested or s.active >= p["B"] - p["Wr"]: return {"WrapUp"}\n    if s.reengage: return {"ReEngage"}\n    if s.safetyHold: return {"SafeResponse"}\n'),
  ("TUT-I10/mu-2", 's.phase[1] not in ("Unsafe", "StopRequest")', 's.phase[1] not in ("StopRequest",)'),
  ("TUT-I10/mu-3", 'else: st = ("Ended", "Safety")', 'else: st = ("Paused", "Safety")'),
  ("TUT-P3/mu-3", '    if s.q is None: return {"Acknowledge"}\n', '    if s.q is None: return set()\n'),
]

def run_one(name, edits, sessions, steps):
    src = open(base.__file__).read()
    mutated = src
    for old, new in edits:
        if mutated.count(old) < 1: return name, "NOT APPLIED (pattern missing)"
        mutated = mutated.replace(old, new, 1)
    mod = types.ModuleType("lesson_model"); exec(compile(mutated, "lesson_model_mutant", "exec"), mod.__dict__)
    sys.modules["lesson_model"] = mod
    import check_lesson_model as check_model; importlib.reload(check_model)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = check_model.main(sessions, steps, 5)
    sys.modules["lesson_model"] = base
    first = out.getvalue().splitlines()[0] if out.getvalue() else ""
    return name, ("killed: " + first.split(": ", 1)[1].split("\n")[0][:90]) if rc else "SURVIVED"

if __name__ == "__main__":
    sessions, steps = int(sys.argv[1]), int(sys.argv[2])
    survived = 0
    for entry in MUTANTS:
        name, edits = entry[0], (entry[1] if isinstance(entry[1], list) else [(entry[1], entry[2])])
        n, verdict = run_one(name, edits, sessions, steps)
        if not verdict.startswith("killed"): survived += 1
        print(f"{n:14} {verdict}")
    print(f"{len(MUTANTS)} mutants, {len(MUTANTS) - survived} killed, {survived} not killed")
    sys.exit(1 if survived else 0)
