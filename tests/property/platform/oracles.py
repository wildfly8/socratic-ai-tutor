"""Independent oracles for PLT-P1 and PLT-P2: the predicates of `specs/009-platform/invariants.md` written from its text, not from the code.

PLT-P1: no span attribute, log field, log message or metric label that reaches the backend contains a canary (a child's, a guardian's or
the tutor's words). `S1` every exported attribute is an id, a name, a label, a number or a flag under a registered key; `S3` the
collector forwards only allow-listed keys and drops log bodies of unknown shape; `S4` a production process holds no payload-capturing
integration. The collector is simulated from its own configuration: what it does with a record is read from the processors the pipeline
lists, not from what the platform meant.

PLT-P2: no value of one child's data appears in another child's prompt, utterance, record or cache read, or in a view served to a guardian
who is not that child's.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

SAFE_TEXT = re.compile(r"[A-Za-z0-9_.:;<>-]{0,2000}")  # ids, names, labels and the frames of an error: no space, no non-ASCII
EVENT_BODY = re.compile(r"[a-z]+([.][a-z_]+)+")
TRUTHY = {"1", "true", "t", "yes", "y", "on"}


def leaked(text: str, canaries: Iterable[str]) -> list[str]:
    return [canary for canary in canaries if canary in text]


# --- PLT-P1 ------------------------------------------------------------------------------------------------------------------


def s1_holds(form: Mapping[str, Any], allowed_keys: set[str]) -> bool:
    """Every attribute of an exported record is under a registered key, and is a number, a flag or a short plain text."""
    for key, value in form["attributes"].items():
        if key not in allowed_keys:
            return False
        if isinstance(value, bool | int | float):
            continue
        if not (isinstance(value, str) and SAFE_TEXT.fullmatch(value)):
            return False
    return True


def forward(config: Mapping[str, Any], signal: str, record: Mapping[str, Any]) -> dict[str, Any]:
    """What the collector hands on for one record of `signal`, read from its configuration: the redaction processor keeps only its allowed
    keys when `allow_all_keys` is false, and the log-body transform replaces a body that is not an event code."""
    steps = config["service"]["pipelines"][signal]["processors"]
    attributes = dict(record["attributes"])
    body = record.get("body")
    if "redaction" in steps:
        redaction = config["processors"]["redaction"]
        if redaction.get("allow_all_keys") is False:
            allowed = set(redaction["allowed_keys"])
            attributes = {key: value for key, value in attributes.items() if key in allowed}
    if signal == "logs" and "transform/log_body" in steps:
        body = body if isinstance(body, str) and EVENT_BODY.fullmatch(body) else "dropped"
    return {**record, "attributes": attributes, "body": body}


def s3_holds(config: Mapping[str, Any], expected_keys: set[str]) -> bool:
    """Every pipeline lists the redaction processor, which allows only the registry's keys under our prefix and not all keys; the logs'
    bodies are transformed."""
    try:
        redaction = config["processors"]["redaction"]
        pipelines = config["service"]["pipelines"]
        if redaction["allow_all_keys"] is not False or not set(redaction["allowed_keys"]) <= expected_keys or not redaction["allowed_keys"]:
            return False
        if not all("redaction" in pipelines[name]["processors"] for name in ("traces", "metrics", "logs")):
            return False
        return "transform/log_body" in pipelines["logs"]["processors"] and "transform/log_body" in config["processors"]
    except (KeyError, TypeError):
        return False


def production_must_stop(environ: Mapping[str, str]) -> bool:
    """A staging or pilot process must not start with LangSmith tracing on, or with an SDK logging requests and responses (PLT-P1 S4)."""
    on = lambda name: environ.get(name, "").strip().lower() in TRUTHY  # noqa: E731
    return (
        on("LANGSMITH_TRACING") or on("LANGCHAIN_TRACING_V2")
        or environ.get("ANTHROPIC_LOG", "").strip().lower() in {"debug", "info"}
        or environ.get("HTTPX_LOG_LEVEL", "").strip().lower() in {"debug", "trace"}
    )


def text_of(*parts: object) -> str:
    return json.dumps(parts, ensure_ascii=False, default=str)


# --- PLT-P2 ------------------------------------------------------------------------------------------------------------------


def foreign(owner_of: Mapping[str, str], audience: str, text: str) -> list[str]:
    """The canaries of children other than `audience` that `text` holds."""
    return [canary for canary, owner in owner_of.items() if owner != audience and canary in text]


def foreign_to_guardian(owner_of: Mapping[str, str], children_of_guardian: Iterable[str], text: str) -> list[str]:
    own = set(children_of_guardian)
    return [canary for canary, owner in owner_of.items() if owner not in own and canary in text]
