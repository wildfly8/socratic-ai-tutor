"""Independent oracles for PLT-P1 and PLT-P2: the predicates of `specs/009-platform/invariants.md` written from its text, not from the code.

PLT-P1: no span attribute, log field, log message or metric label that reaches the backend contains a canary (a learner's, a guardian's or
the tutor's words, a passage of an essay or of an inquiry, in any script), as written, as JSON escapes it, or in part. `S1` every exported
attribute is an id, a name, a label, a number or a flag under a registered key; `S3` the collector forwards only allow-listed keys and drops
log bodies of unknown shape; `S4` a production process holds no payload-capturing integration. The collector is simulated from its own
configuration: what it does with a record is read from the processors the pipeline lists, not from what the platform meant.

PLT-P2: no value of one learner's data appears in another learner's prompt, utterance, record or cache read, or in a view served to a
guardian whose scope does not hold that learner.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

SAFE_TEXT = re.compile(r"[A-Za-z0-9_.:;<>-]{0,2000}")  # the frames and the type of an error: no space, no non-ASCII
LOWER_TEXT = re.compile(r"[a-z0-9][a-z0-9_.:-]{0,99}")  # an id, a name or a label: lower case and nothing else, so no marker and no word of a person's
ERROR_KEYS = {"socratic.error.type", "socratic.error.frames", "socratic.error.node"}
EVENT_BODY = re.compile(r"[a-z]+([.][a-z_]+)+")
TRUTHY = {"1", "true", "t", "yes", "y", "on"}
MARKER_LENGTH = 6  # `ZQ0007`: the marker every canary starts with


def fragments(canary: str) -> list[str]:
    """What of a canary must not reach the backend: the whole, its marker (also lower-cased), the words after the marker and, for a long text,
    each half of it (a cut that keeps one end); each as written and as JSON would escape it (quotes, line breaks, non-ASCII)."""
    marker, words = canary[:MARKER_LENGTH], canary[MARKER_LENGTH:].strip()
    found = [canary, marker, marker.lower()]
    if words:
        found.append(words)
        if len(words) >= 24:
            middle = len(words) // 2
            found += [words[:middle].strip(), words[middle:].strip()]
    found += [json.dumps(item)[1:-1] for item in found]
    return [item for item in dict.fromkeys(found) if len(item) >= 4]


def leaked(text: str, canaries: Iterable[str]) -> list[str]:
    """The canaries that `text` holds, whole or in part (see `fragments`)."""
    return [canary for canary in canaries if any(piece in text for piece in fragments(canary))]


# --- PLT-P1 ------------------------------------------------------------------------------------------------------------------


def s1_holds(form: Mapping[str, Any], allowed_keys: set[str]) -> bool:
    """Every attribute of an exported record is under a registered key, and is a number, a flag or a short plain text: lower case for an id, a
    name or a label (a person's words, with their capitals and spaces, are none of these), and the ASCII frames and type of an error."""
    for key, value in form["attributes"].items():
        if key not in allowed_keys:
            return False
        if isinstance(value, bool | int | float):
            continue
        pattern = SAFE_TEXT if key in ERROR_KEYS else LOWER_TEXT
        if not (isinstance(value, str) and pattern.fullmatch(value)):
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
    """`parts` as JSON in both forms an exporter may write: text as it is, and with every non-ASCII character escaped. A leak shows in either."""
    return json.dumps(parts, ensure_ascii=False, default=str) + "\n" + json.dumps(parts, ensure_ascii=True, default=str)


# --- PLT-P2 ------------------------------------------------------------------------------------------------------------------


def foreign(owner_of: Mapping[str, str], audience: str, text: str) -> list[str]:
    """The canaries of learners other than `audience` that `text` holds: whole, or by the marker every canary starts with (a value that was cut
    short, as a prompt line is, or lower-cased, keeps it)."""
    upper = text.upper()
    return [canary for canary, owner in owner_of.items() if owner != audience and canary[:MARKER_LENGTH].upper() in upper]


def foreign_to_guardian(owner_of: Mapping[str, str], learners_of_guardian: Iterable[str], text: str) -> list[str]:
    """The canaries of learners who are not minors of the guardian (an adult, the guardian's own account, another household's minor) in `text`."""
    own = set(learners_of_guardian)
    upper = text.upper()
    return [canary for canary, owner in owner_of.items() if owner not in own and canary[:MARKER_LENGTH].upper() in upper]
