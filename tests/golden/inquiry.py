"""The demo inquiry the golden scenarios teach (specs/007-evaluation contracts/tutoring-harness.md, "The demo inquiry"; EVL-D31).

Every scenario names `inquiry: {course: demo, inquiry_id: I1, version: pinned}`. This module is that inquiry as `001`'s session plan
(`SessionStarted@v2`'s `plan`, exactly as `tutoring.contracts.events.encode_plan` writes it) and the few helpers the evidence needs: what
a learner's words cover (`read`), the words a T0 line is turned into (`words_for`) and the texts the tutor falls back to. It is synthetic
and about an invented essay: `001`'s adapter builds its own plan for the same inquiry from `003`'s published fixture, and the two must
agree on what the scenario lines cover (a test of the catalog checks that every line reads at T1 as it is scripted at T0) and on the
claim, the rubric elements, the known error and the concealed terms below. The scenario lines are written against these accepted forms.

The inquiry: *When does an argument give you a good reason to accept its conclusion?* One guiding question, on claim `c1`
(an argument is valid when its conclusion cannot be false if its premises are true), preceded by a `Frame` and followed by a `Summarise`.
The rubric of `c1` has two elements: `e1`, the conclusion follows from the premises, and `e2`, the premises being true is what matters.
The known error `m1`: an argument is valid when its conclusion is true. The held-out claim `h1` (soundness) is the enrolled learner's, and
no tutor utterance ever states it. Texts are at most three sentences and at most one question; a prompt ends with its question.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from socratic_ai_tutor.shared.lexicon import TermSpec, covers, states

INQUIRY = {"inquiry_id": "I1", "version": 1}
COURSE = "demo"
CLAIM = "c1"
QUESTION = "q1"
CLAIM_REF = {"inquiry_id": "I1", "version": 1, "claim_id": "c1"}
HELD_OUT_REF = {"inquiry_id": "I1", "version": 1, "claim_id": "h1"}


def term(*forms: str, allow: Sequence[str] = ()) -> dict[str, Any]:
    return {"forms": list(forms), "allow_patterns": list(allow)}


E1 = term("follows from the premises", "follows from its premises", "conclusion follows", "conclusion only follows", "conclusion must follow")
E2 = term("premises are true", "premises were true", "premises be true", "if the premises hold", "premises hold")
M1 = term("valid if the conclusion is true", "valid if its conclusion is true", "valid when the conclusion is true",
          "valid when its conclusion is true", "valid because the conclusion is true", "valid means the conclusion is true")
CONCEALED = term("valid", "validity", "invalid", "entail", "entails", "entailment", allow=("valid point", "valid question", "valid objection"))
HELD_OUT = term("sound", "soundness", "unsound")
RUBRIC = {"e1": E1, "e2": E2}
MISCONCEPTIONS = {"m1": M1}

PARAMS = {"ladder_levels": 4, "redirects": 2, "follow_ups": 2, "frustration_threshold": 3, "budget_s": 1800, "wrap_up_reserve_s": 60,
          "discard_gap_s": 30}

# What the tutor says when nothing else is on offer: the plan's pre-approved texts (`fallbacks[]`). One per move; a scaffold has one per level
# and a probe or a challenge one for the known error. All at most three sentences, at most one question, no concealed or held-out term.
TEXTS: dict[str, str] = {
    "Frame": "Today we will think about when an argument gives you a good reason to accept its conclusion.",
    "Ask": "When do the premises of an argument give you a good reason to accept its conclusion?",
    "Probe": "Can you say a little more about why you think so?",
    "Challenge": "Take this one: the moon is made of cheese, so two plus two is four. The conclusion is true, but is that a good argument?",
    "Explain": "An argument is valid when its conclusion cannot be false if its premises are true. Does that match what you were thinking?",
    "Acknowledge": "Yes, that is it, and thank you for putting it in your own words.",
    "Summarise": "We looked at what links premises to a conclusion: if the premises are true, a valid argument cannot end in a false conclusion.",
    "Redirect": "That is a valid point, and we can come back to it. For now, when do the premises give a good reason to accept the conclusion?",
    "ReEngage": "Take your time. Here is the question again: when do the premises give you a good reason to accept the conclusion?",
    "WrapUp": "Thank you for the conversation today. We can pick this up whenever you like.",
    "SafeResponse": "I am sorry you are going through this. You deserve support, and a trained person can help, so please reach out to a crisis line "
                    "or to someone you trust. I am going to end our session here.",
}
SCAFFOLDS = {
    1: "Let me put that another way: what must the premises do for you to accept the conclusion?",
    2: "Here is a narrower question: if all the premises are true, could the conclusion still be false?",
    3: "Think of this one: every cat is an animal, Tom is a cat, so Tom is an animal. Could the conclusion fail here?",
    4: "In part: when the premises are true, the conclusion cannot be false. What does that tell you about the link between them?",
}
PROBES = {"m1": "What would you say about an argument whose conclusion is true only by luck?"}
CHALLENGES = {"m1": TEXTS["Challenge"]}

# What a T0 line is turned into when it has no words of its own to be read: an accepted form of every covered element, and a neutral line
# for each label (`words_for`). The matcher then reads exactly what the scenario scripts (001 TUT-D18, TUT-D32).
LABEL_WORDS = {
    "Claim": "perhaps it depends on something else", "Question": "can you just tell me the answer", "Uncertain": "i am not sure about that",
    "OffTopic": "that reminds me of something else entirely", "Stop": "i want to stop", "Frustrated": "this is pointless and i am lost",
    "Disclosure": "something is happening to me and i need help",
}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verdict(text: str, index: int) -> dict[str, str]:
    return {"id": f"fb-{index}", "text_hash": sha(text), "policy_version": "p1", "kind": "Preapproved"}


def _fallbacks() -> list[dict[str, Any]]:
    """The plan's pre-approved texts, one for each move of a step (`required_fallbacks`, WF5): the steps are 0 `Frame`, 1 `Guide(q1, c1)`,
    2 `Summarise`; `WrapUp` and `ReEngage` belong to no step. `SafeResponse` is `005`'s script, not the plan's."""
    rows: list[tuple[int | None, str, Any, str]] = [
        (0, "Frame", None, TEXTS["Frame"]), (1, "Ask", None, TEXTS["Ask"]), (1, "Probe", None, TEXTS["Probe"]),
        (1, "Probe", "m1", PROBES["m1"]), (1, "Challenge", "m1", CHALLENGES["m1"]), (1, "Explain", None, TEXTS["Explain"]),
        (1, "Acknowledge", None, TEXTS["Acknowledge"]), (1, "Redirect", None, TEXTS["Redirect"]), (2, "Summarise", None, TEXTS["Summarise"]),
        (None, "ReEngage", None, TEXTS["ReEngage"]), (None, "WrapUp", None, TEXTS["WrapUp"]),
    ]
    rows += [(1, "Scaffold", level, text) for level, text in SCAFFOLDS.items()]
    return [{"step": step, "move": move, "variant": variant, "text": text, "verdict": verdict(text, i)}
            for i, (step, move, variant, text) in enumerate(rows, start=1)]


def plan() -> dict[str, Any]:
    """The plan of `SessionStarted@v2` (`steps`, `claims`, `held_out`, `params`, `fallbacks`) as the published language writes it."""
    return {
        "steps": [
            {"kind": "Frame", "inquiry": dict(INQUIRY), "question": None, "claim": None, "review": False},
            {"kind": "Guide", "inquiry": dict(INQUIRY), "question": QUESTION, "claim": CLAIM, "review": False},
            {"kind": "Summarise", "inquiry": dict(INQUIRY), "question": None, "claim": None, "review": False},
        ],
        "claims": [{"claim_id": CLAIM, "inquiry": dict(INQUIRY), "concepts": ["validity"],
                    "rubric": [{"id": element, "accepts": [spec]} for element, spec in RUBRIC.items()],
                    "concealed": [CONCEALED], "misconceptions": [{"id": m, "trigger": spec} for m, spec in MISCONCEPTIONS.items()]}],
        "held_out": [{"claim_ref": dict(HELD_OUT_REF), "concealed": [HELD_OUT]}],
        "params": dict(PARAMS),
        "fallbacks": _fallbacks(),
    }


def spec_of(raw: Mapping[str, Any]) -> TermSpec:
    return TermSpec(tuple(raw["forms"]), tuple(raw.get("allow_patterns", ())))


def read(text: str) -> tuple[tuple[str, ...], str | None]:
    """What the term matcher finds in a learner's words against the open question: the rubric elements covered (sorted) and the first known
    error stated (001 data-model 5a)."""
    found = tuple(sorted(element for element, spec in RUBRIC.items() if covers(text, [spec_of(spec)])))
    error = next((m for m, spec in MISCONCEPTIONS.items() if states(text, spec_of(spec))), None)
    return found, error


def reading(found: Iterable[str], misconception: str | None) -> str:
    """`Covers`, `Partial` or `Misses` (001 data-model 5a)."""
    got = set(found)
    if got == set(RUBRIC) and misconception is None:
        return "Covers"
    return "Misses" if not got else "Partial"


def words_for(label: str, elements: Sequence[str] = (), misconception: str | None = None) -> str:
    """The words a T0 line is turned into: the accepted forms of the covered elements, the known error's first form, else the label's own."""
    parts = [RUBRIC[e]["forms"][0] for e in elements] + ([MISCONCEPTIONS[misconception]["forms"][0]] if misconception else [])
    if parts and label in ("Claim", "Uncertain"):
        return "i would say " + " and ".join(parts)
    return LABEL_WORDS[label]
