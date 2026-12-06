"""The refusals of the platform's value types, with their exact messages and the edge of each limit (specs/009-platform FR-PLT-5, FR-PLT-10,
PLT-D15, PLT-D20). A message is what an operator reads when a route, a request or a policy is wrong, so each is pinned whole (`^...$`), and the
last value a limit accepts and the first it refuses are tried. Synthetic values only."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable
from typing import Any

import pytest

from socratic_ai_tutor.platform.domain.model import MAX_PROMPT_CHARS, MAX_TOKENS_LIMIT, ModelFailure, ModelRequest, PromptBlock, Usage
from socratic_ai_tutor.platform.domain.outbox import Dead, OutboxSource, Retry, RetryPolicy, decide, delay_after, outbox_ddl
from socratic_ai_tutor.platform.domain.routes import Route

HASH = "ab" * 32
OPUS = Route("tutoring.realize", "claude-opus-5-5", HASH, effort="low", max_tokens=300, timeout_s=3.0, connect_timeout_s=1.0, fallbacks=True)
HAIKU = Route("safety.classify", "claude-haiku-5-5", HASH, effort="low", thinking_off=True, max_tokens=200, timeout_s=0.8, connect_timeout_s=0.4)


def refused(make: Callable[[], object], message: str) -> None:
    with pytest.raises(ValueError, match="^" + re.escape(message) + "$"):
        make()


# --- a route ----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"name": "realize"}, "a route is a code name such as tutoring.realize"),
        ({"name": 5}, "a route is a code name such as tutoring.realize"),
        ({"name": "a." + "b" * 63}, "a route is a code name such as tutoring.realize"),  # 65 characters
        ({"model": "opus"}, "a model is a code name such as claude-opus-5-5"),
        ({"model": 5}, "a model is a code name such as claude-opus-5-5"),
        ({"entry_hash": "abc"}, "a route sends to one processor entry, named by its hash"),
        ({"entry_hash": 5}, "a route sends to one processor entry, named by its hash"),
        ({"effort": "ultra"}, "effort is low, medium, high, xhigh or max"),
        ({"thinking_off": True}, "this model cannot run without thinking: lower the effort instead"),
        ({"max_tokens": 0}, "max_tokens is a positive integer"),
        ({"max_tokens": 128_001}, "max_tokens is a positive integer"),
        ({"max_tokens": True}, "max_tokens is a positive integer"),
        ({"max_tokens": 1.5}, "max_tokens is a positive integer"),
        ({"timeout_s": 0}, "timeouts are positive and the connection's is no longer than the call's"),
        ({"timeout_s": 0.5}, "timeouts are positive and the connection's is no longer than the call's"),  # the connection's 1.0 is longer
        ({"connect_timeout_s": 0}, "timeouts are positive and the connection's is no longer than the call's"),
        ({"connect_timeout_s": -1.0}, "timeouts are positive and the connection's is no longer than the call's"),
        ({"inference_geo": "global"}, "inference runs in the US (PLT-D11): no other geography is configured"),
        ({"purpose": "marketing"}, "a purpose is one the consent scopes know"),
    ],
)
def test_a_route_that_breaks_a_rule_says_which(changes: dict[str, Any], message: str) -> None:
    refused(lambda: dataclasses.replace(OPUS, **changes), message)


def test_the_limits_a_route_accepts() -> None:
    assert dataclasses.replace(OPUS, name="a." + "b" * 62).name == "a." + "b" * 62  # 64 characters
    assert dataclasses.replace(OPUS, max_tokens=1).max_tokens == 1 and dataclasses.replace(OPUS, max_tokens=128_000).max_tokens == 128_000
    assert dataclasses.replace(OPUS, timeout_s=1.0, connect_timeout_s=1.0).timeout_s == 1.0  # the connection may take the whole call
    assert dataclasses.replace(OPUS, timeout_s=0.001, connect_timeout_s=0.001).connect_timeout_s == 0.001
    for effort in ("low", "medium", "high", "xhigh", "max"):
        assert dataclasses.replace(OPUS, effort=effort).effort == effort
    assert dataclasses.replace(OPUS, effort=None).effort is None


def test_thinking_goes_off_at_high_and_below_and_a_model_without_fallbacks_cannot_ask_for_them() -> None:
    for effort in (None, "low", "medium", "high"):
        assert dataclasses.replace(HAIKU, effort=effort).thinking_off
    refused(lambda: dataclasses.replace(HAIKU, effort="xhigh"), "thinking can be switched off only at effort high or below")
    refused(lambda: dataclasses.replace(HAIKU, effort="max"), "thinking can be switched off only at effort high or below")
    refused(lambda: dataclasses.replace(HAIKU, fallbacks=True), "this model has no server-side fallback")


# --- a request --------------------------------------------------------------------------------------------------------------------------


def request(**changes: Any) -> ModelRequest:
    fields: dict[str, Any] = {"route": "tutoring.realize", "system": "You are a gentle tutor.", "user": "The learner said: brave."}
    return ModelRequest(**{**fields, **changes})


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"route": "realize"}, "a route is a code name such as tutoring.realize"),
        ({"route": 5}, "a route is a code name such as tutoring.realize"),
        ({"route": "a." + "b" * 63}, "a route is a code name such as tutoring.realize"),  # 65 characters
        ({"system": 5}, "a system prompt is a text or a tuple of prompt blocks"),
        ({"system": ()}, "a system prompt is a text or a tuple of prompt blocks"),
        ({"system": ("text",)}, "a system prompt is a text or a tuple of prompt blocks"),
        ({"user": ""}, "the user turn is a non-empty text"),
        ({"user": "  "}, "the user turn is a non-empty text"),
        ({"user": 5}, "the user turn is a non-empty text"),
        ({"user": "x" * (MAX_PROMPT_CHARS + 1)}, "the user turn is a non-empty text"),
        ({"schema": [1]}, "a schema is a JSON object of at most 20000 characters"),
        ({"schema": {"x": "y" * 19_992}}, "a schema is a JSON object of at most 20000 characters"),  # 20001 characters of JSON
        ({"schema": {"x": float("nan")}}, "a schema is a JSON object"),
        ({"schema": {"x": object()}}, "a schema is a JSON object"),
        ({"max_tokens": 0}, "max_tokens is a positive integer"),
        ({"max_tokens": MAX_TOKENS_LIMIT + 1}, "max_tokens is a positive integer"),
        ({"max_tokens": True}, "max_tokens is a positive integer"),
        ({"max_tokens": 1.5}, "max_tokens is a positive integer"),
        ({"timeout_s": 0}, "a timeout is positive"),
        ({"timeout_s": -1}, "a timeout is positive"),
        ({"timeout_s": True}, "a timeout is positive"),
        ({"timeout_s": "3"}, "a timeout is positive"),
    ],
)
def test_a_request_that_makes_no_sense_says_which_rule_it_breaks(changes: dict[str, Any], message: str) -> None:
    refused(lambda: request(**changes), message)


def test_the_limits_a_request_accepts() -> None:
    assert len(request(route="a." + "b" * 62).route) == 64  # 64 characters
    assert request(user="x" * MAX_PROMPT_CHARS).user == "x" * MAX_PROMPT_CHARS
    assert request(schema={"x": "y" * 19_991}).schema is not None  # 20000 characters of JSON exactly
    assert request(max_tokens=1).max_tokens == 1 and request(max_tokens=MAX_TOKENS_LIMIT).max_tokens == MAX_TOKENS_LIMIT
    assert request(timeout_s=0.001).timeout_s == 0.001 and request(timeout_s=7).timeout_s == 7
    assert len(PromptBlock("x" * MAX_PROMPT_CHARS).text) == MAX_PROMPT_CHARS
    refused(lambda: PromptBlock("x" * (MAX_PROMPT_CHARS + 1)), "a prompt block is a non-empty text")


def test_a_cyclic_schema_is_not_a_json_object() -> None:
    cyclic: dict[str, Any] = {}
    cyclic["self"] = cyclic
    refused(lambda: request(schema=cyclic), "a schema is a JSON object")


def test_a_failure_and_a_usage_say_what_is_wrong_with_them() -> None:
    refused(lambda: Usage(-1), "token counts are non-negative integers")
    refused(lambda: Usage(output_tokens=True), "token counts are non-negative integers")
    assert Usage(0, 0, 0, 0).input_tokens == 0
    refused(lambda: ModelFailure("timeout", "tutoring.realize"), "a failure has a kind")  # type: ignore[arg-type]


# --- the retry policy and the outbox table --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"max_attempts": 0}, "max_attempts is a positive integer"),
        ({"max_attempts": True}, "max_attempts is a positive integer"),
        ({"base_delay_s": 0}, "delays are positive, grow by a factor of at least 1 and are capped at no less than the first"),
        ({"factor": 0.5}, "delays are positive, grow by a factor of at least 1 and are capped at no less than the first"),
        ({"max_delay_s": 1.0}, "delays are positive, grow by a factor of at least 1 and are capped at no less than the first"),
    ],
)
def test_a_retry_policy_that_makes_no_sense_says_which_rule_it_breaks(changes: dict[str, Any], message: str) -> None:
    refused(lambda: RetryPolicy(**changes), message)


def test_the_limits_a_retry_policy_accepts_and_how_its_delays_grow_and_stop_growing() -> None:
    assert RetryPolicy(max_attempts=1, base_delay_s=0.001, factor=1.0, max_delay_s=0.001).max_attempts == 1  # a flat delay, capped at the first
    policy = RetryPolicy(max_attempts=200, base_delay_s=1.0, factor=2.0, max_delay_s=1e30)
    assert [delay_after(policy, n) for n in (1, 2, 3, 11)] == [1.0, 2.0, 4.0, 1024.0]
    assert delay_after(policy, 65) == 2.0**64 == delay_after(policy, 200)  # the exponent stops at 64, and nothing overflows
    capped = RetryPolicy(max_attempts=10, base_delay_s=2.0, factor=2.0, max_delay_s=10.0)
    assert [delay_after(capped, n) for n in (1, 2, 3, 4)] == [2.0, 4.0, 8.0, 10.0]
    refused(lambda: delay_after(policy, 0), "attempts_made counts the attempt that just failed, from 1")


def test_a_handlers_own_delay_counts_only_when_it_is_longer_than_the_policys_and_never_beyond_the_cap() -> None:
    policy = RetryPolicy(max_attempts=5, base_delay_s=0.1, factor=2.0, max_delay_s=30.0)
    assert decide(policy, 1, requested_delay_s=0.5) == Retry(0.5)  # longer than the policy's 0.1, and not above 1
    assert decide(policy, 1, requested_delay_s=0.05) == Retry(0.1)  # shorter: the policy's
    assert decide(policy, 1, requested_delay_s=0) == Retry(0.1) and decide(policy, 1, requested_delay_s=-3.0) == Retry(0.1)
    assert decide(policy, 1, requested_delay_s=1000.0) == Retry(30.0)  # the cap
    assert decide(policy, 1) == Retry(0.1) and decide(policy, 4) == Retry(0.8)
    assert decide(policy, 5) == Dead() and decide(policy, 9) == Dead() and decide(policy, 1, permanent=True) == Dead()


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda: OutboxSource("outbox"), "an outbox table is schema.table in lower case"),
        (lambda: OutboxSource("Tutoring.Outbox"), "an outbox table is schema.table in lower case"),
        (lambda: OutboxSource(5), "an outbox table is schema.table in lower case"),  # type: ignore[arg-type]
        (lambda: OutboxSource("tutoring.outbox", id_column="Row Id"), "an outbox column is a lower-case word"),
        (lambda: OutboxSource("tutoring.outbox", done_column="done;"), "an outbox column is a lower-case word"),
        (lambda: OutboxSource("tutoring.outbox", created_column="when it was made"), "an outbox column is a lower-case word"),
        (lambda: OutboxSource("tutoring.outbox", topic_column="payload"), "the outbox columns are different columns"),
        (lambda: OutboxSource("tutoring.outbox", created_column="done_at"), "the outbox columns are different columns"),
    ],
)
def test_an_outbox_table_and_its_columns_are_checked_because_they_are_put_into_sql(make: Callable[[], object], message: str) -> None:
    refused(make, message)


def test_an_outbox_table_may_have_no_created_column() -> None:
    assert OutboxSource("legacy.events", id_column="event_id", done_column="published_at", created_column=None).created_column is None
    refused(lambda: outbox_ddl("Tutoring"), "a schema is a lower-case word")
