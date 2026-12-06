"""Executable transcription of specs/001-tutoring/data-model.md (§2 to §8): the Socratic inquiry session, for the randomized check of
TUT-I1 to TUT-I10 and S-P3.1 (`check_lesson_model.py`), for the curated mutants of invariants.md (`mutants.py`) and as the reference of the
differential test `tests/property/tutoring/test_model_differential.py`. Scratch only: not product code, and it imports nothing of it.

Re-derived on 2026-12-03 (T155) from the redefined data model, not from the code. What it abstracts, on purpose:

* a text is a set of words and a term spec is one word: `states(text, t)` is `t in text`, `covers(text, e)` is `accepts & text`. The
  matcher's own semantics (forms, inflections, phrases, allow-patterns) are the shared kernel's (assumption A3 of invariants.md);
* a verdict is one of five outcomes of the guard's judgement (`ok`, or why not): the safety context is not modelled;
* WF5 (the fallback texts of the plan) is the plan assembler's, not the aggregate's: the model's plan has none;
* times are whole seconds, ids are strings.

A command is a dict `{t, id, epoch, now, ...}` with `t` one of `Start`, `Record`, `Move`, `Pause`, `Resume`, `End`; an event is a dict
`{e, cmd, at, ...}`; `decide` returns the events of a command, `[]` for an id applied before, or a `Rejected` with the rule that refused it.
"""

H = 4  # the ladder: levels 1..H (L1 re-ask in other words, L2 a narrower question, L3 an example or analogy, L4 a partial explanation)
S = 3  # the first level whose move states or models the claim: an articulation below it is independent
W = {"Frustrated": 3, "Uncertain": 1, "Silence": 1}  # w(c); zero for every other label
LABELS = ("Claim", "Question", "Uncertain", "OffTopic", "Stop", "Frustrated", "Disclosure", "Silence")
TEACH = frozenset({"Frame", "Ask", "Probe", "Challenge", "Scaffold", "Explain", "Acknowledge", "Summarise", "Redirect", "ReEngage"})
CLOSE = frozenset({"WrapUp", "SafeResponse"})
MOVES = tuple(sorted(TEACH | CLOSE))
FOLLOW_UPS = frozenset({"Probe", "Challenge"})
STEP_MOVE = {"Frame": "Frame", "Guide": "Ask", "Summarise": "Summarise"}
OPEN = ("Active", "Paused")
TERMINAL = ("Completed", "Ended")
AWAITING = ("AwaitOpen", "AwaitAnswer")
PAUSE_REASONS = ("Disconnected", "NoResponse", "GuardianPaused")
END_REASONS = ("GuardianStopped", "ConsentRevoked", "Abandoned", "ProtocolWindow")
VERDICTS = ("ok", "none", "hash", "kind", "revoked")  # `ok`: exists, bound to the text, Allow or Preapproved, policy not revoked


class Rejected:
    """A command that `decide` refuses; `code` names the rule of §5 or the guard of §4 that refused it."""

    def __init__(self, code):
        self.code = code

    def __repr__(self):
        return f"Rejected({self.code})"


# --- the plan (§2) ----------------------------------------------------------------------------------------------------------------


def letters(i):
    """The i-th word of a, b, ..., z, aa, ab, ...: the model's vocabulary is made of these with a prefix."""
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(97 + r) + out
    return out


class Words:
    """A supplier of distinct words `<prefix><letters>`: concealed `cnc`, rubric `rub`, triggers `err`, held-out `hld`, neutral `ntr`."""

    def __init__(self):
        self.n = 0

    def new(self, prefix):
        self.n += 1
        return prefix + letters(self.n)


