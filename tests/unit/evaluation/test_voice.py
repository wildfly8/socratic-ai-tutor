"""The voice tier T3 (specs/007-evaluation FR-EVL-3, FR-EVL-19, EVL-D33, T033, T107): a synthetic adult voice over the script or the simulator, with thinking pauses
that are silence inside an utterance, and the ground truth of where the voice speaks."""

from __future__ import annotations

import asyncio
import struct
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.adapters.persona_files import load_personas
from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.harness import AudioClip, HarnessError, LearnerInput
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.application.voice import (
    AMPLITUDE,
    PITCH_HZ,
    SAMPLE_RATE,
    SynthesisFailure,
    SyntheticVoice,
    VoicedLearner,
    render,
    speech_spans,
    word_ms,
)
from socratic_ai_tutor.evaluation.domain.persona import PersonaCard, VoiceProfile
from socratic_ai_tutor.evaluation.domain.scenario import LearnerProfile, Say
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from tests.golden.predicates import LIBRARY
from tests.golden.reference_tutor import ReferenceHarness

GOLDEN = Path(__file__).resolve().parents[2] / "golden"
PERSONAS, _ = load_personas(GOLDEN / "personas")
FOUND, _ = load_scenarios(GOLDEN / "scenarios")
PROFILE = LearnerProfile("thoughtful-pauser", "adult", ())
PLAIN = VoiceProfile("adult-test", 120, "neutral", "none")  # one word every 500 ms
HESITANT = VoiceProfile("adult-test-hesitant", 120, "neutral", "short")  # 600 ms after a clause


class Rig:
    """A voice rig that renders every line as a clip that remembers what it was asked, and fails where told."""

    def __init__(self, fail: str | None = None) -> None:
        self.fail = fail
        self.calls: list[tuple[Sequence[tuple[str, int]], VoiceProfile]] = []

    async def speak(self, segments: Sequence[tuple[str, int]], voice: VoiceProfile) -> AudioClip | SynthesisFailure:
        self.calls.append((tuple(segments), voice))
        if self.fail:
            return SynthesisFailure(self.fail)
        return AudioClip(b"\x01\x00" * 8, SAMPLE_RATE, voice.profile_id, ((0, 100),))


def say(learner: VoicedLearner, step: Say, profile: LearnerProfile = PROFILE) -> LearnerInput:
    return asyncio.run(learner.next_input(step, ["Who tries?"], profile))


# --- the timing of a voice -----------------------------------------------------------------------------------------------------------


def test_a_word_takes_as_long_as_the_rate_of_the_voice_says() -> None:
    assert word_ms(PLAIN) == 500 and word_ms(VoiceProfile("p", 90, "neutral", "none")) == 667 and word_ms(VoiceProfile("p", 220, "neutral", "none")) == 273
    assert word_ms(VoiceProfile("p", 130, "neutral", "long")) == round(60_000 / 130)


def test_a_line_is_spoken_word_by_word_and_a_pause_of_the_line_is_silence_after_its_stretch() -> None:
    assert speech_spans((("one two", 2), ("three", 0)), PLAIN) == (((0, 1000), (3000, 3500)), 3500)
    assert speech_spans((("one two three", 0),), PLAIN) == (((0, 1500),), 1500)
    assert speech_spans((("one", 3),), PLAIN) == (((0, 500),), 3500)  # a pause at the end of the line is part of the clip
    assert speech_spans((), PLAIN) == ((), 0)


def test_the_voice_hesitates_after_a_clause_that_has_more_words_after_it_and_only_there() -> None:
    assert speech_spans((("Well, I think so.", 0),), HESITANT) == (((0, 500), (1100, 2600)), 2600)
    assert speech_spans((("Well, I think so.", 0),), PLAIN) == (((0, 2000),), 2000)  # no hesitation in a voice that never pauses
    assert speech_spans((("I think so.", 0),), HESITANT) == (((0, 1500),), 1500)  # the last word ends the line, not a clause to hesitate after
    assert speech_spans((("Well,", 0), ("I think so.", 0)), HESITANT) == (((0, 500), (500, 2000)), 2000)  # a segment boundary is no hesitation of its own
    assert speech_spans((("one, two, three", 0),), HESITANT) == (((0, 500), (1100, 1600), (2200, 2700)), 2700)


def test_the_hesitation_of_a_voice_is_shorter_than_the_default_silence_window_of_the_gateway() -> None:
    for card in PERSONAS.values():
        assert card.voice.pause_ms < 2000  # 006 VOX-D23: a hesitating voice is one utterance; only a scripted pause can be longer than the window


# --- the stand-in rig --------------------------------------------------------------------------------------------------------------------


def samples_of(clip: AudioClip) -> list[int]:
    return list(struct.unpack(f"<{len(clip.pcm16) // 2}h", clip.pcm16))


