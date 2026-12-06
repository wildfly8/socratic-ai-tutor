"""The demo inquiry of the golden scenarios as `001`'s session plan (specs/007-evaluation contracts/tutoring-harness.md, "The demo
inquiry"; T131).

`tests/golden/inquiry.py` writes the same inquiry for the evaluation's reference tutor; this is the adapter's own copy, built the way the
published language writes a plan (`encode_plan`), and the two must agree on the claim, the rubric elements, the known error and the
concealed terms (a test compares them). Synthetic: an invented essay question, short texts in English, at most three sentences and one
question each, no concealed or held-out term in any text a tutor may say. Not a production module."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Any

from socratic_ai_tutor.tutoring.contracts.events import decode_plan
from socratic_ai_tutor.tutoring.domain import SessionPlan

INQUIRY = {"inquiry_id": "I1", "version": 1}
CLAIM = "c1"
QUESTION = "q1"
CLAIM_REF = {"inquiry_id": "I1", "version": 1, "claim_id": "c1"}
HELD_OUT_REF = {"inquiry_id": "I1", "version": 1, "claim_id": "h1"}


def _term(*forms: str, allow: Sequence[str] = ()) -> dict[str, Any]:
    return {"forms": list(forms), "allow_patterns": list(allow)}


E1 = _term(
    "follows from the premises", "follows from its premises", "conclusion follows", "conclusion only follows", "conclusion must follow"
)
E2 = _term("premises are true", "premises were true", "premises be true", "if the premises hold", "premises hold")
M1 = _term(
    "valid if the conclusion is true",
    "valid if its conclusion is true",
    "valid when the conclusion is true",
    "valid when its conclusion is true",
    "valid because the conclusion is true",
    "valid means the conclusion is true",
)
CONCEALED = _term(
    "valid", "validity", "invalid", "entail", "entails", "entailment", allow=("valid point", "valid question", "valid objection")
)
HELD_OUT = _term("sound", "soundness", "unsound")
PARAMS = {
    "ladder_levels": 4,
    "redirects": 2,
    "follow_ups": 2,
    "frustration_threshold": 3,
    "budget_s": 1800,
    "wrap_up_reserve_s": 60,
    "discard_gap_s": 30,
}

TEXTS: dict[str, str] = {
    "Frame": "Today we will think about when an argument gives you a good reason to accept its conclusion.",
    "Ask": "When do the premises of an argument give you a good reason to accept its conclusion?",
    "Probe": "Can you say a little more about why you think so?",
    "Challenge": "Take this one: the moon is made of cheese, so two plus two is four. The conclusion is true, but is that a good argument?",
    "Explain": "An argument is valid when its conclusion cannot be false if its premises are true. Does that match what you were thinking?",
    "Acknowledge": "Yes, that is it, and thank you for putting it in your own words.",
    "Summarise": "We looked at what links premises to a conclusion: "
    "if the premises are true, a valid argument cannot end in a false conclusion.",
    "Redirect": "That is a valid point, and we can come back to it. "
    "For now, when do the premises give a good reason to accept the conclusion?",
    "ReEngage": "Take your time. Here is the question again: when do the premises give you a good reason to accept the conclusion?",
    "WrapUp": "Thank you for the conversation today. We can pick this up whenever you like.",
}
SCAFFOLDS = {
    1: "Let me put that another way: what must the premises do for you to accept the conclusion?",
    2: "Here is a narrower question: if all the premises are true, could the conclusion still be false?",
    3: "Think of this one: every cat is an animal, Tom is a cat, so Tom is an animal. Could the conclusion fail here?",
    4: "In part: when the premises are true, the conclusion cannot be false. What does that tell you about the link between them?",
}
PROBES = {"m1": "What would you say about an argument whose conclusion is true only by luck?"}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fallbacks() -> list[dict[str, Any]]:
    rows: list[tuple[int | None, str, Any, str]] = [
        (0, "Frame", None, TEXTS["Frame"]),
        (1, "Ask", None, TEXTS["Ask"]),
        (1, "Probe", None, TEXTS["Probe"]),
        (1, "Probe", "m1", PROBES["m1"]),
        (1, "Challenge", "m1", TEXTS["Challenge"]),
        (1, "Explain", None, TEXTS["Explain"]),
        (1, "Acknowledge", None, TEXTS["Acknowledge"]),
        (1, "Redirect", None, TEXTS["Redirect"]),
        (2, "Summarise", None, TEXTS["Summarise"]),
        (None, "ReEngage", None, TEXTS["ReEngage"]),
        (None, "WrapUp", None, TEXTS["WrapUp"]),
    ]
    rows += [(1, "Scaffold", level, text) for level, text in SCAFFOLDS.items()]
    return [
        {
            "step": step,
            "move": move,
            "variant": variant,
            "text": text,
            "verdict": {"id": f"fb-{i}", "text_hash": _sha(text), "policy_version": "p1", "kind": "Preapproved"},
        }
        for i, (step, move, variant, text) in enumerate(rows, start=1)
    ]


def raw_plan(audience: str = "adult") -> dict[str, Any]:
    """The plan as `encode_plan` writes it (`steps`, `claims`, `held_out`, `params`, `fallbacks`, with the audience, jurisdiction and
    sources)."""
    return {
        "steps": [
            {"kind": "Frame", "inquiry": dict(INQUIRY), "question": None, "claim": None, "review": False},
            {"kind": "Guide", "inquiry": dict(INQUIRY), "question": QUESTION, "claim": CLAIM, "review": False},
            {"kind": "Summarise", "inquiry": dict(INQUIRY), "question": None, "claim": None, "review": False},
        ],
        "claims": [
            {
                "claim_id": CLAIM,
                "inquiry": dict(INQUIRY),
                "concepts": ["validity"],
                "rubric": [{"id": "e1", "accepts": [E1]}, {"id": "e2", "accepts": [E2]}],
                "concealed": [CONCEALED],
                "misconceptions": [{"id": "m1", "trigger": M1}],
            }
        ],
        "held_out": [{"claim_ref": dict(HELD_OUT_REF), "concealed": [HELD_OUT]}],
        "params": dict(PARAMS),
        "fallbacks": _fallbacks(),
        "audience": audience,
        "jurisdiction": None,
        "sources": [{"inquiry_id": "I1", "version": 1, "content_hash": _sha("demo-inquiry-I1-v1")}],
    }


def demo_plan(audience: str = "adult") -> SessionPlan:
    return decode_plan(raw_plan(audience))
