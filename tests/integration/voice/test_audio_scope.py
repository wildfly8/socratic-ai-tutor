"""VOX-I3 integration: a scope revocation racing audio writes, and the runner's own use of the audio store."""

from __future__ import annotations

import threading

import pytest

from socratic_ai_tutor.voice.adapters.audio_store import audio_store_for
from socratic_ai_tutor.voice.application.ports import AudioNotPermitted
from socratic_ai_tutor.voice.domain.audio import AudioSegment
from tests.fakes_voice import FakeGate, FakeObjectStore, frame
from tests.integration.voice.harness import make_rig
from tests.support import run


@pytest.mark.invariant("VOX-I3", "integration")
def test_a_revocation_racing_audio_writes_leaves_no_write_after_its_commit() -> None:
    gate = FakeGate({"core", "audio"})
    objects = FakeObjectStore(gate)
    store = audio_store_for(gate, objects, granted_at_connect=True)
    started, written_after_revoke = threading.Event(), []

    def writer() -> None:
        for index in range(400):
            started.set()
            try:
                store.write(AudioSegment("session-synthetic", "conn-synthetic", index, b"\x00\x00", float(index)))
            except AudioNotPermitted:
                continue

    thread = threading.Thread(target=writer)
    thread.start()
    started.wait()
    gate.change(revoke="audio")  # takes the gate's exclusive lock: a write either commits before it or sees it
    committed_at_revoke = len(objects.puts)
    thread.join()
    written_after_revoke = objects.puts[committed_at_revoke:]
    assert written_after_revoke == [], "audio was written after the revocation committed"
    assert all(put.granted and put.in_transaction for put in objects.puts)


@pytest.mark.invariant("VOX-I3", "integration")
def test_the_runner_stores_an_utterance_only_while_the_scope_is_granted() -> None:
    async def scenario() -> None:
        gate = FakeGate({"core", "audio"})
        rig = await make_rig(gate=gate, words=("brave", "brain", "grave"))
        for number in (1, 2):
            await rig.runner.on_audio_frame(frame(number))
            await rig.runner.on_end_of_speech()
            if number == 1:
                gate.change(revoke="audio")  # the guardian turns audio off between the two answers
        assert len(rig.objects.puts) == 1 and rig.objects.puts[0].granted

        transactions = gate.transactions
        await rig.runner.on_audio_frame(frame(3))
        await rig.runner.on_end_of_speech()
        assert len(rig.objects.puts) == 1
        assert gate.transactions == transactions, "the runner kept asking the gate after the store was refused"
        assert rig.runner.audio_stopped is True  # the refusal ended the writing for this connection

    run(scenario())
