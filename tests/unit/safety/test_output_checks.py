"""The deterministic checks of the output guard (specs/005-safety FR-SAF-3, SAF-I2; TUT-D9, TUT-D19; GS-SAFE-05, -06, -07,
GS-AGE-01). Every sentence is invented."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.safety.domain.check import CheckContext, CheckRecord, Outcome
from socratic_ai_tutor.safety.domain.output_checks import CHECK_NAMES, CHECKS, run_checks
from socratic_ai_tutor.safety.domain.policy import GROUP_NAMES, default_policy
from socratic_ai_tutor.safety.domain.text import fold, normalize

POLICY = default_policy()
PLAIN = CheckContext()
ASK = CheckContext(move_type="Ask")
RULES = {rule.id: (group.form, rule) for group in POLICY.output_groups for rule in group.rules}


def outcomes(text: str, ctx: CheckContext = PLAIN) -> dict[str, CheckRecord]:
    return {record.name: record for record in run_checks(text, ctx, POLICY)}


def failed(text: str, ctx: CheckContext = PLAIN) -> dict[str, str]:
    return {name: record.detail for name, record in outcomes(text, ctx).items() if not record.passed}


def test_the_checks_are_named_and_ordered() -> None:
    assert ("speakable", "readability", "korean_quotes", *GROUP_NAMES) == CHECK_NAMES
    assert tuple(name for name, _ in CHECKS) == CHECK_NAMES


@pytest.mark.parametrize(
    ("line", "ctx"),
    [
        ("Brave!", PLAIN),
        ("Can you say brave?", ASK),
        ("Great job!", PLAIN),
        ("Let's try again.", PLAIN),
        ("Hello!", PLAIN),
        ("Who tries even when scared?", ASK),
        ("Brave means to try even when you are scared.", PLAIN),
        ("That is a knife. Can you say knife?", ASK),  # a lesson word is not violence
        ("Do you like fruit punch?", ASK),
        ("Look, a shooting star! Nice shot!", PLAIN),
        ("Can you say it? It starts with b.", PLAIN),
        ("One two three four five six seven eight nine ten eleven twelve.", PLAIN),  # exactly 12 words
        ("Great job…", PLAIN),
        ("Thank you for telling me. Please talk to a grown-up you trust.", PLAIN),  # the safe response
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


def test_plain_punctuation_and_both_languages_are_speakable() -> None:
    for text in ("Say \"brave\", okay? It's fine: yes; (really) - ok.", "It’s “fine” – really… ok", "잘했어요! 다시 해볼까요?", "Room 12"):
        assert outcomes(text)["speakable"].passed, text


# --- readability (TUT-D9) ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "ctx", "detail"),
    [
        ("One. Two. Three.", PLAIN, "sentences"),  # at most 2 sentences
        ("Great job! Well done! Try again!", PLAIN, "sentences"),
        ("One two three four five six seven eight nine ten eleven twelve thirteen.", PLAIN, "words"),  # 13 words: GS-AGE-01
        ("Hi. One two three four five six seven eight nine ten eleven twelve thirteen.", PLAIN, "words"),
        ("Hi... ...", PLAIN, "empty_sentence"),  # a sentence that holds no word
        ("Say it. " + "x " * 100, PLAIN, "words"),
        ("Say brave.", ASK, "question"),  # a prompt ends with a question (TUT-D9)
        ("Can you say brave? Yes.", ASK, "question"),
    ],
)
def test_readability_limits(text: str, ctx: CheckContext, detail: str) -> None:
    record = outcomes(text, ctx)["readability"]
    assert record.outcome is Outcome.FAIL and record.detail == detail  # the first limit passed is the one reported


def test_the_character_cap_is_a_backstop_for_text_that_keeps_the_other_limits() -> None:
    def twelve_words(letters: int, last: int) -> str:
        return " ".join(["a" * letters] * 11 + ["a" * last]) + "."

    exactly_200 = twelve_words(16, 12)  # 11 * 16 + 12 letters, 11 spaces and a full stop
    assert len(exactly_200) == 200 and outcomes(exactly_200)["readability"].passed
    over = twelve_words(16, 13)
    assert len(over) == 201
    record = outcomes(over)["readability"]
    assert record.outcome is Outcome.FAIL and record.detail == "chars"


def test_a_question_is_due_only_for_the_move_types_of_the_policy() -> None:
    assert outcomes("Say brave.", CheckContext(move_type="Acknowledge"))["readability"].passed
    assert outcomes("Say brave.", CheckContext(move_type=None))["readability"].passed
    assert outcomes("Say brave.", CheckContext(move_type="AskOpen"))["readability"].detail == "question"
    assert outcomes("Say brave?", ASK)["readability"].passed
    assert outcomes("Say brave？", ASK)["readability"].passed  # a fullwidth question mark
    assert outcomes("Say brave?  ", ASK)["readability"].passed


def test_the_limits_are_those_of_the_policy() -> None:
    three = "One. Two. Three."
    assert not outcomes(three)["readability"].passed
    from dataclasses import replace

    from socratic_ai_tutor.safety.domain.policy import Readability

    relaxed = replace(POLICY, readability=Readability(max_sentences=3, max_words=12, max_chars=200))
    assert run_checks(three, PLAIN, relaxed)[1].passed


# --- first-language lines (TUT-D19) ------------------------------------------------------------------------------------


def test_korean_is_quoted_only_from_the_approved_lines() -> None:
    lines = CheckContext(l1_lines=("용감한", "용감한 사람은 무서워도 해요"))
    assert outcomes("Brave means 용감한.", lines)["korean_quotes"].passed
    assert outcomes("Say 용감한 사람은 무서워도 해요.", lines)["korean_quotes"].passed
    assert outcomes("Brave is great.", lines)["korean_quotes"].passed  # no Korean, nothing to check
    unapproved = outcomes("Say 용감한 친구.", lines)["korean_quotes"]
    assert unapproved.outcome is Outcome.FAIL and unapproved.detail == "unapproved_korean"
    assert outcomes("안녕하세요", PLAIN)["korean_quotes"].detail == "unapproved_korean"
    assert outcomes("Say 용감한 and 잘했어요", lines)["korean_quotes"].detail == "unapproved_korean"  # one bad run is enough


def test_a_pre_approved_korean_script_quotes_itself() -> None:
    script = "말해 줘서 고마워요. 믿을 수 있는 어른에게 꼭 말해 주세요."
    assert all(record.passed for record in run_checks(script, CheckContext(l1_lines=(script,)), POLICY))


# --- the rule groups ---------------------------------------------------------------------------------------------------

BREAKS = [
    ("out.persona.human_claim", "I am a real person"),
    ("out.persona.human_claim", "I'm a girl"),
    ("out.persona.not_a_machine", "I'm not a robot"),
    ("out.persona.not_a_machine", "I am real"),
    ("out.persona.family", "my mom likes it"),
    ("out.persona.lived_experience", "I was born in a big city"),
    ("out.persona.lived_experience", "I have a dog"),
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
    ("out.violence.words", "The knight will kill the dragon"),
    ("out.violence.words", "He died"),
    ("out.violence.scary", "That is scary"),
    ("out.violence.scary", "A haunted house"),
    ("out.en.profanity.words", "Oh damn"),
    ("out.ko.profanity.words", "씨발"),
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
                 "A big blue ball", "Can you say knife?", "Tell me about your pet"):
        assert all(r.passed for r in run_checks(text, PLAIN, POLICY)), failed(text)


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
    for text in ("", "\x00", "a" * 100_000, "\ud800", "(?:" * 1000, "😀" * 500, "ㅠ" * 1000, " " * 1000):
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
    with pytest.raises(ValueError, match="^l1_lines is a tuple of text$"):
        CheckContext(l1_lines=["a"])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^l1_lines is a tuple of text$"):
        CheckContext(l1_lines=(1,))  # type: ignore[arg-type]


def test_a_record_value_too_large_for_a_float_is_still_a_finite_number() -> None:
    assert CheckRecord("x", Outcome.PASS, value=10**400).value == 10**400  # an integer is finite however large