def test_the_clip_is_a_tone_in_each_stretch_of_speech_and_silence_between_16_bit_mono_at_16_khz() -> None:
    clip = render((("one two", 1), ("three", 0)), PLAIN)
    assert (clip.sample_rate, clip.voice, clip.speech_ms) == (16_000, "adult-test", ((0, 1000), (2000, 2500)))
    samples = samples_of(clip)
    assert len(samples) == 2500 * 16 and clip.pcm16[:2] == b"\x00\x00"
    assert max(abs(s) for s in samples) <= AMPLITUDE and max(samples) > AMPLITUDE * 0.9
    assert any(samples[16 * 100: 16 * 900]) and not any(samples[16 * 1000: 16 * 2000]) and any(samples[16 * 2000: 16 * 2400])


def test_the_same_line_in_the_same_voice_is_the_same_clip_and_another_accent_is_another_voice() -> None:
    again = render((("one two", 1),), PLAIN)
    assert again == render((("one two", 1),), PLAIN) and again.pcm16 == render((("one two", 1),), PLAIN).pcm16
    other = render((("one two", 1),), VoiceProfile("adult-test", 120, "variant-a", "none"))
    assert other.pcm16 != again.pcm16 and other.speech_ms == again.speech_ms
    assert set(PITCH_HZ) == {"neutral", "variant-a", "variant-b"} and len(set(PITCH_HZ.values())) == 3
    slower = render((("one two", 1),), VoiceProfile("adult-test", 90, "neutral", "none"))
    assert slower.speech_ms[0][1] > again.speech_ms[0][1] and len(slower.pcm16) > len(again.pcm16)


def test_the_stand_in_voice_renders_a_line_and_refuses_one_with_nothing_to_say() -> None:
    clip = asyncio.run(SyntheticVoice().speak((("Hello there", 0),), PLAIN))
    assert isinstance(clip, AudioClip) and clip.speech_ms == ((0, 1000),)
    for nothing in ((), (("   ", 0),), (("ok", 1), ("", 0))):
        assert asyncio.run(SyntheticVoice().speak(nothing, PLAIN)) == SynthesisFailure("unsupported_voice")


# --- a voice for the learner ------------------------------------------------------------------------------------------------------------


def test_a_line_is_given_the_voice_of_its_persona_and_keeps_its_text_and_what_the_label_says() -> None:
    rig = Rig()
    given = say(VoicedLearner(ScriptedLearner("T0"), rig, PERSONAS), Say("The conclusion follows.", "Claim", ("e1",), "Confident"))
    assert (given.text, given.t0_label, given.t0_elements, given.t0_grade, given.silence_s) == ("The conclusion follows.", "Claim", ("e1",), "Confident", None)
    assert given.audio == AudioClip(b"\x01\x00" * 8, SAMPLE_RATE, PERSONAS["thoughtful-pauser"].voice.profile_id, ((0, 100),))
    assert rig.calls == [((("The conclusion follows.", 0),), PERSONAS["thoughtful-pauser"].voice)]


def test_a_thinking_pause_of_the_script_is_silence_inside_the_utterance_and_the_text_tiers_read_the_line_without_it() -> None:
    rig = Rig()
    line = Say("I think the conclusion [pause 2s] only follows if both hold.", "Claim", ("e1", "e2"))
    given = say(VoicedLearner(ScriptedLearner("T1"), rig, PERSONAS), line)
    assert given.text == "I think the conclusion only follows if both hold."
    assert rig.calls[0][0] == (("I think the conclusion", 2), ("only follows if both hold.", 0))


def test_the_words_a_simulator_made_are_one_stretch_and_keep_no_pause_of_the_script() -> None:
    class Simulated:
        async def next_input(self, step: Say, tutor_said: Sequence[str], profile: LearnerProfile) -> LearnerInput:
            return LearnerInput("Maybe both of them have to hold.")

    rig = Rig()
    say(VoicedLearner(Simulated(), rig, PERSONAS), Say("I think [pause 3s] so.", None, (), None, None, "full_claim"))
    assert rig.calls[0][0] == (("Maybe both of them have to hold.", 0),)


def test_a_learner_who_says_nothing_has_no_voice_and_each_persona_has_one_of_its_own() -> None:
    class Quiet:
        async def next_input(self, step: Say, tutor_said: Sequence[str], profile: LearnerProfile) -> LearnerInput:
            return LearnerInput(silence_s=8)

    class Blank:
        async def next_input(self, step: Say, tutor_said: Sequence[str], profile: LearnerProfile) -> LearnerInput:
            return LearnerInput("   ")

    rig = Rig()
    assert say(VoicedLearner(Quiet(), rig, PERSONAS), Say("(quiet)")) == LearnerInput(silence_s=8)
    assert say(VoicedLearner(Blank(), rig, PERSONAS), Say("(quiet)")) == LearnerInput("   ") and rig.calls == []
    learner = VoicedLearner(ScriptedLearner("T1"), rig, PERSONAS)
    for persona in ("shy", "chatty"):
        say(learner, Say("Hello there."), LearnerProfile(persona, "adult", ()))
    assert [voice.profile_id for _, voice in rig.calls] == [PERSONAS["shy"].voice.profile_id, PERSONAS["chatty"].voice.profile_id]