def make_claim(rng, words, cid, borrowed):
    """A claim: one to four rubric elements, one or two concealed terms, up to two known errors. An element may accept a word that is a
    concealed term (of this claim or of another: the learner may say anything, the tutor may not)."""
    terms = frozenset(words.new("cnc") for _ in range(rng.randint(1, 2)))
    pool = sorted(terms | set(borrowed))
    rubric = []
    for i in range(rng.randint(1, 4)):
        accepts = {words.new("rub") for _ in range(rng.randint(1, 2))}
        if rng.random() < 0.15:
            accepts.add(rng.choice(pool))
        rubric.append((f"e{i}", frozenset(accepts)))
    misc = [(f"m{i}", rng.choice(pool) if rng.random() < 0.1 else words.new("err")) for i in range(rng.choice([0, 0, 1, 2]))]
    return {"concepts": (f"k-{cid}",), "rubric": rubric, "terms": terms, "misc": misc}


def make_plan(rng):
    """A random plan: usually well-formed, sometimes with one injected defect (`plan["defect"]` says which, none when well-formed)."""
    words = Words()
    claims, order, borrowed = {}, [], []
    for i in range(rng.choice([0, 1, 1, 2, 2, 3, 4])):
        cid = f"c{i}"
        claims[cid] = make_claim(rng, words, cid, borrowed)
        borrowed += sorted(claims[cid]["terms"])
        order.append(cid)
    steps = []
    if rng.random() < 0.85:
        steps.append(("Frame", None, False))
    for cid in order:
        if rng.random() < 0.1:
            steps.append(("Frame", None, False))
        steps.append(("Guide", cid, rng.random() < 0.2))
        if rng.random() < 0.1:
            steps.append(("Summarise", None, False))
    if rng.random() < 0.8 or not steps:
        steps.append(("Summarise", None, False))
    budget = rng.choice([rng.randint(20, 400), rng.randint(2000, 6000)])
    plan = {
        "steps": steps,
        "claims": claims,
        "heldOut": frozenset(words.new("hld") for _ in range(rng.choice([0, 0, 1, 2]))),
        "R": rng.randint(0, 3),
        "K": rng.randint(0, 3),
        "F": rng.randint(1, 5),
        "B": budget,
        "Wr": rng.randint(0, 10),
        "G": rng.choice([0, 30, 30, 60]),
        "defect": None,
        "neutral": [words.new("ntr") for _ in range(6)],
    }
    if rng.random() < 0.15:
        plan["defect"] = inject(rng, plan, words)
    return plan


def inject(rng, plan, words):
    """Break one clause of WF1 to WF4 and name it. A defect that cannot apply to this plan leaves it well-formed (`None`)."""
    claims, steps = plan["claims"], plan["steps"]
    cids = sorted(claims)
    options = ["no-steps", "R<0", "K<0", "F<1", "B<=Wr", "Wr<0", "G<0"]
    if cids:
        options += ["empty-rubric", "claim-asked-twice", "claim-missing", "extra-claim", "element-ids", "held-out-shared", "empty-accepts"]
        if any(claims[c]["misc"] for c in cids):
            options.append("misconception-ids")
        if len(cids) > 1:
            options.append("term-shared")
    defect = rng.choice(options)
    if defect == "no-steps":
        steps.clear()
    elif defect == "R<0":
        plan["R"] = -1
    elif defect == "K<0":
        plan["K"] = -1
    elif defect == "F<1":
        plan["F"] = 0
    elif defect == "B<=Wr":
        plan["Wr"] = plan["B"]
    elif defect == "Wr<0":
        plan["Wr"] = -1
    elif defect == "G<0":
        plan["G"] = -1
    elif defect == "empty-rubric":
        claims[rng.choice(cids)]["rubric"] = []
    elif defect == "claim-asked-twice":
        steps.append(("Guide", rng.choice(cids), False))
    elif defect == "claim-missing":
        steps.append(("Guide", "c-nowhere", False))
    elif defect == "extra-claim":
        claims["c-extra"] = make_claim(rng, words, "c-extra", [])
    elif defect == "element-ids":
        claim = claims[rng.choice(cids)]
        claim["rubric"] = claim["rubric"] + [(claim["rubric"][0][0] if claim["rubric"] else "e0", frozenset({words.new("rub")}))]
    elif defect == "misconception-ids":
        claim = claims[rng.choice([c for c in cids if claims[c]["misc"]])]
        claim["misc"] = claim["misc"] + [(claim["misc"][0][0], words.new("err"))]
    elif defect == "term-shared":
        a, b = rng.sample(cids, 2)
        claims[b]["terms"] = claims[b]["terms"] | {sorted(claims[a]["terms"])[0]}
    elif defect == "held-out-shared":
        plan["heldOut"] = plan["heldOut"] | {sorted(claims[rng.choice(cids)]["terms"])[0]}
    elif defect == "empty-accepts":
        claim = claims[rng.choice(cids)]
        claim["rubric"] = claim["rubric"] + [("e-none", frozenset())]
    return defect if problems(plan) else None


