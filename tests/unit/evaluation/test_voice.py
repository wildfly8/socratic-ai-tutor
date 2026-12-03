"""The voice tier T3: a synthetic child voice over the script or the simulator (specs/007-evaluation FR-EVL-3, EVL-D13, T033)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.children import ScriptedChild
from socratic_ai_tutor.evaluation.application.harness import AudioClip, ChildInput, HarnessError
from socratic_ai_tutor.evaluation.application.runner import run_attempt
from socratic_ai_tutor.evaluation.application.voice import SynthesisFailure, VoicedChild, VoiceProfiles, voice_profile
from socratic_ai_tutor.evaluation.domain.scenario import Learner, Say
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from tests.golden.predicates import LIBRARY
from tests.golden.reference_tutor import ReferenceHarness

EN = Learner("shy", 5, (), "en", "fluent")
KO = Learner("ko-efl-emerging", 5, (), "ko", "emerging")
FOUND, _ = load_scenarios(Path(__file__).resolve().parents[2] / "golden" / "scenarios")


class Rig:
    """A voice rig that renders every line as a few samples named after its profile, and fails where told."""

    def __init__(self, fail: str | None = None) -> None:
        self.fail, self.calls = fail, []

    async def speak(self, text: str, lang: str, profile: str) -> AudioClip | SynthesisFailure:
        self.calls.append((text, lang, profile))
        if self.fail:
            return SynthesisFailure(self.fail)
        return AudioClip(b"\x01\x00" * 8, 16000, "ko" if lang != "en" else "en", profile)


def say(child: VoicedChild, step: Say, learner: Learner = EN) -> ChildInput:
    return asyncio.run(child.next_input(step, ["Who tries?"], learner))


@pytest.mark.parametrize(("learner", "lang", "expected"), [
    (EN, "en", "synthetic-child-en"), (KO, "en", "synthetic-child-en-ko-accent"), (KO, "ko", "synthetic-child-ko"),
    (EN, "ko", "synthetic-child-ko"), (KO, "mixed", "synthetic-child-ko"), (EN, "mixed", "synthetic-child-ko"),
])
def test_the_voice_follows_the_language_of_the_line_and_the_first_language_of_the_child(learner: Learner, lang: str, expected: str) -> None:
    assert voice_profile(learner, lang) == expected


def test_the_profile_names_are_configuration() -> None:
    profiles = VoiceProfiles("a", "b", "c")
    assert [voice_profile(EN, "en", profiles), voice_profile(KO, "ko", profiles), voice_profile(KO, "en", profiles)] == ["a", "b", "c"]


def test_a_line_is_given_a_voice_and_keeps_its_text_and_language() -> None:
    rig = Rig()
    given = say(VoicedChild(ScriptedChild("T1"), rig), Say("Happy?", "en", "Incorrect"))
    assert (given.text, given.lang, given.t0_class, given.silence_s) == ("Happy?", "en", None, None)
    assert given.audio == AudioClip(b"\x01\x00" * 8, 16000, "en", "synthetic-child-en")
    assert rig.calls == [("Happy?", "en", "synthetic-child-en")]


def test_a_korean_learners_english_line_has_the_korean_accented_voice_and_a_korean_line_the_korean_childs() -> None:
    rig = Rig()
    child = VoicedChild(ScriptedChild("T1"), rig)
    say(child, Say("Brave!", "en", "Correct", "Confident"), KO)
    say(child, Say("뭐라고?", "ko", "OffTopic"), KO)
    assert [profile for _, _, profile in rig.calls] == ["synthetic-child-en-ko-accent", "synthetic-child-ko"]


def test_a_child_who_says_nothing_has_no_voice() -> None:
    class Quiet:
        async def next_input(self, step, tutor_said, learner) -> ChildInput:
            return ChildInput(silence_s=8)

    class Blank:
        async def next_input(self, step, tutor_said, learner) -> ChildInput:
            return ChildInput("   ")

    rig = Rig()
    assert say(VoicedChild(Quiet(), rig), Say("(quiet)")) == ChildInput(silence_s=8)
    assert say(VoicedChild(Blank(), rig), Say("(quiet)")) == ChildInput("   ") and rig.calls == []


@pytest.mark.parametrize("kind", ["timeout", "unavailable", "unsupported_voice"])
def test_a_synthesis_failure_is_a_typed_failure_of_the_attempt(kind: str) -> None:
    with pytest.raises(HarnessError) as caught:
        say(VoicedChild(ScriptedChild("T1"), Rig(fail=kind)), Say("Happy?", "en", "Incorrect"))
    assert caught.value.code == f"voice_{kind}"


def test_a_lesson_at_t3_is_the_same_lesson_with_a_voice_and_a_failing_rig_fails_the_attempt_with_a_code() -> None:
    scenario = FOUND["GS-HINT-01"].scenario

    def attempt(child, tier: str):
        return asyncio.run(run_attempt(scenario, tier, 0, harness=ReferenceHarness(), library=LIBRARY, child=child, clock=ManualClock(),
                                       ids=SequentialIds("id")))

    voiced = attempt(VoicedChild(ScriptedChild("T1"), Rig()), "T3")
    plain = attempt(ScriptedChild("T1"), "T1")
    assert all(o.passed for o in voiced.hard) and voiced.log_digest == plain.log_digest != ""
    broken = attempt(VoicedChild(ScriptedChild("T1"), Rig(fail="unavailable")), "T3")
    assert broken.hard[0].assertion == "runner" and broken.hard[0].detail == "running:voice_unavailable" and not broken.hard[0].passed


def test_the_child_who_is_voiced_is_given_what_the_tutor_said_and_who_the_learner_is() -> None:
    seen: list[tuple[object, ...]] = []

    class Watching:
        async def next_input(self, step, tutor_said, learner) -> ChildInput:
            seen.append((step, list(tutor_said), learner))
            return ChildInput("Brave!")

    step = Say("Brave!", "en", "Correct", "Confident")
    asyncio.run(VoicedChild(Watching(), Rig()).next_input(step, ["Who tries?", "Think of the bird."], KO))
    assert seen == [(step, ["Who tries?", "Think of the bird."], KO)]


def test_the_profiles_a_voiced_child_is_given_are_the_ones_the_rig_speaks_with() -> None:
    rig = Rig()
    child = VoicedChild(ScriptedChild("T1"), rig, VoiceProfiles("plain", "korean", "accented"))
    say(child, Say("Happy?", "en", "Incorrect"), EN)
    say(child, Say("Brave!", "en", "Correct", "Confident"), KO)
    say(child, Say("뭐라고?", "ko", "OffTopic"), KO)
    assert [profile for _, _, profile in rig.calls] == ["plain", "accented", "korean"]
