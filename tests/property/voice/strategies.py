"""Generators for `VoiceConnection` evidence (006-voice T010, VOX-I1 and VOX-I2).

`j1_states` and `j2_states` draw states that satisfy the strengthened invariant J of VOX-I1 and VOX-I2 and nothing else:
every other field is arbitrary, reachable or not, which is what makes the `pt-step` check an inductiveness check and not
a replay of reachable runs. The oracles that decide whether a state satisfies J live in `oracles.py`, written
independently of the implementation.
"""

from __future__ import annotations

import hashlib

from hypothesis import strategies as st

from socratic_ai_tutor.voice.domain.connection import Mode, PendingTranscript, Transcript, VoiceConnection
from socratic_ai_tutor.voice.domain.speech import SpeakMessage, VerifiedSpeech

ENGLISH_LINES = ("Brave!", "Can you say brave?", "Great job!", "Let's try again.", "Hello!", "Who tries even when scared?")
KOREAN_LINES = ("잘했어요!", "다시 해볼까요?")
UTTERANCE_IDS = st.integers(0, 12).map(lambda n: f"utt-{n}")
EVENT_NUMBERS = st.integers(0, 30)
EPOCHS = st.integers(0, 6)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def message(number: int, text: str, kind: str, *, forged: bool = False) -> SpeakMessage:
    """A `speak` message. A forged one carries a hash of other text; its event id says so, so oracles can tell."""
    return SpeakMessage(
        session_id="session-synthetic",
        event_id=f"{'forged' if forged else 'event'}-{number}",
        text=text,
        text_hash=sha256_hex(text + "?" if forged else text),
        policy_version="policy-synthetic",
        kind=kind,
    )


valid_messages = st.one_of(
    st.builds(message, EVENT_NUMBERS, st.sampled_from(ENGLISH_LINES), st.sampled_from(["Allow", "Preapproved"])),
    st.builds(message, EVENT_NUMBERS, st.sampled_from(KOREAN_LINES), st.just("Preapproved")),
)
forged_messages = st.one_of(
    st.builds(message, EVENT_NUMBERS, st.sampled_from(ENGLISH_LINES), st.sampled_from(["Allow", "Preapproved"]),
              forged=st.just(True)),
    # a correct hash but generated Korean text (the rule of VOX-D12), a blocked verdict, and blank text
    st.builds(message, EVENT_NUMBERS, st.sampled_from(KOREAN_LINES), st.just("Allow")).map(
        lambda m: SpeakMessage(m.session_id, "forged-" + m.event_id, m.text, m.text_hash, m.policy_version, m.kind)),
    st.builds(message, EVENT_NUMBERS, st.sampled_from(ENGLISH_LINES), st.just("Block")).map(
        lambda m: SpeakMessage(m.session_id, "forged-" + m.event_id, m.text, m.text_hash, m.policy_version, m.kind)),
)
verified_speeches = valid_messages.map(VerifiedSpeech.verify)

transcripts = st.builds(
    Transcript,
    text=st.sampled_from(["Brave!", "brave", "용감한, brave!", "I don't know"]),
    hypotheses=st.lists(
        st.tuples(st.sampled_from(["Brave!", "Brain.", "Grave."]), st.floats(0.0, 1.0)), min_size=1, max_size=3
    ).map(tuple),
    asr_confidence=st.floats(0.0, 1.0),
    languages=st.sampled_from([("en",), ("en", "ko")]),
    at=st.floats(0.0, 1e6),
)

# --- commands ------------------------------------------------------------------------------------------------------

commands = st.one_of(
    st.tuples(st.just("opened"), EPOCHS),
    st.tuples(st.just("vad_start")),
    st.tuples(st.just("finalize"), transcripts, UTTERANCE_IDS),
    st.tuples(st.just("deliver")),
    st.tuples(st.just("ack"), UTTERANCE_IDS),
    st.tuples(st.just("speak"), valid_messages),
    st.tuples(st.just("speak"), forged_messages),
    st.tuples(st.just("tts_done_current")),
    st.tuples(st.just("tts_done"), EVENT_NUMBERS.map(lambda n: f"event-{n}")),  # a stale or unknown stream
    st.tuples(st.just("fence"), st.integers(0, 8)),
    st.tuples(st.just("disconnect"), st.sampled_from(["ended", "error"])),
)


