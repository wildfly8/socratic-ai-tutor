"""Hypothesis strategies for the platform's evidence: hostile values in telemetry (PLT-P1), and the learners of the isolation world (PLT-P2).
Synthetic data only: every word, name, number and address below is invented, and the essays' passages are written for the tests.

A *canary* is what stands for a learner's data (or for text that must never leave): it carries a marker no structural text holds (`ZQ0007`)
and has the shape of what a person says or types, so it can be searched for in everything that leaves. The shapes are English, accented Latin,
Greek letters, the symbols of logic and mathematics, text in other scripts, an email address, a phone number, a street address, a display
name, a one-word answer, and passages of an essay and of an inquiry (the owner's content, which is plain text by nature: PLT-P1 A6). A canary
has spaces, uppercase or digits after its capitals, so it is never shaped like a generated id or a code name: telemetry's ids and names come
from the system's generators and from code (assumption A5 of the invariant), and a person's words do not.
"""

from __future__ import annotations

import enum
from typing import Any

from hypothesis import strategies as st

from socratic_ai_tutor.shared.learnerdata import Frame, GuardianContact, Interests, Nickname, RedactedText, Transcript

ENGLISH = ("I want to eat a brave apple", "dinosaurs and how they became birds", "can you ask me the next question please")
ACCENTED_LATIN = ("Voilà un café crème, très déçu, señor Núñez", "Über naïve Ärger, façade, Łódź, Škoda, œuvre, ångström")
GREEK = ("Φιλοσοφία εὐδαιμονία αβγ δεζ", "θεώρημα Δελτα π σ Ω")
LOGIC_AND_MATH = (
    "∀x (P(x) → Q(x)) ∧ ¬∃y R(y) ⊢ ∴ ⊥",
    "x ∈ ℝ, ε > 0, ∑ 1/2ⁿ = 1, √2 ∉ ℚ, A ⊆ B ⇔ A ∩ B = A",
)
OTHER_SCRIPTS = (
    "Привет, я люблю математику",  # Cyrillic
    "我喜欢数学和哲学",  # Han
    "أحب الفلسفة والرياضيات",  # Arabic, right to left
    "मुझे दर्शन पसंद है",  # Devanagari
    "אני אוהב לחשוב",  # Hebrew, right to left
)
PERSONAL = (
    "parent@example.test", "ada.merrow@example.test", "+1 415 555 0134", "(415) 555-0134", "12 Oak Street apartment 304, Springfield",
    "my name is Quill Merrow", "call me Quill", "I go to Maple Grove School",
)
ESSAY_PASSAGES = (
    "The claim that every rule needs a further rule to say how it applies leads to a regress, and the regress stops only where people simply act.",
    'Suppose a promise is made in a hurry and kept at a cost: "I said I would, so I will" is a reason, though it names no benefit.',
    "If P implies Q and Q implies R, then P implies R; yet the pupil asked why the chain should be trusted at all.\nThat question is the real subject.",
    "Zeno's runner covers half the road, then half of what remains (1/2 + 1/4 + 1/8 + ... = 1), and the paradox dissolves only when the sum is a limit.",
)
INQUIRY_PASSAGES = (
    'Inquiry: when is a definition a discovery and when is it a decision? Consider the word "triangle" before and after the angles are measured.',
    "Inquiry 7: a ship has every plank replaced over the years. Is it the same ship? State what you would count as evidence either way.",
    "Question for the pupil: if all swans seen so far are white, what would it take to doubt that the next one is?\n\tWrite your reasons.",
)
PASSAGES = ESSAY_PASSAGES + INQUIRY_PASSAGES
SHAPES = ENGLISH + ACCENTED_LATIN + GREEK + LOGIC_AND_MATH + OTHER_SCRIPTS + PERSONAL + PASSAGES + ("dinosaurs", "brave", "x")
ONE_WORDS = ("apple", "Brave", "Φιλοσοφία", "философия", "∀x", "dinosaurs")
MARKER_LENGTH = 6  # `ZQ0007`


def canary(n: int, shape: str) -> str:
    """A person's words with a marker: `ZQ0007 I want to eat a brave apple`. The marker's capital letters keep it from being an id or a name."""
    return f"ZQ{n:04d} {shape}"


canary_numbers = st.integers(0, 9999)
shapes = st.sampled_from(SHAPES)
passages = st.sampled_from(PASSAGES)
canaries = st.builds(canary, canary_numbers, shapes)
passage_canaries = st.builds(canary, canary_numbers, passages)
one_word_canaries = st.builds(lambda n, w: f"ZQ{n:04d}{w}", canary_numbers, st.sampled_from(ONE_WORDS))


