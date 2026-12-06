"""The tutor never fills a pause (006-voice T102; VOX-D23, VOX-I1; FR-VOX-2, SC-VOX-7).

Whatever the tutoring service sends and whenever it sends it, nothing is spoken (no stream starts, no audio is sent to the learner's
screen) from the moment the learner's utterance opens to the decision that closes it: the words wait. The moment is judged by
`UtteranceWatch` of `oracles.py`, written from the spec's text and kept outside the gateway, over scripted audio (a tone for speech, zeros for
quiet) with the hold-to-talk button, a window chosen on the way and messages from the tutoring service at arbitrary points.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.voice.application.gateway import GatewayConfig
from socratic_ai_tutor.voice.domain.endpointer import EndpointerConfig
from tests.fakes_voice import FakeSynthesizer
from tests.integration.voice.gateway_rig import LoopbackTutoring, make_rig, press_stop, quiet, tone, type_text
from tests.property.voice.oracles import UtteranceWatch
from tests.support import run

FRAME_MS = 20
START_MS = 120
WINDOW_MS = 800  # the shortest window: scripts stay short
LINES = ("What would count as a counterexample?", "Why does that follow?", "Say more about your second premise.")

steps = st.one_of(
    st.tuples(st.just("speech"), st.integers(1, 20)),  # frames of speech
    st.tuples(st.just("silence"), st.integers(1, 60)),  # frames of quiet: up to 1200 ms, longer than the window
    st.tuples(st.just("speak"), st.integers(0, 2)),  # the tutoring service sends a line
    st.tuples(st.just("down")),
    st.tuples(st.just("up")),
    st.tuples(st.just("choose"), st.sampled_from([800, 1200, 2000])),
    st.tuples(st.just("type")),  # a typed message
    st.tuples(st.just("stop")),
    st.tuples(st.just("pause")),  # let the tasks that were started run
)


async def play(script: list[tuple], *, words: tuple[str, ...], failures: int) -> None:
    config = GatewayConfig(
        endpointer=EndpointerConfig(start_ms=START_MS, barge_in_start_ms=START_MS, end_silence_ms=WINDOW_MS),
        retry_interval_s=30.0,
        open_timeout_s=0.5,
    )
    rig = make_rig(words=words, synthesizer=FakeSynthesizer(chunks=30, chunk_delay_s=0.001), tutoring=LoopbackTutoring(), config=config)
    rig.recognizer.fail = failures  # the first recognitions fail: those decisions finalize nothing, and the held words are spoken
    connection, socket = await rig.open_tablet()
    watch = UtteranceWatch(start_ms=START_MS, window_ms=WINDOW_MS)
    baseline: tuple[int, int] | None = None  # (streams started, audio chunks sent) when the utterance opened
    event = 0

    def observed() -> tuple[int, int]:
        return socket.states().count("speaking"), len(socket.audio)

    try:
        for step in script:
            kind = step[0]
            if kind in ("speech", "silence"):
                for _ in range(step[1]):
                    await connection.on_binary(tone(FRAME_MS) if kind == "speech" else quiet(FRAME_MS))
                    watch.chunk(FRAME_MS, kind == "speech")
                    if watch.opened_now:
                        await asyncio.sleep(0)
                        baseline = observed()  # the barge-in has stopped whatever played
                    elif watch.open:
                        assert observed() == baseline, "the tutor spoke between the learner's last word and the decision"
            elif kind in ("down", "up"):
                await connection.on_text(json.dumps({"type": "talk_button", "state": kind}))
                watch.button(kind == "down")
                if watch.opened_now:
                    await asyncio.sleep(0)
                    baseline = observed()
            elif kind == "choose":
                connection.set_end_silence_ms(step[1])
                watch.choose(step[1])
            elif kind == "speak":
                event += 1
                await rig.tutoring.speak("session-1", LINES[step[1]], event=f"e-{event}")
            elif kind == "type":
                await type_text(connection, "I think it does not follow.")
            elif kind == "stop":
                await press_stop(connection)
            else:
                await asyncio.sleep(0.003)
            await asyncio.sleep(0)
            if watch.open and not watch.opened_now:
                assert observed() == baseline, "the tutor spoke while the learner's utterance was open"
    finally:
        await connection.on_close()


@pytest.mark.invariant("VOX-I1", "integration")
@settings(max_examples=60)
@given(st.lists(steps, min_size=1, max_size=30), st.integers(0, 2))
def test_nothing_is_spoken_between_the_last_word_and_the_decision(script: list[tuple], failures: int) -> None:
    run(play(script, words=("brave",) * 40, failures=failures))
