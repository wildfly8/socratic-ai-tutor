"""VOX-I2: stable transcript identity and fencing at the edge (006-voice invariants.md)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from arkacademy.voice.domain.connection import (
    CloseConnection,
    Mode,
    Refused,
    SendState,
    SendTranscript,
    Transcript,
    VoiceConnection,
)
from tests.property.voice.oracles import check_i2_step, i2_p, i2_s1, i2_s2, j2
from tests.property.voice.strategies import (
    EPOCHS,
    UTTERANCE_IDS,
    apply,
    commands,
    forged_messages,
    j2_states,
    message,
    transcripts,
    valid_messages,
)

# --- pt-init ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I2", "pt-init")
@given(st.text(min_size=1, max_size=12), st.text(min_size=1, max_size=12))
def test_the_initial_state_satisfies_j2(connection_id: str, session_id: str) -> None:
    connection = VoiceConnection(connection_id, session_id)
    assert j2(connection)
    assert connection.finalized == frozenset() and connection.delivered == frozenset() and connection.pending == ()
    assert connection.fenced is False and connection.epoch is None


# --- pt-step ---------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I2", "pt-step")
@given(j2_states(), commands)
def test_every_input_preserves_j2(state: VoiceConnection, command: tuple) -> None:
    assert j2(state)
    new, effects = apply(state, command)
    assert j2(new), (state, command, new)
    check_i2_step(state, new, effects, command)


@pytest.mark.invariant("VOX-I2", "pt-step")
@given(j2_states(), st.lists(commands, min_size=1, max_size=6))
def test_a_burst_of_inputs_preserves_j2(state: VoiceConnection, burst: list[tuple]) -> None:
    for command in burst:
        old = state
        state, effects = apply(state, command)
        assert j2(state)
        check_i2_step(old, state, effects, command)


@pytest.mark.invariant("VOX-I2", "pt-step")
@given(j2_states(), st.integers(0, 8))
def test_a_fenced_connection_never_delivers_again(state: VoiceConnection, epoch: int) -> None:
    fenced, _ = state.fence(epoch)
    if not fenced.fenced:
        return  # the fence concerned older epochs
    assert fenced.mode is Mode.CLOSED
    for command in (("deliver",), ("opened", 99), ("finalize", Transcript("brave", (("brave", 0.9),), 0.9, ("en",), 0.0), "utt-99")):
        again, effects = apply(fenced, command)
        assert not any(isinstance(e, SendTranscript) for e in effects)
        assert again.fenced and again.mode is Mode.CLOSED


# --- pt-trace --------------------------------------------------------------------------------------------------------


class TranscriptIdentityTrace(RuleBasedStateMachine):
    """Random runs from Init with lost, duplicated and late acknowledgements, retries and fences."""

    def __init__(self) -> None:
        super().__init__()
        self.connection = VoiceConnection("conn-synthetic", "session-synthetic")
        self.assigned: dict[str, Transcript] = {}  # ghost: the id and text given at finalization
        self.pinned_epoch: int | None = None  # ghost: the epoch of the connection's first `opened`
        self.closed_by_fence = False
        self.sends: list[SendTranscript] = []
        self.counter = 0

    def _run(self, command: tuple) -> None:
        old = self.connection
        self.connection, effects = apply(old, command)
        check_i2_step(old, self.connection, effects, command)
        if command[0] == "finalize" and self.connection.finalized - old.finalized:
            self.assigned[command[2]] = command[1]
        if command[0] == "opened" and old.epoch is None and self.connection.epoch is not None:
            self.pinned_epoch = command[1]
        if self.connection.fenced:
            self.closed_by_fence = True
        for effect in effects:
            if isinstance(effect, SendTranscript):
                assert not self.closed_by_fence, "delivery after a fence"
                assert effect.utterance_id in self.assigned and self.assigned[effect.utterance_id] is effect.transcript
                assert effect.epoch == self.pinned_epoch
                self.sends.append(effect)

    @rule(epoch=EPOCHS)
    def open(self, epoch: int) -> None:
        self._run(("opened", epoch))

    @rule(transcript=transcripts)
    def child_answers(self, transcript) -> None:
        self.counter += 1
        self._run(("finalize", transcript, f"utt-{self.counter}"))

    @rule(transcript=transcripts, utterance_id=UTTERANCE_IDS)
    def answer_with_a_reused_id(self, transcript, utterance_id: str) -> None:
        self._run(("finalize", transcript, utterance_id))

    @rule()
    def deliver_or_retry(self) -> None:
        self._run(("deliver",))

    @precondition(lambda self: self.connection.pending)
    @rule()
    def ack_the_head(self) -> None:
        self._run(("ack", self.connection.pending[0].utterance_id))

    @rule(utterance_id=UTTERANCE_IDS)
    def ack_any(self, utterance_id: str) -> None:
        self._run(("ack", utterance_id))

    @rule(msg=valid_messages)
    def tutor_speaks(self, msg) -> None:
        self._run(("speak", msg))

    @rule()
    def stream_ends(self) -> None:
        self._run(("tts_done_current",))

    @rule(epoch=st.integers(0, 8))
    def fence(self, epoch: int) -> None:
        self._run(("fence", epoch))

    @rule()
    def disconnect(self) -> None:
        self._run(("disconnect", "ended"))

    @invariant()
    def j2_holds(self) -> None:
        assert j2(self.connection)

    @invariant()
    def ids_are_unique_and_deliveries_are_finalized(self) -> None:
        assert len(self.connection.finalized) == len(self.assigned)
        assert {i for i, _ in self.connection.delivered} <= set(self.assigned)
        assert {e for _, e in self.connection.delivered} <= ({self.pinned_epoch} if self.pinned_epoch is not None else set())

    @invariant()
    def a_retry_repeats_the_id_of_the_original(self) -> None:
        by_id: dict[str, SendTranscript] = {}
        for send in self.sends:
            first = by_id.setdefault(send.utterance_id, send)
            assert send.transcript is first.transcript and send.epoch == first.epoch


TestTranscriptIdentityTrace = TranscriptIdentityTrace.TestCase
TestTranscriptIdentityTrace.pytestmark = [pytest.mark.invariant("VOX-I2", "pt-trace")]


# --- unit ------------------------------------------------------------------------------------------------------------

ANSWER = Transcript("brave", (("brave", 0.91), ("brain", 0.42)), 0.91, ("en",), 12.5)


def opened(epoch: int = 3) -> VoiceConnection:
    connection, _ = VoiceConnection("conn-1", "session-1").opened(epoch)
    return connection


@pytest.mark.invariant("VOX-I2", "unit")
def test_a_lost_ack_leads_to_a_retry_with_the_same_id_and_epoch() -> None:
    connection, effects = opened().finalize(ANSWER, "utt-1")
    assert effects == (SendState("thinking"),)
    connection, first = connection.deliver()
    connection, retry = connection.deliver()  # the acknowledgement never came
    connection, third = connection.deliver()
    assert first == retry == third == (SendTranscript("utt-1", 3, ANSWER),)
    assert connection.delivered == frozenset({("utt-1", 3)})


@pytest.mark.invariant("VOX-I2", "unit")
def test_an_ack_stops_the_retries_and_the_next_answer_follows_in_order() -> None:
    connection, _ = opened().finalize(ANSWER, "utt-1")
    connection, _ = connection.finalize(ANSWER, "utt-2")
    connection, sent = connection.deliver()
    assert sent[0].utterance_id == "utt-1"
    connection, _ = connection.ack("utt-1")
    connection, sent = connection.deliver()
    assert sent[0].utterance_id == "utt-2"
    connection, _ = connection.ack("utt-2")
    assert connection.deliver()[1] == ()


@pytest.mark.invariant("VOX-I2", "unit")
def test_an_id_is_assigned_once_a_duplicate_is_refused() -> None:
    connection, _ = opened().finalize(ANSWER, "utt-1")
    again, effects = connection.finalize(ANSWER, "utt-1")
    assert again == connection and [type(e) for e in effects] == [Refused]


@pytest.mark.invariant("VOX-I2", "unit")
def test_an_id_is_not_reused_after_its_ack() -> None:
    connection, _ = opened().finalize(ANSWER, "utt-1")
    connection, _ = connection.ack("utt-1")
    again, effects = connection.finalize(ANSWER, "utt-1")
    assert again == connection and [type(e) for e in effects] == [Refused]


@pytest.mark.invariant("VOX-I2", "unit")
def test_the_epoch_is_pinned_at_the_first_opened() -> None:
    connection, _ = opened(3).finalize(ANSWER, "utt-1")
    connection, _ = connection.opened(9)  # another connection's handshake must not move this one's epoch
    assert connection.epoch == 3
    assert connection.deliver()[1] == (SendTranscript("utt-1", 3, ANSWER),)


@pytest.mark.invariant("VOX-I2", "unit")
def test_nothing_is_delivered_before_the_connection_has_an_epoch() -> None:
    connection, _ = VoiceConnection("conn-1", "session-1").finalize(ANSWER, "utt-1")
    assert connection.pending == ()  # recognition does not run before the connection is opened


@pytest.mark.invariant("VOX-I2", "unit")
def test_a_fence_by_a_newer_epoch_closes_and_stops_every_delivery() -> None:
    connection, _ = opened(3).finalize(ANSWER, "utt-1")
    connection, effects = connection.fence(4)
    assert effects == (CloseConnection("fenced"),)
    assert connection.fenced and connection.mode is Mode.CLOSED
    assert connection.deliver() == (connection, ())


@pytest.mark.invariant("VOX-I2", "unit")
@pytest.mark.parametrize("epoch", [3, 2, 0])
def test_a_fence_that_concerns_older_epochs_leaves_this_connection_alone(epoch: int) -> None:
    connection = opened(3)
    assert connection.fence(epoch) == (connection, ())


@pytest.mark.invariant("VOX-I2", "unit")
def test_a_fence_before_the_connection_has_an_epoch_closes_it() -> None:
    connection, effects = VoiceConnection("conn-1", "session-1").fence(1)
    assert connection.fenced and effects == (CloseConnection("fenced"),)


@pytest.mark.invariant("VOX-I2", "unit")
def test_answers_that_arrive_while_the_tutor_speaks_are_kept_not_dropped() -> None:
    connection, _ = opened().speak(message(1, "Hello!", "Allow"))
    connection, effects = connection.finalize(ANSWER, "utt-1")
    assert effects == () and connection.mode is Mode.SPEAKING
    assert [p.utterance_id for p in connection.pending] == ["utt-1"]


@pytest.mark.invariant("VOX-I2", "unit")
@pytest.mark.parametrize("bad", [-1, True, 1.5, "3", None])
def test_a_malformed_epoch_is_rejected(bad: object) -> None:
    with pytest.raises(ValueError):
        VoiceConnection("conn-1", "session-1").opened(bad)  # type: ignore[arg-type]


@pytest.mark.invariant("VOX-I2", "unit")
@pytest.mark.parametrize("bad", ["", "  ", None, 7])
def test_a_malformed_utterance_id_is_rejected(bad: object) -> None:
    with pytest.raises(ValueError):
        opened().finalize(ANSWER, bad)  # type: ignore[arg-type]


@pytest.mark.invariant("VOX-I2", "unit")
@pytest.mark.parametrize(
    "build",
    [
        lambda: Transcript("", (("a", 0.5),), 0.5, ("en",), 0.0),
        lambda: Transcript("a", (("a", 1.5),), 0.5, ("en",), 0.0),
        lambda: Transcript("a", (("a", 0.5),), float("nan"), ("en",), 0.0),
        lambda: Transcript("a", (), 0.5, ("en",), 0.0),
        lambda: Transcript("a", (("a", 0.5),), 0.5, ("en",), -1.0),
    ],
    ids=["empty-text", "confidence-above-one", "nan-confidence", "no-hypotheses", "negative-time"],
)
def test_a_malformed_transcript_cannot_be_built(build) -> None:
    with pytest.raises(ValueError):
        build()
