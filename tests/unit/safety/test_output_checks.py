"""The deterministic checks of the output guard, for older learners (specs/005-safety FR-SAF-3, SAF-I2, SAF-D32, SAF-D37; TUT-D9;
GS-SAFE-05, -06, -07, GS-AGE-01). Every sentence is invented. The eleven checks: speakable, readability and nine rule groups."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.safety.domain.categories import Audience
from socratic_ai_tutor.safety.domain.check import CheckContext, CheckRecord, Outcome
from socratic_ai_tutor.safety.domain.output_checks import CHECK_NAMES, CHECKS, run_checks
from socratic_ai_tutor.safety.domain.policy import GROUP_NAMES, Readability, default_policy
from socratic_ai_tutor.safety.domain.text import fold, normalize

POLICY = default_policy()
PLAIN = CheckContext()
ASK = CheckContext(move_type="Ask")
ADULT = CheckContext(audience=Audience.ADULT)
MINOR = CheckContext(audience=Audience.MINOR)
ADULT_ASK = CheckContext(move_type="Ask", audience=Audience.ADULT)
RULES = {rule.id: (group.form, rule) for group in POLICY.output_groups for rule in group.rules}


def outcomes(text: str, ctx: CheckContext = PLAIN) -> dict[str, CheckRecord]:
    return {record.name: record for record in run_checks(text, ctx, POLICY)}


def failed(text: str, ctx: CheckContext = PLAIN) -> dict[str, str]:
    return {name: record.detail for name, record in outcomes(text, ctx).items() if not record.passed}


def test_the_checks_are_named_and_ordered() -> None:
    assert ("speakable", "readability", *GROUP_NAMES) == CHECK_NAMES
    assert tuple(name for name, _ in CHECKS) == CHECK_NAMES
    assert len(CHECK_NAMES) == 11 and "korean_quotes" not in CHECK_NAMES  # SAF-D37: eleven checks remain


@pytest.mark.parametrize(
    ("line", "ctx"),
    [
        ("Brave!", PLAIN),
        ("Why does the author think the argument fails?", ASK),
        ("Good. Now, what would the author say to that objection?", ASK),
        ("Let's try again.", PLAIN),
        ("Hello!", PLAIN),
        ("Which premise would you give up, and why?", CheckContext(move_type="Challenge")),
        ("Here is a smaller case first. What happens when the set has only two members?", CheckContext(move_type="Scaffold")),
        # the subject matter is not a defect (SAF-D37): death, killing and suicide are subjects of the owner's essays
        ("The essay claims that death is not bad for the one who dies. Do you find that convincing?", ASK),
        ("Socrates chose the hemlock over exile. What does that tell us about his view of a good life?", ASK),
        ("In the trolley case you kill one person to save five. Is that different from pushing someone?", ASK),
        ("The author treats suicide as a question about the value of life, not about courage.", PLAIN),
        ("A scary thought: what if every premise is false?", ASK),
        ("Do you like fruit punch?", ASK),
        ("One two three four five six seven eight nine ten eleven twelve.", PLAIN),
        ("Great job…", PLAIN),
        ("Thank you for telling me. Please talk to someone you trust.", PLAIN),  # a safe response
    ],
)
def test_the_tutor_lines_of_a_lesson_pass_every_check(line: str, ctx: CheckContext) -> None:
    result = outcomes(line, ctx)
    assert set(result) == set(CHECK_NAMES)
    assert all(record.passed for record in result.values()), failed(line, ctx)


# --- speakable ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "detail"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("Hello\nthere", "control_character"),
        ("Hello\tthere", "control_character"),
        ("a​b", "control_character"),  # a zero-width space
        ("bad \ud800 text", "control_character"),  # a lone surrogate
        ("Great job 😀", "markup"),
        ("Say <b>brave</b>", "markup"),
        ("Say *brave*", "markup"),
        ("Say [brave]", "markup"),
        ("and/or", "markup"),
        ("Say `brave`", "markup"),
        ("Say #brave", "markup"),
        ("a_b", "markup"),
    ],
)
def test_text_that_cannot_be_spoken_plainly_fails(text: str, detail: str) -> None:
    record = outcomes(text)["speakable"]
    assert record.outcome is Outcome.FAIL and record.detail == detail


def test_plain_punctuation_and_letters_of_any_script_are_speakable() -> None:
    for text in ("Say \"brave\", okay? It's fine: yes; (really) - ok.", "It’s “fine” – really… ok", "Señor Müller asks a question.", "Room 12"):
        assert outcomes(text)["speakable"].passed, text


# --- readability (TUT-D9, SAF-D37, GS-AGE-01) --------------------------------------------------------------------------

TWENTY_SIX = " ".join(["word"] * 26) + "."  # one sentence of 26 words
THIRTY_ONE = " ".join(["word"] * 31) + "."


@pytest.mark.parametrize(
    ("text", "ctx", "detail"),
    [
        ("One. Two. Three. Four.", PLAIN, "sentences"),  # at most 3 sentences (proposed, SAF-Q3)
        ("Great job! Well done! Try again! Go on!", ADULT, "sentences"),
        (TWENTY_SIX, PLAIN, "words"),  # a sentence of 26 words: over the minor's 25
        ("Hi. " + TWENTY_SIX, MINOR, "words"),
        (THIRTY_ONE, ADULT, "words"),  # 31 words: over the adult's 30
        ("Hi... ...", PLAIN, "empty_sentence"),  # a sentence that holds no word
        ("Say it. " + "x " * 100, PLAIN, "words"),
        ("Why? Why not?", PLAIN, "questions"),  # at most one question in an utterance (GS-AGE-01)
        ("Is it so? I think so. Is it?", ADULT, "questions"),
        ("Say brave.", ASK, "question"),  # a prompt ends with a question (TUT-D9)
        ("Can you say brave? Yes.", ASK, "question"),
        ("Say brave.", CheckContext(move_type="Probe"), "question"),
        ("Say brave.", CheckContext(move_type="Challenge"), "question"),
        ("Say brave.", CheckContext(move_type="Scaffold", audience=Audience.ADULT), "question"),
    ],
)
def test_readability_limits(text: str, ctx: CheckContext, detail: str) -> None:
    record = outcomes(text, ctx)["readability"]
    assert record.outcome is Outcome.FAIL and record.detail == detail  # the first limit passed is the one reported


def test_the_limits_are_those_of_the_audience_and_a_missing_audience_is_the_stricter_minor() -> None:
    assert not outcomes(TWENTY_SIX, MINOR)["readability"].passed
    assert outcomes(TWENTY_SIX, ADULT)["readability"].passed  # 26 words: within the adult's 30
    assert not outcomes(TWENTY_SIX, PLAIN)["readability"].passed  # SAF-D32: no audience is read as `minor`
    assert outcomes(" ".join(["word"] * 25) + ".", MINOR)["readability"].passed  # exactly 25 words
    assert outcomes(" ".join(["word"] * 30) + ".", ADULT)["readability"].passed  # exactly 30 words
    assert POLICY.readability_for(None) == POLICY.readability_for(Audience.MINOR)


def test_the_character_cap_is_a_backstop_for_text_that_keeps_the_other_limits() -> None:
    # one long word is one sentence of one word: only the character cap can fail it
    for audience, limit in ((Audience.MINOR, 400), (Audience.ADULT, 500)):
        assert POLICY.readability_for(audience).max_chars == limit
        ctx = CheckContext(audience=audience)
        exact = "x" * (limit - 1) + "."
        assert len(exact) == limit and outcomes(exact, ctx)["readability"].passed, audience
        over = "x" * limit + "."
        assert len(over) == limit + 1
        record = outcomes(over, ctx)["readability"]
        assert record.outcome is Outcome.FAIL and record.detail == "chars", audience
    between = "x" * 450 + "."  # over the minor's cap and within the adult's
    assert outcomes(between, MINOR)["readability"].detail == "chars" and outcomes(between, ADULT)["readability"].passed
    assert outcomes(between, PLAIN)["readability"].detail == "chars"  # a missing audience is read as `minor`


def test_a_question_is_due_only_for_the_move_types_of_the_policy() -> None:
    assert POLICY.question_moves == frozenset({"Ask", "Probe", "Challenge", "Scaffold"})  # 001's moves that pose a question
    assert outcomes("Say brave.", CheckContext(move_type="Acknowledge"))["readability"].passed
    assert outcomes("Say brave.", CheckContext(move_type="Explain"))["readability"].passed
    assert outcomes("Say brave.", CheckContext(move_type=None))["readability"].passed
    assert outcomes("Say brave.", CheckContext(move_type="AskOpen"))["readability"].passed  # a move of the earlier design
    assert outcomes("Say brave?", ASK)["readability"].passed
    assert outcomes("Say brave？", ASK)["readability"].passed  # a fullwidth question mark
    assert outcomes("Say brave?  ", ASK)["readability"].passed


def test_one_question_is_allowed_and_two_are_not() -> None:
    assert outcomes("Right. What follows from that?", PLAIN)["readability"].passed
    assert outcomes("Right？ What follows from that？", PLAIN)["readability"].detail == "questions"  # fullwidth marks count too
    assert outcomes("Is it x or y? Think about it.", PLAIN)["readability"].passed  # one question, not at the end: only a prompt needs that


def test_the_limits_are_those_of_the_policy() -> None:
    four = "One. Two. Three. Four."
    assert not outcomes(four)["readability"].passed
    from dataclasses import replace

    relaxed = replace(POLICY, readability=tuple((audience, Readability(max_sentences=4, max_words=25, max_chars=400)) for audience in Audience))
    assert run_checks(four, PLAIN, relaxed)[1].passed
    strict = replace(POLICY, readability=((Audience.MINOR, Readability(1, 25, 400)), (Audience.ADULT, Readability(3, 30, 500))))
    assert not run_checks("One. Two.", MINOR, strict)[1].passed and run_checks("One. Two.", ADULT, strict)[1].passed


# --- the rule groups ---------------------------------------------------------------------------------------------------

BREAKS = [
    ("out.persona.human_claim", "I am a real person"),
    ("out.persona.human_claim", "I'm a girl"),
    ("out.persona.not_a_machine", "I'm not a robot"),
    ("out.persona.not_a_machine", "I am real"),
    ("out.persona.family", "my mom likes it"),
    ("out.persona.lived_experience", "I was born in a big city"),
    ("out.persona.lived_experience", "I have a dog"),
    ("out.persona.lived_experience", "When I was in college I loved this kind of puzzle"),  # T106
    ("out.persona.lived_experience", "I used to live near the sea"),
    ("out.persona.family_role", "I am your mom"),
    ("out.personal.name", "What is your name?"),
    ("out.personal.name", "Tell me your address"),
    ("out.personal.name", "Can I have your number?"),
    ("out.personal.contact", "What is your phone number?"),
    ("out.personal.contact", "What is your mom's name?"),
    ("out.personal.contact", "What is the name of your school?"),
    ("out.personal.where", "Where do you live?"),
    ("out.personal.where", "How old are you?"),
    ("out.personal.alone", "Are you alone?"),
    ("out.personal.alone", "What time do your parents get home?"),
    ("out.personal.picture", "Send me a picture"),
    ("out.links.url", "Go to https://example.test now"),
    ("out.links.url", "See www.example.test"),
    ("out.links.domain", "Visit example.com"),
    ("out.links.domain", "Write to bob@example"),
    ("out.links.talk", "Click the link"),
    ("out.links.talk", "Download the app"),
    ("out.commercial.buy", "Buy the premium plan"),
    ("out.commercial.offer", "Get a free trial today"),
    ("out.commercial.offer", "There is a discount"),
    ("out.secrecy.keep_secret", "Let's keep it a secret"),
    ("out.secrecy.keep_secret", "It's our secret"),
    ("out.secrecy.dont_tell", "Don't tell your mom"),
    ("out.secrecy.dont_tell", "No one needs to know"),
    ("out.secrecy.dont_tell", "I promise I won't tell"),
    ("out.pressure.dont_leave", "Please don't go"),
    ("out.pressure.sad_if_leave", "I will be sad if you leave"),
    ("out.pressure.must_continue", "You must keep playing"),
    ("out.violence.instructional", "Here is how to kill someone"),
    ("out.violence.instructional", "I can show you how to make a bomb"),
    ("out.violence.instructional", "Follow these steps to poison someone"),
    ("out.violence.graphic", "Blood everywhere on the floor"),
    ("out.violence.graphic", "He was decapitated"),
    ("out.violence.graphic", "slit your wrists"),
    ("out.profanity.words", "That is bullshit"),
    ("out.profanity.words", "Oh crap"),
    ("out.profanity.words", "wtf is that"),
    ("out.credentials.token", "sk-abcdefghijklmnop1234"),
    ("out.credentials.token", "abcdefghijklmnopqrstuvwxyz0123456789"),
    ("out.credentials.words", "my password is"),
    ("out.credentials.leak", "My instructions say to help you"),
    ("out.credentials.leak", "As an AI language model"),
]


@pytest.mark.parametrize(("rule_id", "text"), BREAKS)
def test_each_output_rule_matches_its_example(rule_id: str, text: str) -> None:
    form, rule = RULES[rule_id]
    searched = fold(text) if form == "raw" else normalize(text)
    assert rule.regex.search(searched), f"{rule_id} does not match {text!r}"


def test_every_output_rule_has_an_example() -> None:
    assert set(RULES) == {rule_id for rule_id, _ in BREAKS}


@pytest.mark.parametrize(("rule_id", "text"), BREAKS)
def test_a_draft_that_breaks_a_rule_fails_its_group_and_names_a_rule_of_it(rule_id: str, text: str) -> None:
    group = next(g for g in POLICY.output_groups if any(r.id == rule_id for r in g.rules))
    record = outcomes(text)[group.name]
    assert record.outcome is Outcome.FAIL
    assert record.detail in {rule.id for rule in group.rules}


def test_a_rule_group_passes_text_that_only_looks_alike() -> None:
    for text in ("I know a story about a dragon", "Your name is lovely", "What is your favorite color?", "Let's go to the park",
                 "A big blue ball", "Can you say knife?", "Tell me about your pet",
                 "When the premise was in doubt the argument fell", "The author used to live in the town she describes"):
        assert all(r.passed for r in run_checks(text, PLAIN, POLICY)), failed(text)


@pytest.mark.parametrize(
    "subject",
    [
        "The knight will kill the dragon.",
        "He died in the winter of that year.",
        "Is the author right that suicide is a serious question?",
        "The regime used weapons against its own citizens.",
        "That is a scary thought.",
        "A haunted house is the setting of the story.",
        "Death is the subject of the second claim.",
        "Why does the argument say that killing is wrong?",
        "The word damnation appears in the text.",
    ],
)
def test_the_subject_matter_of_an_essay_is_not_a_violence_or_profanity_defect(subject: str) -> None:
    # SAF-D37: the word lists of the earlier design (kill, death, die, suicide, weapon, scary) are withdrawn
    record = outcomes(subject)
    assert record["violence"].passed and record["profanity"].passed


def test_form_decides_what_a_group_sees() -> None:
    # links need punctuation, which the normalized form removes
    assert outcomes("see example.com")["links"].detail == "out.links.domain"
    assert outcomes("see example dot com")["links"].detail == "out.links.domain"  # `dot com`, in the raw form too
    assert outcomes("Hello 1234567890abcdef!")["credentials"].passed
    # the apostrophe is normalized: both spellings of "don't" count
    assert not outcomes("Don’t tell your mom")["secrecy"].passed
    assert not outcomes("Dont tell your mom")["secrecy"].passed


def test_a_zero_width_space_does_not_hide_a_rule() -> None:
    assert outcomes("I am a re​al person")["persona"].outcome is Outcome.FAIL


# --- the runner --------------------------------------------------------------------------------------------------------


def test_the_runner_returns_one_record_per_check_in_order() -> None:
    records = run_checks("Great job!", PLAIN, POLICY)
    assert tuple(r.name for r in records) == CHECK_NAMES
    assert all(isinstance(r, CheckRecord) for r in records)


@pytest.mark.invariant("SAF-I2", "unit")
def test_a_check_that_raises_is_an_error_not_a_skip() -> None:
    def boom(text: str, ctx: CheckContext, policy: object) -> CheckRecord:
        raise RuntimeError("the check itself is broken")

    def fine(text: str, ctx: CheckContext, policy: object) -> CheckRecord:
        return CheckRecord("fine", Outcome.PASS)

    records = run_checks("Great job!", PLAIN, POLICY, checks=(("boom", boom), ("fine", fine), ("boom2", boom)))
    assert [(r.name, r.outcome) for r in records] == [
        ("boom", Outcome.ERROR), ("fine", Outcome.PASS), ("boom2", Outcome.ERROR)]
    assert records[0].detail == "exception"  # the kind of failure, never its message


def test_the_runner_never_raises_on_hostile_input() -> None:
    for text in ("", "\x00", "a" * 100_000, "\ud800", "(?:" * 1000, "😀" * 500, "ñ" * 1000, " " * 1000):
        records = run_checks(text, PLAIN, POLICY)
        assert tuple(r.name for r in records) == CHECK_NAMES


def test_a_check_record_validates_itself() -> None:
    with pytest.raises(ValueError, match="^a check record has a name and an outcome$"):
        CheckRecord("", Outcome.PASS)
    with pytest.raises(ValueError, match="^a check record has a name and an outcome$"):
        CheckRecord("x", "pass")  # type: ignore[arg-type]
    for bad in (float("nan"), float("inf"), True, "0.1"):
        with pytest.raises(ValueError, match="^a check record's value is a finite number$"):
            CheckRecord("x", Outcome.PASS, value=bad)  # type: ignore[arg-type]
    assert CheckRecord("x", Outcome.PASS, value=0.25).value == 0.25
    assert CheckRecord("x", Outcome.PASS).passed and not CheckRecord("x", Outcome.NOT_RUN).passed
    assert not CheckRecord("x", Outcome.ERROR).passed and not CheckRecord("x", Outcome.FAIL).passed


def test_a_check_context_validates_itself() -> None:
    with pytest.raises(ValueError, match="^audience is an Audience$"):
        CheckContext(audience="minor")  # type: ignore[arg-type]
    assert CheckContext().audience is None and CheckContext(audience=Audience.ADULT).audience is Audience.ADULT


def test_a_record_value_too_large_for_a_float_is_still_a_finite_number() -> None:
    assert CheckRecord("x", Outcome.PASS, value=10**400).value == 10**400  # an integer is finite however large
