"""Generators for `VoiceConnection` evidence (006-voice T010, T104; VOX-I1 and VOX-I2).

`j1_states` and `j2_states` draw states that satisfy the strengthened invariant J of VOX-I1 and VOX-I2 and nothing else:
every other field is arbitrary, reachable or not, which is what makes the `pt-step` check an inductiveness check and not
a replay of reachable runs. The inputs are every command of the aggregate: a spoken contribution (`finalize`), a typed message
(`typed`) and a control (`control`, Stop), the tutor's `speak`, the end of a stream, the acknowledgement and the fence. The oracles
that decide whether a state satisfies J live in `oracles.py`, written independently of the implementation.
"""

from __future__ import annotations

import hashlib

from hypothesis import strategies as st

from socratic_ai_tutor.voice.domain.connection import Mode, PendingTranscript, Transcript, VoiceConnection
from socratic_ai_tutor.voice.domain.speech import SpeakMessage, VerifiedSpeech

TUTOR_LINES = (
    "What would count as a counterexample?",
    "Why does that follow from your first premise?",
    "Can you say more about what you mean by valid?",
    "Let me put the question another way.",
    "Welcome back.",
    "What would change your mind?",
)
SPOKEN_ANSWERS = ("The conclusion does not follow.", "I think the argument is valid", "because the second premise is false", "I don't know")
TYPED_ANSWERS = ("The conclusion does not follow.", "I think the argument is valid because both premises are true.", "Not sure.")
HEARD = ("The conclusion does not follow.", "The conclusion does not fall.", "The conclusion does follow.")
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


def _forged(m: SpeakMessage) -> SpeakMessage:
    """The same message under an id that says it must never be played: a verdict that is not speakable, or text that is not the text approved."""
    return SpeakMessage(m.session_id, "forged-" + m.event_id, m.text, m.text_hash, m.policy_version, m.kind)


valid_messages = st.builds(message, EVENT_NUMBERS, st.sampled_from(TUTOR_LINES), st.sampled_from(["Allow", "Preapproved"]))
forged_messages = st.one_of(
    st.builds(message, EVENT_NUMBERS, st.sampled_from(TUTOR_LINES), st.sampled_from(["Allow", "Preapproved"]), forged=st.just(True)),
    # a correct hash but a verdict that is not speakable, and blank text with a correct hash
    st.builds(message, EVENT_NUMBERS, st.sampled_from(TUTOR_LINES), st.sampled_from(["Block", "Escalate"])).map(_forged),
    st.builds(message, EVENT_NUMBERS, st.just("   "), st.just("Allow")).map(_forged),
)
verified_speeches = valid_messages.map(VerifiedSpeech.verify)

# What the learner gives the tutor: speech (with the recognizer's hypotheses and confidence), a typed message (typed or pasted: no
# recognition) and a control (Stop: no text). The three are contributions of one kind to the aggregate (VOX-D24).
transcripts = st.builds(
    Transcript,
    text=st.sampled_from(SPOKEN_ANSWERS),
    hypotheses=st.lists(st.tuples(st.sampled_from(HEARD), st.floats(0.0, 1.0)), min_size=1, max_size=3).map(tuple),
    asr_confidence=st.floats(0.0, 1.0),
    at=st.floats(0.0, 1e6),
)
typed_transcripts = st.builds(Transcript.typed, st.sampled_from(TYPED_ANSWERS), st.floats(0.0, 1e6), pasted=st.booleans())
control_transcripts = st.builds(Transcript.stop, st.floats(0.0, 1e6))
any_transcripts = st.one_of(transcripts, typed_transcripts, control_transcripts)

# --- commands ------------------------------------------------------------------------------------------------------

commands = st.one_of(
    st.tuples(st.just("opened"), EPOCHS),
    st.tuples(st.just("vad_start")),
    st.tuples(st.just("finalize"), transcripts, UTTERANCE_IDS),
    st.tuples(st.just("typed"), typed_transcripts, UTTERANCE_IDS),
    st.tuples(st.just("control"), control_transcripts, UTTERANCE_IDS),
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
        "pending": tuple(PendingTranscript(i, draw(any_transcripts)) for i in pending),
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
        "pending": tuple(PendingTranscript(i, draw(any_transcripts)) for i in pending_ids),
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
