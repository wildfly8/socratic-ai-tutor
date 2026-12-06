"""Independent oracles for VOX-I1 and VOX-I2: the predicates of invariants.md written from the spec, not from the code.

A contribution of the learner is a spoken answer (`finalize`), a typed message (`typed`) or a control (`control`, Stop). The last two
are barge-ins first (VOX-D24): accepted while the tutor speaks, they stop the stream and drop the queue before they are finalized.
"""

from __future__ import annotations

from socratic_ai_tutor.voice.domain.connection import (
    Mode,
    PendingTranscript,
    SendTranscript,
    StartSynthesis,
    StopSynthesis,
    VoiceConnection,
)
from socratic_ai_tutor.voice.domain.speech import VerifiedSpeech

CONTRIBUTIONS = ("finalize", "typed", "control")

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
    if command[0] in ("typed", "control"):
        accepted = command[2] not in old.finalized and old.mode not in (Mode.CONNECTING, Mode.CLOSED)
        if not accepted:
            assert new == old and not stops, "a refused contribution stopped or changed something"
        else:
            # a barge-in first: no stream, audio flowing; if the tutor was speaking, the stop is the first thing that happens and
            # the messages waiting their turn are dropped
            assert new.tts is None and new.forwarding is True, "a typed message or Stop left the tutor speaking"
            assert new.mode is Mode.THINKING
            if old.tts is not None:
                assert effects[0] == StopSynthesis(old.tts.event_id), "the stream was not the first thing stopped"
                assert new.speech_queue == (), "what the tutor had queued was spoken after the learner interrupted"
            assert [s.event_id for s in stops] == ([old.tts.event_id] if old.tts is not None else [])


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
    contribution = command[0] in CONTRIBUTIONS
    assert new.finalized - old.finalized <= ({command[2]} if contribution else set()), "an id assigned outside finalization"
    if contribution and command[2] in old.finalized:
        assert new.finalized == old.finalized and new.pending == old.pending, "a duplicate id was assigned again"
    if contribution and new.finalized != old.finalized:  # accepted: kept for delivery, last, exactly as it came, under the id it was given
        assert new.pending == (*old.pending, PendingTranscript(command[2], command[1])), "a contribution was altered or reordered"
    assert old.epoch is None or new.epoch == old.epoch, "the connection's epoch changed"


# --- the learner's utterance: when it is open (VOX-D14, VOX-D23) -----------------------------------------------------------


class UtteranceWatch:
    """Whether a learner's utterance is open, from the chunks, the button and the window chosen alone: written from the text of
    VOX-D14 and VOX-D23 and not from `Endpointer`, so that the two can disagree.

    An utterance opens after `start_ms` of consecutive speech (or when the hold-to-talk button goes down), and closes at the decision: when
    the silence since the last speech reaches the window (unless the button is held), when the button is released, or at the cap. The
    window an utterance obeys is the one in force when it opened: a choice made meanwhile is for the next.
    """

    def __init__(self, *, start_ms: int = 120, window_ms: int = 2000, cap_ms: int = 60_000) -> None:
        self.start_ms, self.window_ms, self.cap_ms = start_ms, window_ms, cap_ms
        self.chosen_ms = window_ms  # the window of the next utterance
        self.open = False
        self.opened_now = False  # this call opened it
        self.decided_now = False  # this call was the decision
        self._speech_run = 0
        self._length = 0
        self._since_speech = 0
        self._held = False

    def _begin(self, length: int, *, held: bool) -> None:
        self.open, self.opened_now = True, True
        self.window_ms = self.chosen_ms
        self._length, self._since_speech, self._speech_run, self._held = length, 0, 0, held

    def _decide(self) -> None:
        self.open, self.decided_now, self._held = False, True, False
        self._speech_run = 0

    def chunk(self, ms: int, speech: bool) -> None:
        self.opened_now = self.decided_now = False
        if not self.open:
            self._speech_run = self._speech_run + ms if speech else 0
            if self._speech_run >= self.start_ms:
                self._begin(self._speech_run, held=False)
            return
        self._length += ms
        self._since_speech = 0 if speech else self._since_speech + ms
        if (not self._held and self._since_speech >= self.window_ms) or self._length >= self.cap_ms:
            self._decide()

    def button(self, down: bool) -> None:
        self.opened_now = self.decided_now = False
        if down and not self._held:
            if self.open:
                self._held = True
            else:
                self._begin(0, held=True)
        elif not down and self._held:
            self._decide()

    def choose(self, window_ms: int) -> None:
        self.chosen_ms = window_ms
        if not self.open:
            self.window_ms = window_ms
