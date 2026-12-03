"""Hypothesis strategies for the platform's evidence: hostile values in telemetry (PLT-P1), and two households with siblings (PLT-P2).
Synthetic data only: every word, name and number below is invented.

A *canary* is what stands for a child's data: it carries a marker no structural text holds (`ZQ0007`) and has the shape of what a child
says (a sentence, Korean, a phone number, an address, a nickname, a one-word answer), so it can be searched for in everything that leaves.
It has spaces, uppercase or Hangul, so it is never shaped like a generated id or a code name: telemetry's ids and names come from the
system's generators and from code (assumption A5 of the invariant), and a child's words do not.
"""

from __future__ import annotations

import enum
from typing import Any

from hypothesis import strategies as st

from socratic_ai_tutor.shared.childdata import Frame, GuardianContact, Interests, Nickname, RedactedText, Transcript

SHAPES = (
    "I want to eat a brave apple",
    "사과를 먹었어요",
    "저는 용감해요 선생님",
    "010-1234-5678",
    "I live at 12 Oak Street apartment 304",
    "서울시 강남구 테헤란로 123",
    "my name is Minji",
    "dinosaurs",
    "brave",
    "parent@example.test",
)


def canary(n: int, shape: str) -> str:
    """A child's words with a marker: `ZQ0007 I want to eat a brave apple`. The marker's capital letter keeps it from being an id or a name."""
    return f"ZQ{n:04d} {shape}"


canary_numbers = st.integers(0, 9999)
shapes = st.sampled_from(SHAPES)
canaries = st.builds(canary, canary_numbers, shapes)
one_word_canaries = st.builds(lambda n, w: f"ZQ{n:04d}{w}", canary_numbers, st.sampled_from(["apple", "Brave", "사과", "dinosaurs"]))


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


def child_value(text: str) -> Any:
    """A child-data object holding `text`, of every kind the kernel has."""
    return [Transcript(text), RedactedText(text), Nickname(text[:40] or "x"), GuardianContact(text[:200] or "x"), Interests((text,)), Frame(text.encode())]


child_values = canaries.flatmap(lambda text: st.sampled_from(child_value(text)))

# keys: the registry's, and the ones a careless caller would reach for
KNOWN_KEYS = ("session_id", "learner_id", "route", "topic", "node", "outcome", "attempt", "count", "score", "ok", "latency_ms", "model", "failure")
CARELESS_KEYS = ("transcript", "text", "utterance", "nickname", "prompt", "completion", "message", "body", "interests", "contact")
keys = st.sampled_from(KNOWN_KEYS + CARELESS_KEYS)

hostile_values = st.one_of(
    canaries, one_word_canaries, child_values, st.binary(max_size=8), st.none(), st.integers(-5, 10**6), st.floats(allow_nan=True),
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
    lambda text: ValueError(f"the child said {text}"), lambda text: KeyError(text), lambda text: RuntimeError(text, text),
    lambda text: ConnectionError(f"could not send {text!r}"), lambda text: ExceptionGroup("several", [ValueError(text)]),
    lambda text: UnicodeError(text),
])
