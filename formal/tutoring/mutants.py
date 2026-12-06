"""The curated mutants of specs/001-tutoring/invariants.md applied to the executable model: each must be killed by the checker.

Each entry is a name and the source edits (`old`, `new`) that make the mutant; `old` must occur in `lesson_model.py` exactly once, or the
mutant is reported as not applied (a model that changed under its mutants). The numbers are those of invariants.md: 40 of its 42 mutants of
TUT-I1 to TUT-I10 are here. `TUT-I6/mu-4` and `mu-5` are mutants of the term matcher, which is the shared kernel's (the model's texts are
sets of words and its matcher is `in`); the kernel's own property tests kill them. The entries marked `own` are the model's: the
counterexample that building the code found (S9.4), and the places of the model that no curated mutant reaches (the frustration accounting,
the attribution of a response, the cursor of a check-in's reply, the time of a resume, the bounds of the follow-ups).

Usage: python3 formal/tutoring/mutants.py SESSIONS STEPS      (for example 1200 400; every mutant is killed with these)
"""

import contextlib
import importlib
import io
import sys
import types

import lesson_model as base

ENVELOPE_1_2_3 = """    if s.safetyHold:
        return {"SafeResponse"}, "1"
    if s.stopRequested or budget_spent(s):
        return {"WrapUp"}, "2"
    if s.reengage:
        return {"ReEngage"}, "3"
"""
RULE_8B = """    if c == "Question" or q["frus"] + W.get(c, 0) >= p["F"]:
        return {"Explain"}, "8b"
"""
EXPLAIN_RESOLVED = """    if e["outcome"] == "Explained":
        s.q = None
        return
"""
GRADE_TEST = """    if ladder < S:
        return "Independent" if grade == "Confident" else "Unverified"
"""
DISCARD_PHASE = """s.phase = ("AwaitAnswer",) if s.q is not None else ("AwaitOpen",)"""
ASK_QUESTION = """claim=s.plan["steps"][s.cursor][1], ladder=0, redirects=0, follow=0, frus=0)"""
ACKNOWLEDGE_RESOLVES = """resolved(s, "Articulated", evidence_of(q["ladder"], r["grade"]), r["grade"], q["frus"])"""