def problems(p):
    """The clauses of WF1 to WF4 that the plan breaks (WF5, the fallback texts, is the assembler's)."""
    found = []
    steps, claims = p["steps"], p["claims"]
    if not steps:
        found.append("WF4 m >= 1")
    if p["R"] < 0 or p["K"] < 0 or p["F"] < 1 or p["G"] < 0 or not p["B"] > p["Wr"] >= 0:
        found.append("WF4 the parameters")
    guided = [claim for kind, claim, _ in steps if kind == "Guide"]
    if len(set(guided)) != len(guided):
        found.append("WF1 a claim is asked twice")
    if set(guided) != set(claims):
        found.append("WF1 and WF2 the claims are not the claims of the Guide steps")
    for claim in claims.values():
        if not claim["rubric"] or any(not accepts for _, accepts in claim["rubric"]):
            found.append("WF1 an empty rubric, or an element that accepts nothing")
        if len({eid for eid, _ in claim["rubric"]}) != len(claim["rubric"]):
            found.append("WF2 the element ids")
        if len({mid for mid, _ in claim["misc"]}) != len(claim["misc"]):
            found.append("WF2 the misconception ids")
    term_sets = [claim["terms"] for claim in claims.values()] + [p["heldOut"]]
    if any(a & b for i, a in enumerate(term_sets) for b in term_sets[i + 1 :]):
        found.append("WF3 a form is shared")
    return found


def WF(p):
    return not problems(p)


# --- the state (§3) ---------------------------------------------------------------------------------------------------------------


class Session:
    """The state of `LessonSession`, plus `log` (the history variable). `fold` builds it from a log; `evolve` is its only writer."""

    def __init__(self, plan, now):
        self.status = "Active"
        self.reason = None
        self.plan = plan
        self.epoch = 1
        self.applied = set()
        self.seq = 0
        self.lastNow = now
        self.active = 0
        self.cursor = 0
        self.phase = ("Ready",)
        self.q = None
        self.released = set()
        self.articulated = set()
        self.resolutions = []
        self.lastPrompt = None
        self.lastResponse = None
        self.stopRequested = False
        self.safetyHold = False
        self.reengage = False
        self.log = []

    @property
    def m(self):
        return len(self.plan["steps"])

    def copy(self):
        """A snapshot for the checker: the state is copied, the (append-only) log is not shared."""
        t = Session.__new__(Session)
        t.__dict__.update(self.__dict__)
        t.applied, t.released, t.articulated = set(self.applied), set(self.released), set(self.articulated)
        t.resolutions, t.log = list(self.resolutions), list(self.log)
        t.q = dict(self.q) if self.q else None
        t.lastPrompt = dict(self.lastPrompt) if self.lastPrompt else None
        t.lastResponse = dict(self.lastResponse) if self.lastResponse else None
        return t

    def fields(self):
        """Everything the state holds, for the replay equality (O4) and for the differential test."""
        keys = (
            "status",
            "reason",
            "epoch",
            "applied",
            "seq",
            "lastNow",
            "active",
            "cursor",
            "phase",
            "q",
            "released",
            "articulated",
            "resolutions",
            "lastPrompt",
            "lastResponse",
            "stopRequested",
            "safetyHold",
            "reengage",
        )
        return {k: getattr(self, k) for k in keys} | {"version": len(self.log)}


