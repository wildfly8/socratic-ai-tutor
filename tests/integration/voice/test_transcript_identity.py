"""VOX-I2 integration: the gateway and the tutoring service in process, with dropped acknowledgements and a second
connection taking the session over (GS-RES-04, GS-RES-07)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.voice.domain.connection import Mode
from tests.fakes_voice import FakeTutoring, frame
from tests.integration.voice.harness import make_rig
from tests.support import run


async def learner_says(rig, number: int = 1) -> None:
    await rig.runner.on_audio_frame(frame(number))
    await rig.runner.on_end_of_speech()


@pytest.mark.invariant("VOX-I2", "integration")
def test_dropped_acks_cause_retries_but_tutoring_records_one_response_per_utterance() -> None:
    async def scenario() -> None:
        tutoring = FakeTutoring(drop_acks=2)
        rig = await make_rig("conn-1", tutoring=tutoring, words=("brave", "brain"))
        await learner_says(rig)  # delivery 1: applied, acknowledgement lost
        await tutoring.flush_acks()
        await rig.runner.retry_deliveries()  # delivery 2: the same id, acknowledgement lost
        await tutoring.flush_acks()
        await rig.runner.retry_deliveries()  # delivery 3: acknowledged
        await tutoring.flush_acks()
        await rig.runner.retry_deliveries()  # nothing left to deliver
        assert [i for i, _ in tutoring.deliveries] == ["conn-1-utt-1"] * 3
        assert len(tutoring.responses) == 1

        await learner_says(rig, 2)  # a second answer gets its own id
        await tutoring.flush_acks()
        assert [i for i, _ in tutoring.deliveries][3:] == ["conn-1-utt-2"]
        assert sorted(tutoring.responses) == ["conn-1-utt-1", "conn-1-utt-2"]
        assert {epoch for _, epoch in tutoring.deliveries} == {rig.epoch}
        assert tutoring.rejected_stale == 0

    run(scenario())


@pytest.mark.invariant("VOX-I2", "integration")
def test_a_second_connection_fences_the_first_which_then_delivers_nothing() -> None:
    async def scenario() -> None:
        tutoring = FakeTutoring(drop_acks=1)
        first = await make_rig("conn-1", tutoring=tutoring, words=("brave", "late"))
        await learner_says(first)  # applied once; its acknowledgement is lost, so it stays pending
        assert first.runner.connection.pending

        second = await make_rig("conn-2", tutoring=tutoring, words=("brave",))  # the lesson resumes on another tablet
        await tutoring.fence_older()  # the tutoring service fences connections with a smaller epoch
        assert first.tablet.closed == ["fenced"] and first.runner.connection.mode is Mode.CLOSED
        assert second.tablet.closed == [] and second.runner.connection.mode is Mode.LISTENING

        deliveries_before = len(tutoring.deliveries)
        await first.runner.retry_deliveries()  # nothing: the fenced connection is silent
        await learner_says(first, 5)  # a late recognition on the old tablet is not delivered either
        assert len(tutoring.deliveries) == deliveries_before
        assert tutoring.rejected_stale == 0

        await learner_says(second)
        assert tutoring.deliveries[-1] == ("conn-2-utt-1", second.epoch) and second.epoch > first.epoch
        assert sorted(tutoring.responses) == ["conn-1-utt-1", "conn-2-utt-1"]

    run(scenario())
