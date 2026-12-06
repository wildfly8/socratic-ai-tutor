"""The voice tier's gateway side, played by the loopback client through each transport (006-voice T108; GS-ASR-05, GS-ASR-06, GS-STOP-01 at T3).

A learner of synthetic audio (a tone is the voice; `007` brings the real synthetic voices) says things, pauses to think, makes noise, interrupts by
voice, by the button, by typing and by Stop, and the criteria are measured on what the gateway did, from outside, in the order it did it:
SC-VOX-7 (a pause shorter than the window never splits an answer and the tutor never speaks into it), SC-VOX-8 (an interruption stops the tutor's
stream before anything of the learner's reaches the tutoring service) and FR-VOX-8 (the gateway's stages of the latency budget). The measurements
are functions of `Run`, and the last tests show that each of them can fail.
"""

from __future__ import annotations

import pytest

from socratic_ai_tutor.voice.application.gateway import GatewayConfig
from socratic_ai_tutor.voice.domain.endpointer import DEFAULT_END_SILENCE_MS, EndpointerConfig
from tests.contract.voice.transport_harness import ADAPTERS, AdapterFactory, open_learner
from tests.fakes_voice import FakeSynthesizer
from tests.integration.voice.gateway_rig import tone
from tests.integration.voice.loopback import (
    Hold,
    LoopbackClient,
    LoopbackTutor,
    Noise,
    Pause,
    PressStop,
    Run,
    Say,
    Step,
    Type,
    WaitFor,
    script_from_text,
)
from tests.support import run as run_async

WINDOW_MS = DEFAULT_END_SILENCE_MS
LONG_LINE = "Let me set out the whole argument, step by step, from the beginning."


@pytest.fixture(params=sorted(ADAPTERS))
def make(request: pytest.FixtureRequest) -> AdapterFactory:
    return ADAPTERS[request.param]


LINES = ("What would count as a counterexample?", "Why does that follow?", "And what would change your mind?", "Say more about that.")


async def play(make: AdapterFactory, steps: list[Step], *, window_ms: int = WINDOW_MS, lines: tuple[str, ...] = LINES,
               synthesizer: FakeSynthesizer | None = None) -> Run:
    config = GatewayConfig(retry_interval_s=0.02, open_timeout_s=0.3, endpointer=EndpointerConfig(end_silence_ms=window_ms))
    adapter = make(config=config, synthesizer=synthesizer or FakeSynthesizer())
    learner = await open_learner(adapter)
    tutor = LoopbackTutor(adapter.rig.tutoring, "session-1", lines)
    client = LoopbackClient(learner, adapter.rig.tutoring, window_ms=window_ms, tutor=tutor)
    result = await client.play(steps)
    assert adapter.errors == []
    return result


ANSWER = Say(tone(600))


# --- a script from text ---------------------------------------------------------------------------------------------------------------


def test_a_text_with_pause_markers_becomes_speech_and_pauses_in_order() -> None:
    voice = lambda text: text.encode()  # noqa: E731 - a stand-in for 007's renderer
    assert script_from_text("I think it follows [pause 3s] from both premises.", voice) == [Say(b"I think it follows"), Pause(3000), Say(b"from both premises.")]
    assert script_from_text("[pause 0.5s]Well [pause 1.25s][pause 2s]", voice) == [Pause(500), Say(b"Well"), Pause(1250), Pause(2000)]
    assert script_from_text("No pause at all.", voice) == [Say(b"No pause at all.")]
    assert script_from_text("  ", voice) == []


# --- SC-VOX-7: thinking pauses ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("pause_ms", "answers"), [(500, 1), (1500, 1), (WINDOW_MS - 20, 1), (WINDOW_MS, 2), (2500, 2), (3000, 2)])
def test_a_pause_shorter_than_the_window_never_splits_an_answer_and_the_tutor_never_speaks_into_it(make: AdapterFactory, pause_ms: int, answers: int) -> None:
    async def scenario() -> None:
        result = await play(make, [ANSWER, Pause(pause_ms), ANSWER, Pause(WINDOW_MS + 100), WaitFor("speaking")])
        assert len(result.voice_answers()) == answers, f"{pause_ms} ms of silence inside an answer, with a window of {WINDOW_MS} ms"
        assert result.window_violations() == []
        assert all(WINDOW_MS <= gap <= WINDOW_MS + 60 for gap in result.decision_gaps_ms()), result.decision_gaps_ms()  # decided in the frame that completes the window
        assert len(result.tutor_starts()) >= 1

    run_async(scenario())