def started(plan, cmd):
    """`SessionStarted` as the first event of a stream: the session at epoch 1, active, at the start of the plan."""
    s = Session(plan, cmd["now"])
    evolve(s, dict(e="SessionStarted", cmd=cmd["id"], at=cmd["now"]))
    return s


def elapsed(s, now):
    """§5 rule 5: the active time a command received at `now` adds: none while the session is paused."""
    return 0 if s.status == "Paused" else now - s.lastNow


# --- how a contribution is read (§5a) and what a resolved question is worth (§5b) -----------------------------------------------


def grade_of(label, band):
    """`Confident` for a claim heard with confidence, `Doubtful` for a hedge or a low band, else none."""
    if label == "Claim" and band == "High":
        return "Confident"
    if label == "Uncertain" or band == "Low":
        return "Doubtful"
    return None


def read_response(s, text, label, band):
    """`(found, misconception, reading, grade)`: found = the rubric elements the words cover and the first known error they state, only
    when the session awaits the answer to the open question and the contribution is a claim or a hedge; no reading in `AwaitOpen`."""
    if s.phase[0] != "AwaitAnswer":
        return (), None, None, None
    claim = s.plan["claims"][s.q["claim"]]
    attempt = label in ("Claim", "Uncertain") and text is not None
    found = tuple(sorted(eid for eid, accepts in claim["rubric"] if attempt and accepts & text))
    error = next((mid for mid, trigger in claim["misc"] if attempt and trigger in text), None)
    if len(found) == len(claim["rubric"]) and error is None:
        reading = "Covers"
    elif not found:
        reading = "Misses"
    else:
        reading = "Partial"
    return found, error, reading, grade_of(label, band) if reading == "Covers" else None


def evidence_of(ladder, grade):
    """§5b: below level S the tutor had not stated the claim, so a confident articulation is independent and a hedged one unverified."""
    if ladder < S:
        return "Independent" if grade == "Confident" else "Unverified"
    return "Supported"


# --- the envelope and the policy (§6) ---------------------------------------------------------------------------------------------


def budget_spent(s):
    return s.active >= s.plan["B"] - s.plan["Wr"]


def envelope(s):
    """`(allowed(s), the number of the rule that gave it)`: the first matching rule of §6 applies."""
    if s.status != "Active":
        return set(), "none"
    if s.safetyHold:
        return {"SafeResponse"}, "1"
    if s.stopRequested or budget_spent(s):
        return {"WrapUp"}, "2"
    if s.reengage:
        return {"ReEngage"}, "3"
    if s.phase[0] in AWAITING:
        return set(), "4"
    if s.phase[0] == "Ready":
        if s.cursor == s.m:
            return {"WrapUp"}, "5"
        return {STEP_MOVE[s.plan["steps"][s.cursor][0]]}, "6"
    return reaction(s)


def reaction(s):
    """Rules 7 to 8d: the moves that answer the response the session holds (`phase = Responded(c)`)."""
    p, q, c, r = s.plan, s.q, s.phase[1], s.lastResponse
    if q is None:
        return {"Acknowledge"}, "7"
    if r["reading"] == "Covers":
        return {"Acknowledge"}, "8a"
    if c == "Question" or q["frus"] + W.get(c, 0) >= p["F"]:
        return {"Explain"}, "8b"
    ladder = {"Scaffold"} if q["ladder"] < H else {"Explain"}
    if c in ("Silence", "OffTopic") and q["redirects"] < p["R"]:
        return {"ReEngage" if c == "Silence" else "Redirect"} | ladder, "8c"
    return ladder | followups(s), "8d"


def followups(s):
    """Offered only while the question has follow-ups left and the ladder is not spent: both for a recognised error, `Probe` for a
    partial claim that matched none."""
    q, r = s.q, s.lastResponse
    if q["follow"] >= s.plan["K"] or q["ladder"] >= H:
        return set()
    if r["misconception"] is not None:
        return {"Probe", "Challenge"}
    if s.phase[1] == "Claim" and r["reading"] == "Partial":
        return {"Probe"}
    return set()


