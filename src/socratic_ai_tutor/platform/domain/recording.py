"""A recorded model call, and its file form (specs/009-platform FR-PLT-5, T012: record and replay for the pipeline tier of the golden
scenarios, `007` EVL-P2).

A recording is keyed by the hash of the request (`model.request_hash`) and holds the result of the call: the model's text and the
numbers of a reply, or the kind of a failure. It holds **no prompt**: the request is not stored, only its hash, so a recording of a
scenario with a synthetic learner contains what the model said and nothing of what it was asked. Recordings are made only in development
and in CI with synthetic data; the gateway refuses to record in staging or the pilot (`application.model_gateway.RecordingModel`).

Pure: no files here; `adapters/model_recordings.py` reads and writes them.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .model import FailureKind, ModelFailure, ModelReply, Usage

__all__ = ["FORMAT", "Recording", "recording_from_dict", "recording_to_dict"]

FORMAT = "socratic_ai_tutor.model-recording/1"
_HASH = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Recording:
    request_hash: str
    route: str
    result: ModelReply | ModelFailure


def recording_to_dict(recording: Recording) -> dict[str, Any]:
    result = recording.result
    if isinstance(result, ModelReply):
        body: dict[str, Any] = {
            "kind": "reply", "text": result.text, "model": result.model, "stop_reason": result.stop_reason,
            "config_hash": result.config_hash, "fallback_used": result.fallback_used, "inference_geo": result.inference_geo,
            "usage": {
                "input_tokens": result.usage.input_tokens, "output_tokens": result.usage.output_tokens,
                "cache_read_tokens": result.usage.cache_read_tokens, "cache_write_tokens": result.usage.cache_write_tokens,
            },
        }
    else:
        body = {
            "kind": "failure", "failure": result.kind.value, "config_hash": result.config_hash, "http_status": result.http_status,
            "retry_after_s": result.retry_after_s, "error_type": result.error_type,
        }
    return {"format": FORMAT, "request_hash": recording.request_hash, "route": recording.route, "result": body}


def recording_from_dict(data: object) -> Recording:
    """The recording a file holds; `ValueError` when it is not one (the message never quotes the file)."""
    try:
        if not isinstance(data, Mapping) or data.get("format") != FORMAT:
            raise ValueError
        digest, route, result = data["request_hash"], data["route"], data["result"]
        if not (isinstance(digest, str) and _HASH.fullmatch(digest) and isinstance(route, str) and isinstance(result, Mapping)):
            raise ValueError
        if result["kind"] == "reply":
            usage = result["usage"]
            reply = ModelReply(
                result["text"], result["model"],
                Usage(usage["input_tokens"], usage["output_tokens"], usage["cache_read_tokens"], usage["cache_write_tokens"]),
                result["stop_reason"], route, result["config_hash"], result["fallback_used"], result["inference_geo"],
            )
            if not (isinstance(reply.text, str) and isinstance(reply.stop_reason, str) and isinstance(reply.config_hash, str)
                    and isinstance(reply.fallback_used, bool) and (reply.inference_geo is None or isinstance(reply.inference_geo, str))):
                raise ValueError
            return Recording(digest, route, reply)
        if result["kind"] == "failure":
            failure = ModelFailure(FailureKind(result["failure"]), route, result["config_hash"], result["http_status"],
                                   result["retry_after_s"], result["error_type"])
            if not (isinstance(failure.config_hash, str) and (failure.http_status is None or type(failure.http_status) is int)
                    and (failure.retry_after_s is None or isinstance(failure.retry_after_s, int | float))):
                raise ValueError
            return Recording(digest, route, failure)
        raise ValueError
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("not a model recording") from error