class Node(enum.Enum):
    UNDERSTAND = "understand"
    GUARD_IN = "guard_in"
    DECIDE_MOVE = "decide_move"
    REALIZE = "realize"
    GUARD_OUT = "guard_out"
    COMMIT_MOVE = "commit_move"


class Outcome(enum.Enum):
    OK = "ok"
    FALLBACK = "fallback"
    REFUSED = "refused"


def learner_value(text: str) -> Any:
    """A learner-data object holding `text`, of every kind the kernel has."""
    return [Transcript(text), RedactedText(text), Nickname(text[:40] or "x"), GuardianContact(text[:200] or "x"), Interests((text,)), Frame(text.encode())]


learner_values = canaries.flatmap(lambda text: st.sampled_from(learner_value(text)))

# keys: the registry's, and the ones a careless caller would reach for
KNOWN_KEYS = (
    "session_id", "learner_id", "route", "topic", "node", "outcome", "attempt", "count", "score", "ok", "latency_ms", "model", "failure",
    "scaffold_level", "inquiry_id",
)
CARELESS_KEYS = (
    "transcript", "text", "utterance", "nickname", "display_name", "prompt", "completion", "message", "body", "interests", "contact", "email",
    "phone", "address", "essay", "passage", "inquiry", "language", "locale",
)
keys = st.sampled_from(KNOWN_KEYS + CARELESS_KEYS)

hostile_values = st.one_of(
    canaries, one_word_canaries, passage_canaries, learner_values, st.binary(max_size=8), st.none(), st.integers(-5, 10**6), st.floats(allow_nan=True),
    st.lists(canaries, max_size=2), st.dictionaries(st.text(max_size=3), canaries, max_size=2), st.sampled_from(list(Node)), st.booleans(),
)
hostile_fields = st.dictionaries(keys, hostile_values, max_size=6)

# what a vendor's library sets on its own spans, metrics and logs: its own keys, and a canary in them or in a log body
VENDOR_KEYS = ("http.url", "http.request.body", "gen_ai.prompt", "gen_ai.completion", "db.statement", "llm.input", "error.message", "exception.message",
               "user", "text", "node", "session_id")
VENDOR_NAMES = ("HTTP POST", "SELECT progress.evidence", "anthropic.messages", "httpx.request")


def _vendor(signal: str, name: str, attributes: dict[str, Any], body: str | None) -> dict[str, Any]:
    return {"signal": signal, "name": name, "attributes": attributes, "body": body if signal == "logs" else None}  # only a log has a body


vendor_records = st.builds(
    _vendor,
    st.sampled_from(["traces", "metrics", "logs"]),
    st.sampled_from(VENDOR_NAMES),
    st.dictionaries(st.sampled_from(VENDOR_KEYS), st.one_of(canaries, st.integers(), st.booleans()), max_size=5),
    st.one_of(st.none(), canaries, st.sampled_from(["startup.check_passed", "a log line"])),
)

SAFE_ENV = ("PATH", "HOME", "LANG", "ANTHROPIC_API_KEY", "SOCRATIC_AI_TUTOR_DATABASE_URL", "HTTPX_LOG_LEVEL", "ANTHROPIC_LOG", "LANGSMITH_TRACING",
            "LANGCHAIN_TRACING_V2", "LANGSMITH_API_KEY", "OTEL_SERVICE_NAME")
env_values = st.sampled_from(["", "0", "false", "1", "true", "TRUE", "yes", "on", "debug", "info", "warning", "error", "trace", "x", "sk-test-not-a-secret"])
environments = st.fixed_dictionaries(
    {"SOCRATIC_AI_TUTOR_ENV": st.sampled_from(["development", "test", "staging", "pilot", "", "prod"])},
    optional={name: env_values for name in SAFE_ENV},
)

exception_makers = st.sampled_from([
    lambda text: ValueError(f"the learner said {text}"), lambda text: KeyError(text), lambda text: RuntimeError(text, text),
    lambda text: ConnectionError(f"could not send {text!r}"), lambda text: ExceptionGroup("several", [ValueError(text)]),
    lambda text: UnicodeError(text), lambda text: ValueError(f"cannot read the passage: {text}"),
    lambda text: LookupError(f"no concept named {text!r} in {text}"),
])