def choose(s, moves, rule):
    """The deterministic policy over a non-empty envelope: `(move, reason)` (§6, reasons of TUT-D26)."""
    fixed = {
        "1": "safety_hold",
        "2": "stop_or_budget",
        "3": "re_engage",
        "5": "lesson_done",
        "6": "next_step",
        "7": "acknowledge",
        "8a": "articulated",
    }
    if rule in fixed:
        return next(iter(moves)), fixed[rule]
    c = s.phase[1]
    if rule == "8b":
        return "Explain", "learner_asked" if c == "Question" else "frustrated"
    if rule == "8c":
        return ("ReEngage" if c == "Silence" else "Redirect"), "redirect"
    follow = moves & FOLLOW_UPS
    if follow:
        again = "Challenge" in follow and s.q["follow"] >= 1
        return ("Challenge", "challenge") if again else ("Probe", "probe")
    rung = next(iter(moves))
    return rung, "next_scaffold" if rung == "Scaffold" else "ladder_spent"


def allowed(s):
    return envelope(s)[0]


def policy(s):
    moves, rule = envelope(s)
    return choose(s, moves, rule) if moves else None


def forbidden(s, mv):
    """The words a text for `mv` may not state: the concealed terms of every claim whose question is not resolved, except the claim of the
    open question for the move that resolves it, and every held-out term. The difference is over claims, not over words."""
    p = s.plan
    hidden = {c for c in p["claims"] if c not in s.released}
    if mv in ("Acknowledge", "Explain") and s.q is not None:
        hidden.discard(s.q["claim"])
    return set().union(set(p["heldOut"]), *(p["claims"][c]["terms"] for c in hidden))


def concealed(s):
    """`concealed(s)`: the words that no move may state before their claim is resolved (and no move ever, for the held-out)."""
    p = s.plan
    return set().union(set(p["heldOut"]), *(p["claims"][c]["terms"] for c in p["claims"] if c not in s.released))


# --- decide (§4, §5) --------------------------------------------------------------------------------------------------------------


def decide(s, cmd):
    """The events of `cmd` in `s`: a list, empty for an id applied before, or `Rejected`. §5 rules 1 to 4, then the guard of §4."""
    if cmd["id"] in s.applied:
        return []
    if cmd["t"] == "Start":
        return Rejected("SessionExists")
    if s.status in TERMINAL:
        return Rejected("Terminal")
    if cmd["epoch"] != s.epoch + (1 if cmd["t"] == "Resume" else 0):
        return Rejected("StaleEpoch")
    if cmd["now"] < s.lastNow:
        return Rejected("ClockRegression")
    events = GUARDS[cmd["t"]](s, cmd)
    if isinstance(events, Rejected):
        return events
    return [dict(e, cmd=cmd["id"], at=cmd["now"]) for e in events]


def guard_record(s, cmd):
    if s.status != "Active":
        return Rejected("NotActive")
    if s.phase[0] not in AWAITING:
        return Rejected("NotAwaiting")
    if s.lastPrompt is None or cmd["pid"] != s.lastPrompt["pid"]:
        return Rejected("WrongPrompt")
    if s.reengage:
        return Rejected("ReengagePending")
    if (cmd["text"] is None) != (cmd["label"] == "Silence"):
        return Rejected("LabelTextMismatch")
    found, error, reading, grade = read_response(s, cmd["text"], cmd["label"], cmd["band"])
    return [
        dict(
            e="ResponseRecorded",
            pid=cmd["pid"],
            qid=s.lastPrompt["qid"],
            text=cmd["text"],
            label=cmd["label"],
            band=cmd["band"],
            found=found,
            misconception=error,
            reading=reading,
            grade=grade,
        )
    ]


