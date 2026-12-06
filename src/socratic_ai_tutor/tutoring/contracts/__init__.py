"""What the tutoring context offers other contexts: the only module other contexts may import from it (constitution, Dependency Rules).

The published language of the session's events, version 2 (`events`; specs/001-tutoring contracts/session-events.md): the schema names,
the outbox topics, the encoder and the total decoder (no upcaster: version 1 is withdrawn, TUT-D38), the routing of an event to its
topic and the `tutoring.safety` row with its audience. The ports of `contracts/ports.md` are part of the application layer's build.
"""

from .events import (
    MALFORMED,
    MISSING_ACTIVE_TIME,
    TOPIC_EVIDENCE,
    TOPIC_LIFECYCLE,
    TOPIC_SAFETY,
    UNKNOWN_TYPE,
    Encoded,
    Undecodable,
    decode_event,
    decode_plan,
    encode_event,
    encode_plan,
    safety_row,
    topic_of,
)

__all__ = [
    "MALFORMED",
    "MISSING_ACTIVE_TIME",
    "TOPIC_EVIDENCE",
    "TOPIC_LIFECYCLE",
    "TOPIC_SAFETY",
    "UNKNOWN_TYPE",
    "Encoded",
    "Undecodable",
    "decode_event",
    "decode_plan",
    "encode_event",
    "encode_plan",
    "safety_row",
    "topic_of",
]