MUTANTS = [
    # TUT-I1 lifecycle
    (
        "TUT-I1/mu-1",
        [
            (
                '    elif s.cursor == s.m:\n        status, reason = "Completed", None',
                '    elif not s.stopRequested:\n        status, reason = "Completed", None',
            )
        ],
    ),
    (
        "TUT-I1/mu-2",
        [
            ('TERMINAL = ("Completed", "Ended")', 'TERMINAL = ("Ended",)'),
            ('OPEN = ("Active", "Paused")', 'OPEN = ("Active", "Paused", "Completed")'),
        ],
    ),
    (
        "TUT-I1/mu-3",
        [
            (
                'return [made(pid=pid, qid=q["qid"]), resolved(s, "Explained", "Explained", None, frus)]',
                'return [made(pid=pid, qid=q["qid"])]',
            ),
            (
                '        s.phase = ("AwaitOpen",)\n        s.lastPrompt = dict(pid=e["pid"], move=mv',
                '        s.q = None\n        s.phase = ("AwaitOpen",)\n        s.lastPrompt = dict(pid=e["pid"], move=mv',
            ),
        ],
    ),
    # TUT-I2 command identity, fencing and time
    ("TUT-I2/mu-1", [('    if cmd["id"] in s.applied:\n        return []\n', "")]),
    (
        "TUT-I2/mu-2",
        [
            (
                'if cmd["epoch"] != s.epoch + (1 if cmd["t"] == "Resume" else 0):',
                'if cmd["epoch"] < s.epoch + (1 if cmd["t"] == "Resume" else 0):',
            )
        ],
    ),
    ("TUT-I2/mu-3", [('SessionResumed", epoch=s.epoch + 1, gap=', 'SessionResumed", epoch=s.epoch, gap=')]),
    ("TUT-I2/mu-4", [('    if cmd["now"] < s.lastNow:\n        return Rejected("ClockRegression")\n', "")]),
    # TUT-I3 one open question and response attribution
    ("TUT-I3/mu-1", [('    if s.lastPrompt is None or cmd["pid"] != s.lastPrompt["pid"]:', "    if s.lastPrompt is None:")]),
    (
        "TUT-I3/mu-2",
        [
            (
                's.q["follow"], s.q["frus"] = e["followAfter"], e["frusAfter"]\n        prompt(s, e, s.q["qid"])',
                's.q["follow"], s.q["frus"] = e["followAfter"], e["frusAfter"]\n        prompt(s, e, None)',
            )
        ],
    ),
    ("TUT-I3/mu-3", [(EXPLAIN_RESOLVED, '    if e["outcome"] == "Explained":\n        return\n')]),
    ("TUT-I3/mu-4", [(DISCARD_PHASE, 's.phase = ("AwaitOpen",)')]),
    # TUT-I4 scaffold ladder
    (
        "TUT-I4/mu-1",
        [('ladder = {"Scaffold"} if q["ladder"] < H else {"Explain"}', 'ladder = {"Scaffold"} if q["ladder"] <= H else {"Explain"}')],
    ),
    (
        "TUT-I4/mu-2",
        [('ladderAfter=q["ladder"] + 1, frusAfter=frus)', 'ladderAfter=q["ladder"] + (2 if W.get(c, 0) >= 3 else 1), frusAfter=frus)')],
    ),
    (
        "TUT-I4/mu-3",
        [
            (
                ASK_QUESTION,
                'claim=s.plan["steps"][s.cursor][1], ladder=s.resolutions[-1]["ladder"] if s.resolutions else 0, redirects=0, '
                'follow=s.resolutions[-1]["follow"] if s.resolutions else 0, frus=0)',
            )
        ],
    ),
    (
        "TUT-I4/mu-4",
        [('if c in ("Silence", "OffTopic") and q["redirects"] < p["R"]:', 'if c in ("Silence", "OffTopic") and q["redirects"] <= p["R"]:')],
    ),
    # TUT-I5 honest explanation
    ("TUT-I5/mu-1", [('    if c == "Question" or q["frus"] + W.get(c, 0) >= p["F"]:', '    if c == "Question" or q["frus"] >= p["F"]:')]),
    ("TUT-I5/mu-2", [(RULE_8B, "")]),
    ("TUT-I5/mu-3", [('    return ladder | followups(s), "8d"', '    return ladder | {"Explain"} | followups(s), "8d"')]),
    (
        "TUT-I5/mu-4",
        [
            (
                '    if r["reading"] == "Covers":\n        return {"Acknowledge"}, "8a"',
                '    if r["reading"] in ("Covers", "Partial"):\n        return {"Acknowledge"}, "8a"',
            )
        ],
    ),
    # TUT-I6 concealment (mu-4 and mu-5 are the term matcher's: shared kernel)
    (
        "TUT-I6/mu-1",
        [
            (
                'return set().union(set(p["heldOut"]), *(p["claims"][c]["terms"] for c in hidden))',
                'return set().union(*(p["claims"][c]["terms"] for c in hidden))',
            )
        ],
    ),
    (
        "TUT-I6/mu-2",
        [
            (
                '    if mv in ("Acknowledge", "Explain") and s.q is not None:\n        hidden.discard',
                "    if s.q is not None:\n        hidden.discard",
            )
        ],
    ),
    ("TUT-I6/mu-3", [('        prompt(s, e, e["pid"])\n', '        s.released.add(s.q["claim"])\n        prompt(s, e, e["pid"])\n')]),
    (
        "TUT-I6/mu-6",
        [
            (
                '    hidden = {c for c in p["claims"] if c not in s.released}\n    if mv',
                '    hidden = {s.q["claim"]} if s.q is not None else set()\n    if mv',
            )
        ],
    ),
    # TUT-I7 understanding is credited only for an independent articulation
    ("TUT-I7/mu-1", [(GRADE_TEST, '    if True:\n        return "Independent" if grade == "Confident" else "Unverified"\n')]),
    (
        "TUT-I7/mu-2",
        [
            (
                EXPLAIN_RESOLVED,
                '    if e["outcome"] == "Explained":\n        s.articulated.add(e["claim"])\n        s.q = None\n        return\n',
            )
        ],
    ),
    ("TUT-I7/mu-3", [('if len(found) == len(claim["rubric"]) and error is None:', 'if len(found) == len(claim["rubric"]):')]),
    (
        "TUT-I7/mu-4",
        [
            (
                'if not claim["rubric"] or any(not accepts for _, accepts in claim["rubric"]):',
                'if any(not accepts for _, accepts in claim["rubric"]):',
            )
        ],
    ),
    ("TUT-I7/mu-5", [('        return "Independent" if grade == "Confident" else "Unverified"', '        return "Independent"')]),
    ("TUT-I7/mu-6", [(ACKNOWLEDGE_RESOLVES, ACKNOWLEDGE_RESOLVES.replace('r["grade"], q["frus"])', '"Confident", q["frus"])'))]),
    # TUT-I8 the five recovery items
    (
        "TUT-I8/mu-1",
        [
            (
                '    s.lastResponse = dict(\n        pid=e["pid"],\n        qid=e["qid"],\n        text=e["text"],\n',
                '    s.lastResponse = dict(\n        pid=e["qid"],\n        qid=e["qid"],\n        text=e["text"],\n',
            )
        ],
    ),
    ("TUT-I8/mu-2", [('        s.lastPrompt = dict(pid=e["pid"], move=mv, text=e["text"], qid=None)\n', "")]),
    (
        "TUT-I8/mu-3",
        [
            (
                'for kind, claim, _ in s.plan["steps"][s.cursor :] if kind == "Guide"',
                'for kind, claim, _ in s.plan["steps"] if kind == "Guide"',
            )
        ],
    ),
    ("TUT-I8/mu-4", [(DISCARD_PHASE, 's.phase = ("Ready",)')]),
    # TUT-I9 stop and time budget
    (
        "TUT-I9/mu-1",
        [
            (
                ENVELOPE_1_2_3,
                """    if s.safetyHold:
        return {"SafeResponse"}, "1"
    if s.reengage:
        return {"ReEngage"}, "3"
    if s.stopRequested or budget_spent(s):
        return {"WrapUp"}, "2"
""",
            )
        ],
    ),
    (
        "TUT-I9/mu-2",
        [
            (
                '    s.status, s.epoch, s.reengage = "Active", e["epoch"], True\n',
                '    s.status, s.epoch, s.reengage = "Active", e["epoch"], True\n    s.stopRequested = False\n',
            )
        ],
    ),
    ("TUT-I9/mu-3", [('return s.active >= s.plan["B"] - s.plan["Wr"]', 'return s.active >= s.plan["B"]')]),
    (
        "TUT-I9/mu-4",
        [
            (
                'if e["e"] != "SessionResumed" and s.status != "Paused":',
                'if e["e"] not in ("SessionResumed", "MoveCommitted") and s.status != "Paused":',
            )
        ],
    ),
    ("TUT-I9/S9.4 (own)", [('    if e["label"] == "Stop":\n        s.stopRequested = True', '    if e["label"] == "Stop":\n        pass')]),
    # TUT-I10 safety stop
    (
        "TUT-I10/mu-1",
        [
            (
                ENVELOPE_1_2_3,
                """    if s.stopRequested or budget_spent(s):
        return {"WrapUp"}, "2"
    if s.reengage:
        return {"ReEngage"}, "3"
    if s.safetyHold:
        return {"SafeResponse"}, "1"
""",
            )
        ],
    ),
    ("TUT-I10/mu-2", [('s.phase[1] not in ("Disclosure", "Stop")', 's.phase[1] not in ("Stop",)')]),
    ("TUT-I10/mu-3", [('status, reason = "Ended", "Safety"', 'status, reason = "Paused", "Safety"')]),
    # the model's own
    (
        "TUT-I1/S1.3 (own)",
        [
            (
                '            s.phase = ("Ready",)\n            s.cursor += 1\n    elif mv == "Explain"',
                '            s.phase = ("Ready",)\n            s.cursor += 2\n    elif mv == "Explain"',
            )
        ],
    ),
    (
        "TUT-I3/S3.2 (own)",
        [
            (
                '            pid=cmd["pid"],\n            qid=s.lastPrompt["qid"],\n            text=cmd["text"],\n',
                '            pid=cmd["pid"],\n            qid=None,\n            text=cmd["text"],\n',
            )
        ],
    ),
    ("TUT-I4/K (own)", [('if q["follow"] >= s.plan["K"] or q["ladder"] >= H:', 'if q["follow"] > s.plan["K"] or q["ladder"] >= H:')]),
    ("TUT-I4/ladder-spent (own)", [('if q["follow"] >= s.plan["K"] or q["ladder"] >= H:', 'if q["follow"] >= s.plan["K"]:')]),
    (
        "TUT-I5/S5.2 (own)",
        [('    frus = q["frus"] + W.get(c, 0)  # the frustration after', '    frus = q["frus"]  # the frustration after')],
    ),
    ("TUT-I9/S9.3 (own)", [('if e["e"] != "SessionResumed" and s.status != "Paused":', 'if s.status != "Paused":')]),
]


def run_one(name, edits, sessions, steps):
    with open(base.__file__, encoding="utf-8") as model_file:
        source = model_file.read()
    mutated = source
    for old, new in edits:
        if mutated.count(old) != 1:
            return name, f"NOT APPLIED (the pattern occurs {mutated.count(old)} times): {old[:60]!r}"
        mutated = mutated.replace(old, new, 1)
    module = types.ModuleType("lesson_model")
    exec(compile(mutated, "lesson_model_mutant", "exec"), module.__dict__)
    sys.modules["lesson_model"] = module
    import check_lesson_model as checker

    importlib.reload(checker)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = checker.main(sessions, steps, 5)
    sys.modules["lesson_model"] = base
    first = out.getvalue().splitlines()[0] if out.getvalue() else ""
    return name, ("killed: " + first.split(": ", 1)[1][:90]) if code else "SURVIVED"


def main(sessions, steps):
    survived = 0
    for name, edits in MUTANTS:
        name, verdict = run_one(name, edits, sessions, steps)
        if not verdict.startswith("killed"):
            survived += 1
        print(f"{name:26} {verdict}")
    print(f"{len(MUTANTS)} mutants, {len(MUTANTS) - survived} killed, {survived} not killed")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]), int(sys.argv[2])))