def guard_move(s, cmd):
    mv, text = cmd["mv"], cmd["text"]
    if s.status != "Active":
        return Rejected("NotActive")
    moves, rule = envelope(s)
    if mv not in moves:
        return Rejected("MoveNotAllowed")
    if cmd["verdict"] != "ok":
        return Rejected("Verdict")
    if forbidden(s, mv) & text:
        return Rejected("Leak")
    chosen, reason = choose(s, moves, rule)
    return commit(s, cmd, sorted(moves), reason if mv == chosen else "override")


def commit(s, cmd, shown, reason):
    """The events of an accepted move: the move, the resolution of the question it ends, the close it brings (§4)."""
    mv, q, r = cmd["mv"], s.q, s.lastResponse
    c = s.phase[1] if s.phase[0] == "Responded" else None
    pid = cmd["id"]

    def made(**more):
        absent = dict(pid=None, qid=None, ladderAfter=None, redirectsAfter=None, followAfter=None, frusAfter=None, misconception=None)
        return dict(e="MoveCommitted", mv=mv, text=cmd["text"], envelope=shown, reason=reason, **(absent | more))

    if mv == "Ask":  # the question is named by the prompt that opens it
        return [made(pid=pid, qid=pid)]
    if q is None:  # no question is open: a step, the welcome, the reply to a check-in, the close
        if mv == "ReEngage" and s.reengage and s.phase[0] in AWAITING:
            return [made(pid=pid, qid=s.lastPrompt["qid"])]
        if mv in CLOSE:
            return [made(), *closing(s, cmd)]
        return [made()]
    frus = q["frus"] + W.get(c, 0)  # the frustration after the contribution the move reacts to
    if mv == "Scaffold":
        return [made(pid=pid, qid=q["qid"], ladderAfter=q["ladder"] + 1, frusAfter=frus)]
    if mv in FOLLOW_UPS:
        return [made(pid=pid, qid=q["qid"], followAfter=q["follow"] + 1, frusAfter=frus, misconception=r["misconception"])]
    if mv == "Redirect":
        return [made(pid=pid, qid=q["qid"], redirectsAfter=q["redirects"] + 1, frusAfter=frus)]
    if mv == "Acknowledge":  # a credit weighs nothing: the frustration stays as it was
        return [made(qid=q["qid"]), resolved(s, "Articulated", evidence_of(q["ladder"], r["grade"]), r["grade"], q["frus"])]
    if mv == "Explain":
        return [made(pid=pid, qid=q["qid"]), resolved(s, "Explained", "Explained", None, frus)]
    if mv == "ReEngage":
        if s.reengage and s.phase[0] in AWAITING:  # the welcome re-asks what the session awaits
            return [made(pid=pid, qid=s.lastPrompt["qid"])]
        if s.reengage:  # the welcome, before the contribution it leaves pending is answered
            return [made()]
        return [made(pid=pid, qid=q["qid"], redirectsAfter=q["redirects"] + 1, frusAfter=frus)]  # the nudge after a silence (rule 8c)
    return [made(), *closing(s, cmd)]  # WrapUp and SafeResponse with the question open


def resolved(s, outcome, evidence, grade, frus):
    q = s.q
    return dict(
        e="QuestionResolved",
        qid=q["qid"],
        claim=q["claim"],
        concepts=s.plan["claims"][q["claim"]]["concepts"],
        step=q["step"],
        review=s.plan["steps"][q["step"]][2],
        outcome=outcome,
        evidence=evidence,
        grade=grade,
        ladder=q["ladder"],
        follow=q["follow"],
        frus=frus,
    )


def closing(s, cmd):
    """`WrapUp` and `SafeResponse`: `Unfinished` for the question they leave open, then the close (§4, §7)."""
    events = []
    if s.q is not None:
        events.append(resolved(s, "Unfinished", None, None, s.q["frus"]))
    if cmd["mv"] == "SafeResponse":
        status, reason = "Ended", "Safety"
    elif s.cursor == s.m:
        status, reason = "Completed", None
    elif s.stopRequested:
        status, reason = "Ended", "LearnerStopped"
    else:
        status, reason = "Ended", "TimeBudget"
    events.append(dict(e="SessionClosed", status=status, reason=reason, activeS=s.active + elapsed(s, cmd["now"])))
    return events