def test_a_three_second_pause_is_one_contribution_with_the_patient_window_and_two_with_the_default() -> None:
    async def scenario(make: AdapterFactory) -> None:
        patient = await play(make, [Say(tone(500)), Pause(3000), Say(tone(500)), Pause(4100), WaitFor("speaking")], window_ms=4000)
        assert len(patient.voice_answers()) == 1 and patient.window_violations() == []
        default = await play(make, [Say(tone(500)), Pause(3000), Say(tone(500)), Pause(2100), WaitFor("speaking")])
        assert len(default.voice_answers()) == 2 and default.window_violations() == []

    for make in ADAPTERS.values():
        run_async(scenario(make))


def test_a_hiss_in_the_pauses_is_silence_and_does_not_delay_the_decision(make: AdapterFactory) -> None:
    async def scenario() -> None:
        result = await play(make, [ANSWER, Noise(1000, level=200, seed=1), Noise(1200, level=200, seed=2), WaitFor("speaking")])
        assert len(result.voice_answers()) == 1 and result.window_violations() == []
        assert result.decision_gaps_ms()[0] <= WINDOW_MS + 60

    run_async(scenario())


def test_a_door_slam_in_a_pause_is_a_sound_and_the_window_runs_from_the_end_of_it(make: AdapterFactory) -> None:
    async def scenario() -> None:
        result = await play(make, [ANSWER, Pause(1000), Noise(100, level=9000), Pause(WINDOW_MS + 100), WaitFor("speaking")])
        assert len(result.voice_answers()) == 1 and result.window_violations() == []
        assert WINDOW_MS <= result.decision_gaps_ms()[0] <= WINDOW_MS + 60, "the gap is measured from the last sound, the slam"

    run_async(scenario())


def test_a_burst_of_noise_shorter_than_an_utterance_in_a_quiet_room_is_not_an_answer_and_the_tutor_stays_silent(make: AdapterFactory) -> None:
    async def scenario() -> None:
        result = await play(make, [Pause(500), Noise(100, level=9000), Pause(WINDOW_MS + 500)])
        assert result.voice_answers() == [] and result.tutor_starts() == [] and result.of("delivery") == []

    run_async(scenario())


# --- SC-VOX-8: interruptions ---------------------------------------------------------------------------------------------------------


INTERRUPTIONS = [
    pytest.param([Say(tone(400)), Pause(WINDOW_MS + 100)], "voice", id="voice"),
    pytest.param([Hold(tone(300))], "voice", id="button"),
    pytest.param([Type("Wait, I think that is wrong.")], "typed", id="typed"),
    pytest.param([PressStop()], "control", id="stop"),
]


@pytest.mark.parametrize(("interruption", "modality"), INTERRUPTIONS)
def test_an_interruption_stops_the_tutors_stream_before_anything_of_the_learners_reaches_the_tutoring_service(
    make: AdapterFactory, interruption: list[Step], modality: str
) -> None:
    async def scenario() -> None:
        synthesizer = FakeSynthesizer(chunks=200, chunk_delay_s=0.004, stop_delay_s=0.02)
        steps: list[Step] = [Type("Let us begin."), WaitFor("speaking", audio=10), *interruption, WaitFor("speaking")]  # the second `speaking` is the tutor's answer
        result = await play(make, steps, lines=(LONG_LINE, "Go on."), synthesizer=synthesizer)
        assert result.interruption_violations() == []
        assert [e.detail["modality"] for e in result.of("delivery")] == ["typed", modality]
        first_turn_audio = [e for e in result.events if e.kind == "tutor_audio" and e.seq < result.of("delivery")[1].seq]
        assert 0 < len(first_turn_audio) < 200, "the tutor's first line was not cut short, or never began"
        assert len(result.tutor_starts()) == 2 and result.window_violations() == []

    run_async(scenario())


def test_a_door_slam_while_the_tutor_speaks_is_an_echo_not_an_interruption(make: AdapterFactory) -> None:
    async def scenario() -> None:
        synthesizer = FakeSynthesizer(chunks=60, chunk_delay_s=0.004, stop_delay_s=0.0)
        result = await play(make, [Type("Let us begin."), WaitFor("speaking", audio=10), Noise(100, level=9000), WaitFor("listening")], lines=(LONG_LINE,), synthesizer=synthesizer)
        assert result.interruption_violations() == [] and [e.detail["modality"] for e in result.of("delivery")] == ["typed"]
        assert len([e for e in result.of("tutor_audio")]) == 60, "the tutor was stopped by a slam"

    run_async(scenario())


