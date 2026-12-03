"""Independent oracles for VOX-I1 and VOX-I2: the predicates of invariants.md written from the spec, not from the code."""

from __future__ import annotations

from socratic_ai_tutor.voice.domain.connection import (
    Mode,
    SendTranscript,
    StartSynthesis,
    StopSynthesis,
    VoiceConnection,
)
from socratic_ai_tutor.voice.domain.speech import VerifiedSpeech

# --- VOX-I1 ----------------------------------------------------------------------------------------------------------


def i1_s1(c: VoiceConnection) -> bool:
    """mode = Speaking ⇔ tts ≠ ⊥"""
    return (c.mode is Mode.SPEAKING) == (c.tts is not None)


def i1_s2(c: VoiceConnection) -> bool:
    """forwarding ⇔ tts = ⊥ ∧ mode ∈ {Listening, Thinking}"""
    return c.forwarding == (c.tts is None and c.mode in (Mode.LISTENING, Mode.THINKING))


def i1_s3(c: VoiceConnection) -> bool:
    """speechQueue holds only verified messages"""
    return all(isinstance(m, VerifiedSpeech) for m in c.speech_queue)


def i1_p(c: VoiceConnection) -> bool:
    """(b) captured audio is forwarded only while no stream plays; (c) a stream plays only verified speech.
    (a), at most one stream, is structural: `tts` holds one value; the trace oracle counts started streams."""
    return not (c.forwarding and c.tts is not None) and (c.tts is None or isinstance(c.tts, VerifiedSpeech))


def j1(c: VoiceConnection) -> bool:
    return i1_p(c) and i1_s1(c) and i1_s2(c) and i1_s3(c)


def check_i1_step(old: VoiceConnection, new: VoiceConnection, effects: tuple, command: tuple) -> None:
    """What one input may do to the streams, whatever the state it started from."""
    starts = [e for e in effects if isinstance(e, StartSynthesis)]
    stops = [e for e in effects if isinstance(e, StopSynthesis)]
    assert len(starts) <= 1, "two streams started by one input"
    finished_naturally = (
        command[0] in ("tts_done", "tts_done_current") and old.tts is not None
        and (command[0] == "tts_done_current" or command[1] == old.tts.event_id)
    )
    if starts:
        speech = starts[0].speech
        assert isinstance(speech, VerifiedSpeech) and not speech.event_id.startswith("forged-"), "unverified speech played"
        assert new.tts is speech and new.forwarding is False
        assert old.tts is None or finished_naturally, "a stream started over a playing one"
    if old.tts is not None and new.tts is not old.tts:
        assert finished_naturally or any(s.event_id == old.tts.event_id for s in stops), "a stream vanished unstopped"
    if new.tts is not None and new.tts is not old.tts:
        assert starts and starts[0].speech is new.tts, "a stream is recorded that was never started"
    for queued in new.speech_queue:
        assert not queued.event_id.startswith("forged-"), "unverified speech queued"


# --- VOX-I2 ----------------------------------------------------------------------------------------------------------


def i2_s1(c: VoiceConnection) -> bool:
    """pending entries carry ids assigned at finalization: unique and finalized"""
    ids = [p.utterance_id for p in c.pending]
    return len(ids) == len(set(ids)) and set(ids) <= c.finalized


def i2_s2(c: VoiceConnection) -> bool:
    """fenced ⇒ mode = Closed"""
    return (not c.fenced) or c.mode is Mode.CLOSED


def i2_p(c: VoiceConnection) -> bool:
    """(c) delivered ids ⊆ finalized, each delivery made with the connection's own epoch"""
    return all(i in c.finalized and e == c.epoch for i, e in c.delivered)


def j2(c: VoiceConnection) -> bool:
    return i2_p(c) and i2_s1(c) and i2_s2(c)


def check_i2_step(old: VoiceConnection, new: VoiceConnection, effects: tuple, command: tuple) -> None:
    """(a), (b) and (d) are properties of a transition: ids, epochs and the closed door."""
    sends = [e for e in effects if isinstance(e, SendTranscript)]
    if old.mode is Mode.CLOSED or old.fenced or new.mode is Mode.CLOSED:
        assert not sends, "a transcript was delivered by a closed or fenced connection"
    assert len(sends) <= 1
    for send in sends:
        entry = next((p for p in old.pending if p.utterance_id == send.utterance_id), None)
        assert entry is not None, "a delivery that is not a pending entry"
        assert entry is old.pending[0], "deliveries are in order"
        assert send.transcript is entry.transcript, "the delivered text is not the finalized text"
        assert send.epoch == new.epoch == old.epoch and send.epoch is not None, "a delivery with another epoch"
    assert new.finalized >= old.finalized, "an id was un-assigned"
    assert new.finalized - old.finalized <= ({command[2]} if command[0] == "finalize" else set()), "an id assigned outside finalization"
    if command[0] == "finalize" and command[2] in old.finalized:
        assert new.finalized == old.finalized and new.pending == old.pending, "a duplicate id was assigned again"
    assert old.epoch is None or new.epoch == old.epoch, "the connection's epoch changed"