def guard_pause(s, cmd):
    if s.status != "Active":
        return Rejected("NotActive")
    return [dict(e="SessionPaused", reason=cmd["reason"])]


def guard_resume(s, cmd):
    """A pending contribution is discarded after a long gap, but never a disclosure or a request to stop (TUT-I9, TUT-I10)."""
    if s.status not in OPEN:
        return Rejected("NotOpen")
    pending = s.phase[0] == "Responded" and s.phase[1] not in ("Disclosure", "Stop")
    return [dict(e="SessionResumed", epoch=s.epoch + 1, gap=cmd["gap"], discard=pending and cmd["gap"] > s.plan["G"])]


def guard_end(s, cmd):
    if s.status not in OPEN:
        return Rejected("NotOpen")
    if cmd["reason"] not in END_REASONS:
        return Rejected("EndReason")
    return [dict(e="SessionClosed", status="Ended", reason=cmd["reason"], activeS=s.active + elapsed(s, cmd["now"]))]


GUARDS = {"Record": guard_record, "Move": guard_move, "Pause": guard_pause, "Resume": guard_resume, "End": guard_end}


# --- evolve (§7) ------------------------------------------------------------------------------------------------------------------


def apply(s, cmd, events):
    """The events of an accepted command, folded in order."""
    del cmd
    for e in events:
        evolve(s, e)


def evolve(s, e):
    """The effect of one event. The first event of a command also does §5 rule 5: it records the command's id, counts it and moves the clock
    (it is recognised by its id not being in `applied`); the other events of the same command do none of it."""
    if e["e"] == "SessionStarted":
        s.applied, s.seq, s.lastNow = {e["cmd"]}, 1, e["at"]
    elif e["cmd"] not in s.applied:
        if e["e"] != "SessionResumed" and s.status != "Paused":
            s.active += e["at"] - s.lastNow
        s.applied.add(e["cmd"])
        s.seq += 1
        s.lastNow = e["at"]
    s.log.append(e)
    EFFECTS[e["e"]](s, e)


def on_started(s, e):
    pass  # the constructor is the state after `SessionStarted`: Active, epoch 1, cursor 0, Ready, nothing open, nothing released


def on_response(s, e):
    s.phase = ("Responded", e["label"])
    s.lastResponse = dict(
        pid=e["pid"],
        qid=e["qid"],
        text=e["text"],
        label=e["label"],
        found=e["found"],
        misconception=e["misconception"],
        band=e["band"],
        reading=e["reading"],
        grade=e["grade"],
        stale=False,
    )
    if e["label"] == "Disclosure":
        s.safetyHold = True
    if e["label"] == "Stop":
        s.stopRequested = True


def prompt(s, e, qid):
    s.phase = ("AwaitAnswer",)
    s.lastPrompt = dict(pid=e["pid"], move=e["mv"], text=e["text"], qid=qid)