def apply(connection: VoiceConnection, command: tuple) -> tuple[VoiceConnection, tuple]:
    name, *arguments = command
    if name == "tts_done_current":
        name, arguments = "tts_done", [connection.tts.event_id if connection.tts else "event-none"]
    return getattr(connection, name)(*arguments)


# --- states satisfying J1 (VOX-I1) or J2 (VOX-I2) ------------------------------------------------------------------


@st.composite
def _i1_fields_satisfying_j1(draw) -> dict:
    tts = draw(st.none() | verified_speeches)
    mode = Mode.SPEAKING if tts is not None else draw(
        st.sampled_from([Mode.CONNECTING, Mode.LISTENING, Mode.THINKING, Mode.CLOSED])
    )
    return {
        "mode": mode,
        "tts": tts,
        "speech_queue": tuple(draw(st.lists(verified_speeches, max_size=3))),
        "forwarding": tts is None and mode in (Mode.LISTENING, Mode.THINKING),
    }


@st.composite
def _i1_fields_arbitrary(draw) -> dict:
    """VOX-I1 fields with no constraint at all: the implementation must not trust them to be consistent."""
    return {
        "mode": draw(st.sampled_from(list(Mode))),
        "tts": draw(st.none() | verified_speeches),
        "speech_queue": tuple(draw(st.lists(verified_speeches, max_size=3))),
        "forwarding": draw(st.booleans()),
    }


@st.composite
def _i2_fields_arbitrary(draw) -> dict:
    ids = draw(st.lists(UTTERANCE_IDS, unique=True, max_size=5))
    pending = draw(st.lists(st.sampled_from(ids), max_size=3, unique=True)) if ids else []
    epoch = draw(st.none() | EPOCHS)
    return {
        "epoch": epoch,
        "pending": tuple(PendingTranscript(i, draw(transcripts)) for i in pending),
        "finalized": frozenset(draw(st.lists(UTTERANCE_IDS, max_size=5))),  # unrelated to pending: no constraint
        "delivered": frozenset(draw(st.lists(st.tuples(UTTERANCE_IDS, EPOCHS), max_size=3))),
        "fenced": draw(st.booleans()),
    }


@st.composite
def _i2_fields_satisfying_j2(draw) -> dict:
    epoch = draw(st.none() | EPOCHS)
    finalized = draw(st.lists(UTTERANCE_IDS, unique=True, max_size=6))
    pending_ids = draw(st.lists(st.sampled_from(finalized), unique=True, max_size=3)) if finalized else []
    delivered = (
        frozenset((i, epoch) for i in draw(st.lists(st.sampled_from(finalized), unique=True, max_size=4)))
        if finalized and epoch is not None else frozenset()
    )
    return {
        "epoch": epoch,
        "pending": tuple(PendingTranscript(i, draw(transcripts)) for i in pending_ids),
        "finalized": frozenset(finalized),
        "delivered": delivered,
        "fenced": False,  # a fenced connection is closed (S2); `closed_and_fenced` below adds that case
    }


@st.composite
def j1_states(draw) -> VoiceConnection:
    return VoiceConnection("conn-synthetic", "session-synthetic", **draw(_i1_fields_satisfying_j1()),
                           **draw(_i2_fields_arbitrary()))


@st.composite
def j2_states(draw) -> VoiceConnection:
    fields = draw(_i2_fields_satisfying_j2())
    i1 = draw(_i1_fields_arbitrary())
    if draw(st.booleans()):  # fenced, hence closed (S2)
        fields["fenced"] = True
        i1["mode"] = Mode.CLOSED
    return VoiceConnection("conn-synthetic", "session-synthetic", **fields, **i1)