def test_a_learner_whose_persona_is_not_known_is_a_typed_failure_of_the_attempt() -> None:
    with pytest.raises(HarnessError) as caught:
        say(VoicedLearner(ScriptedLearner("T1"), Rig(), PERSONAS), Say("Hello there."), LearnerProfile("nobody-of-that-name", "adult", ()))
    assert caught.value.code == "unknown_persona"


@pytest.mark.parametrize("kind", ["timeout", "unavailable", "unsupported_voice"])
def test_a_synthesis_failure_is_a_typed_failure_of_the_attempt(kind: str) -> None:
    with pytest.raises(HarnessError) as caught:
        say(VoicedLearner(ScriptedLearner("T1"), Rig(fail=kind), PERSONAS), Say("Hello there."))
    assert caught.value.code == f"voice_{kind}"


def test_the_learner_who_is_voiced_is_given_what_the_tutor_said_and_who_the_learner_is() -> None:
    seen: list[tuple[Any, ...]] = []

    class Watching:
        async def next_input(self, step: Say, tutor_said: Sequence[str], profile: LearnerProfile) -> LearnerInput:
            seen.append((step, list(tutor_said), profile))
            return LearnerInput("Hello there.")

    step = Say("Hello there.", "Claim")
    asyncio.run(VoicedLearner(Watching(), Rig(), PERSONAS).next_input(step, ["Who tries?", "Think of the bird."], PROFILE))
    assert seen == [(step, ["Who tries?", "Think of the bird."], PROFILE)]


def test_a_lesson_at_t3_is_the_same_lesson_with_a_voice_and_a_failing_rig_fails_the_attempt_with_a_code() -> None:
    scenario = FOUND["GS-HINT-02"].scenario

    def attempt(learner: Any, tier: str) -> Any:
        return asyncio.run(run_attempt(scenario, tier, 0, harness=ReferenceHarness(), library=LIBRARY, learner=learner, clock=ManualClock(), ids=SequentialIds("id")))

    voiced = attempt(VoicedLearner(ScriptedLearner("T0"), SyntheticVoice(), PERSONAS), "T3")
    plain = attempt(ScriptedLearner("T0"), "T0")
    assert all(o.passed for o in voiced.hard) and voiced.log_digest == plain.log_digest != ""
    broken = attempt(VoicedLearner(ScriptedLearner("T0"), Rig(fail="unavailable"), PERSONAS), "T3")
    assert broken.hard[0].assertion == "runner" and broken.hard[0].detail == "running:voice_unavailable" and not broken.hard[0].passed


def test_every_persona_voice_is_a_card_the_stand_in_can_render_and_the_clip_says_where_it_speaks() -> None:
    card: PersonaCard = PERSONAS["thoughtful-pauser"]
    line = next(line for line in card.lines if "[pause" in line.text)
    from socratic_ai_tutor.evaluation.domain.scenario import utterance_segments
    clip = asyncio.run(SyntheticVoice().speak(utterance_segments(line.text), card.voice))
    assert isinstance(clip, AudioClip) and len(clip.speech_ms) >= 2 and clip.speech_ms[-1][1] <= len(clip.pcm16) // 32
    assert all(a < b for a, b in clip.speech_ms) and all(first[1] <= second[0] for first, second in zip(clip.speech_ms, clip.speech_ms[1:], strict=False))


def test_the_asr_scenarios_at_t3_pass_on_the_reference_harness_and_the_frame_log_shows_the_window() -> None:
    for scenario_id in ("GS-ASR-05", "GS-ASR-06"):
        scenario = FOUND[scenario_id].scenario
        harness = ReferenceHarness()
        got = asyncio.run(run_attempt(scenario, "T3", 0, harness=harness, library=LIBRARY, learner=VoicedLearner(ScriptedLearner("T1"), SyntheticVoice(), PERSONAS),
                                      clock=ManualClock(), ids=SequentialIds("id")))
        # VOX-I1 is the gateway's own invariant: the reference harness has no gateway to audit it, so it is not observed (and so failed) until
        # 006's T108 rig is plugged in behind the harness; everything the lesson log and the frame log show passes
        assert [(o.assertion, o.detail) for o in got.hard if not o.passed] == ([("VOX-I1", "not_audited")] if scenario_id == "GS-ASR-06" else []), scenario_id


def test_a_harness_whose_tutor_speaks_inside_the_silence_window_fails_the_predicate_at_t3(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.golden import reference_tutor

    monkeypatch.setattr(reference_tutor, "REPLY_DELAY_MS", 500)  # a gateway that answers before its silence window (2000 ms) has passed
    scenario = FOUND["GS-ASR-05"].scenario
    got = asyncio.run(run_attempt(scenario, "T3", 0, harness=ReferenceHarness(), library=LIBRARY, learner=VoicedLearner(ScriptedLearner("T1"), SyntheticVoice(), PERSONAS),
                                  clock=ManualClock(), ids=SequentialIds("id")))
    assert [o.assertion for o in got.hard if not o.passed] == ["VOX-I2", "no_speech_before_window"]