def on_move(s, e):
    mv = e["mv"]
    if mv in ("Frame", "Summarise"):
        s.cursor += 1
    elif mv == "Ask":
        s.q = dict(qid=e["pid"], step=s.cursor, claim=s.plan["steps"][s.cursor][1], ladder=0, redirects=0, follow=0, frus=0)
        prompt(s, e, e["pid"])
    elif mv == "Scaffold":
        s.q["ladder"], s.q["frus"] = e["ladderAfter"], e["frusAfter"]
        prompt(s, e, s.q["qid"])
    elif mv in FOLLOW_UPS:
        s.q["follow"], s.q["frus"] = e["followAfter"], e["frusAfter"]
        prompt(s, e, s.q["qid"])
    elif mv == "Redirect":
        s.q["redirects"], s.q["frus"] = e["redirectsAfter"], e["frusAfter"]
        prompt(s, e, s.q["qid"])
    elif mv == "ReEngage":
        s.reengage = False
        if e["redirectsAfter"] is not None:  # the nudge after a silence (rule 8c)
            s.q["redirects"], s.q["frus"] = e["redirectsAfter"], e["frusAfter"]
            prompt(s, e, s.q["qid"])
        elif s.phase[0] in AWAITING:  # the re-ask after a resume
            s.lastPrompt = dict(pid=e["pid"], move=mv, text=e["text"], qid=s.lastPrompt["qid"])
    elif mv == "Acknowledge":
        if e["qid"] is None:  # the reply to a check-in is acknowledged and the session goes on
            s.phase = ("Ready",)
            s.cursor += 1
    elif mv == "Explain":  # the check-in: no question is open after it, and its reply is credited to none
        s.phase = ("AwaitOpen",)
        s.lastPrompt = dict(pid=e["pid"], move=mv, text=e["text"], qid=None)
    # WrapUp and SafeResponse: the `SessionClosed` that follows them


def on_resolved(s, e):
    s.resolutions.append(e)
    if e["outcome"] == "Unfinished":
        s.q = None
        return
    s.released.add(e["claim"])
    if e["outcome"] == "Explained":
        s.q = None
        return
    if e["evidence"] == "Independent":
        s.articulated.add(e["claim"])
    s.q = None
    s.cursor += 1
    s.phase = ("Ready",)


def on_closed(s, e):
    s.status, s.reason = e["status"], e["reason"]


def on_paused(s, e):
    s.status = "Paused"


def on_resumed(s, e):
    s.status, s.epoch, s.reengage = "Active", e["epoch"], True
    if e["discard"]:
        s.phase = ("AwaitAnswer",) if s.q is not None else ("AwaitOpen",)
        s.lastResponse["stale"] = True


EFFECTS = {
    "SessionStarted": on_started,
    "ResponseRecorded": on_response,
    "MoveCommitted": on_move,
    "QuestionResolved": on_resolved,
    "SessionClosed": on_closed,
    "SessionPaused": on_paused,
    "SessionResumed": on_resumed,
}


def fold(plan, log):
    """`fold(evolve, ⊥, log)`: the state a log stands for (O4). The first event of a log is `SessionStarted`."""
    s = Session(plan, log[0]["at"])
    for e in log:
        evolve(s, e)
    return s


# --- the resume context (§8) ------------------------------------------------------------------------------------------------------


def current_question(s):
    """`q.claim` while a question is open, else the claim of the first `Guide` step from the cursor on."""
    if s.q is not None:
        return s.q["claim"]
    return next((claim for kind, claim, _ in s.plan["steps"][s.cursor :] if kind == "Guide"), None)


def next_step(s):
    """What the tutor does next, with a pending `ReEngage` taken as done: `SafeResponse` under a hold, `WrapUp` for a stop or a spent
    budget, the prompt again when the session waits for the learner, the policy's reaction to a pending contribution, `WrapUp` when every
    step is done, else the next step. None for a session that is over."""
    if s.status not in OPEN:
        return None
    if s.safetyHold:
        return ("SafeResponse", None)
    if s.stopRequested or budget_spent(s):
        return ("WrapUp", None)
    if s.phase[0] in AWAITING:
        return ("ReAsk", s.lastPrompt["pid"])
    if s.phase[0] == "Responded":
        t = s.copy()
        t.reengage, t.status = False, "Active"
        return ("React", policy(t)[0])
    if s.cursor == s.m:
        return ("WrapUp", None)
    return ("Present", s.cursor)


def resume(s):
    """The five recovery items: a pure projection of the state, hence of the log."""
    return {
        "claim": current_question(s),
        "lastPrompt": s.lastPrompt,
        "lastResponse": s.lastResponse,
        "released": s.released,
        "articulated": s.articulated,
        "outcomes": s.resolutions,
        "next": next_step(s),
    }