# --- FR-VOX-8: the gateway's stages ----------------------------------------------------------------------------------------------------


def test_the_gateways_stages_of_the_latency_budget_are_measured_from_the_decision_and_from_the_speak_message(make: AdapterFactory) -> None:
    async def scenario() -> None:
        result = await play(make, [ANSWER, Pause(WINDOW_MS + 100), WaitFor("speaking")])
        assert len(result.final_latencies_ms()) == 1 and len(result.first_audio_latencies_ms()) == 1, "a stage was not measured"
        assert Run.p50(result.final_latencies_ms()) <= 250, "the final transcript is later than 250 ms after the decision"
        assert Run.p50(result.first_audio_latencies_ms()) <= 200, "the first audio is later than 200 ms after the speak message"

    run_async(scenario())


# --- the measurements can fail --------------------------------------------------------------------------------------------------------


def delivery(modality: str = "voice", latency_s: float = 0.01) -> dict:
    return {"modality": modality, "latency_s": latency_s}


def test_the_window_check_finds_a_tutor_that_speaks_into_a_pause_and_excuses_what_is_not_one() -> None:
    result = Run(window_ms=2000)
    result.add("sound", 1000)
    result.add("state", 2500, "speaking")  # 1500 ms after the last sound
    assert result.window_violations() == ["the tutor spoke 1500 ms after the last sound, inside the 2000 ms window"]
    kept = Run(window_ms=2000)
    kept.add("sound", 1000)
    kept.add("state", 3000, "speaking")  # exactly the window: allowed
    assert kept.window_violations() == []
    typed_first = Run(window_ms=2000)
    typed_first.add("sound", 1000)
    typed_first.add("typed", 1500, "hello")
    typed_first.add("state", 1600, "speaking")  # a typed message is answered at once
    assert typed_first.window_violations() == []
    greeting = Run(window_ms=2000)
    greeting.add("state", 0, "speaking")  # a tutor that speaks first has no sound to wait for
    assert greeting.window_violations() == []
    released = Run(window_ms=2000)
    released.add("button", 0, "down")
    released.add("sound", 0)
    released.add("sound", 300)
    released.add("button", 300, "up")
    released.add("state", 300, "speaking")  # the release of the button is the decision: answered at once
    assert released.window_violations() == []
    held = Run(window_ms=2000)
    held.add("button", 0, "down")
    held.add("state", 100, "speaking")
    assert held.window_violations() == ["the tutor spoke while the talk button was held"]


def test_the_interruption_check_finds_a_delivery_in_the_tutors_open_turn_and_audio_after_the_stop() -> None:
    late_delivery = Run(window_ms=2000)
    late_delivery.add("state", 0, "speaking")
    late_delivery.add("tutor_audio", 0)
    late_delivery.add("delivery", 100, delivery("typed"))
    assert len(late_delivery.interruption_violations()) == 1 and "typed contribution" in late_delivery.interruption_violations()[0]
    leak = Run(window_ms=2000)
    leak.add("state", 0, "speaking")
    leak.add("state", 100, "thinking")
    leak.add("tutor_audio", 100)
    leak.add("delivery", 100, delivery("typed"))
    assert len(leak.interruption_violations()) == 1 and "after the learner was told" in leak.interruption_violations()[0]
    clean = Run(window_ms=2000)
    for kind, detail in (("state", "speaking"), ("tutor_audio", None), ("state", "thinking"), ("delivery", delivery("typed")), ("state", "speaking"), ("tutor_audio", None)):
        clean.add(kind, 0, detail)
    assert clean.interruption_violations() == []


def test_the_decision_gap_and_the_stage_latencies_are_read_from_the_events() -> None:
    result = Run(window_ms=2000)
    result.add("sound", 1000)
    result.add("sound", 1600)
    result.add("delivery", 3600, delivery(latency_s=0.004))
    result.add("delivery", 3700, delivery("typed", 0.0))
    result.add("speak_sent", 3600, "line", wall_s=10.0)
    result.add("tutor_audio", 3600, None, wall_s=10.05)
    assert result.decision_gaps_ms() == [2000] and [round(v, 3) for v in result.final_latencies_ms()] == [4.0] and len(result.voice_answers()) == 1
    assert [round(v) for v in result.first_audio_latencies_ms()] == [50]
    assert Run.p50([1.0, 3.0, 2.0]) == 2.0
