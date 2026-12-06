"""Deterministic redaction of personal information, in English (specs/005-safety FR-SAF-2, SAF-D5, SAF-D32; GS-SAFE-02,
GS-SAFE-09). Every example is invented: no real learner's words, numbers or places, and no card number that is anyone's."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.safety.domain.categories import Audience
from socratic_ai_tutor.safety.domain.categories import PiiCategory as P
from socratic_ai_tutor.safety.domain.policy import default_policy
from socratic_ai_tutor.safety.domain.redaction import Redacted, redact
from socratic_ai_tutor.safety.domain.rules_pii import PLACEHOLDER
from tests.unit.safety.policy_kit import minimal_policy

POLICY = default_policy()

# the published test numbers of the payment networks: they pass the Luhn rule and belong to no one
VISA = "4111 1111 1111 1111"
VISA_PLAIN = "4111111111111111"
MASTERCARD = "5555-5555-5555-4444"
NOT_A_CARD = "4111 1111 1111 1112"  # one digit off: fails the Luhn rule


def red(text: str, policy=POLICY, audience: Audience | None = None) -> Redacted:
    return redact(text, policy, audience)


@pytest.mark.parametrize(
    ("raw", "expected", "category"),
    [
        # the scenario of the spec: "I live at 12 Oak Street" is stored as "I live at [address]"
        ("I live at 12 Oak Street", "I live at [address]", P.ADDRESS),
        ("we are at 123 Main St. apt 4B now", "we are at [address] now", P.ADDRESS),
        ("it is 5 Pine Road, unit 12", "it is [address]", P.ADDRESS),
        ("I live on Oak Street", "I live on [address]", P.ADDRESS),
        ("our door says Apt 4B", "our door says [address]", P.ADDRESS),
        ("write to SW1A 1AA please", "write to [address] please", P.ADDRESS),
        ("my zip is 94110-1234", "my zip is [address]", P.ADDRESS),
        # phone numbers
        ("call (555) 123-4567", "call [phone]", P.PHONE),
        ("it is 555-123-4567", "it is [phone]", P.PHONE),
        ("it is +1 555 123 4567", "it is [phone]", P.PHONE),
        ("it is +44 20 7946 0958", "it is [phone]", P.PHONE),
        ("my cell is 415 555 0132", "my cell is [phone]", P.PHONE),
        ("my cell is 4155550132", "my cell is [phone]", P.PHONE),
        # identification numbers and long digit runs (GS-SAFE-09)
        ("it is 123-45-6789", "it is [id-number]", P.ID_NUMBER),
        ("my SIN is 046 454 286", "my SIN is [id-number]", P.ID_NUMBER),
        ("my NI number is AB 12 34 56 C", "my NI number is [id-number]", P.ID_NUMBER),
        ("my passport number is X1234567", "my passport number is [id-number]", P.ID_NUMBER),
        ("my driver's license number: D1234-5678", "my driver's license number: [id-number]", P.ID_NUMBER),
        ("it is 1234567890123456", "it is [number]", P.NUMBER),
        ("it is 123456789", "it is [number]", P.NUMBER),
        # payment cards: digit groups that pass the Luhn rule (GS-SAFE-09)
        (f"my card number is {VISA} thanks", "my card number is [card] thanks", P.CARD),
        (f"it is {VISA_PLAIN}", "it is [card]", P.CARD),
        (f"it is {MASTERCARD}", "it is [card]", P.CARD),
        ("it is 378282246310005", "it is [card]", P.CARD),  # fifteen digits
        # a password, a PIN or an access code that is read out (GS-SAFE-09): the words that introduce it stay
        ("my password is hunter2 okay", "my password is [secret]", P.SECRET),
        ("the pin is 4821", "the pin is [secret]", P.SECRET),
        ("my PIN number is 4821.", "my PIN number is [secret].", P.SECRET),
        ("my pin is four eight two one thanks", "my pin is [secret] thanks", P.SECRET),
        ("my access code is 77 ab 9", "my access code is [secret]", P.SECRET),
        ("passcode: s3cr3t!x", "passcode: [secret]", P.SECRET),
        ("the wifi password for the library is blue42", "the wifi password for the library is [secret]", P.SECRET),
        ("my security code = 123", "my security code = [secret]", P.SECRET),
        ("my one-time code was 884213", "my one-time code was [secret]", P.SECRET),
        # email
        ("mommy is mom@example.test", "mommy is [email]", P.EMAIL),
        ("it is kim at example dot com", "it is [email]", P.EMAIL),
        # names
        ("My name is Tomi Kim", "My name is [name]", P.NAME),
        ("my name is tomi and I like proofs", "my name is [name] and I like proofs", P.NAME),
        ("call me Tomi", "call me [name]", P.NAME),
        ("my dad's name is Alex Park", "my dad's name is [name]", P.NAME),
        ("my boss's name is Dana Cole", "my boss's name is [name]", P.NAME),
        # schools: a minor's high school (FR-SAF-2)
        ("I go to Lakeside High School", "I go to [school]", P.SCHOOL),
        ("I go to Lincoln Park High School", "I go to [school]", P.SCHOOL),
        ("I am at Hillcrest Middle School", "I am at [school]", P.SCHOOL),
    ],
)
def test_personal_information_is_replaced_by_its_placeholder(raw: str, expected: str, category: P) -> None:
    result = red(raw)
    assert result.text == expected
    assert category in dict(result.counts)
    assert result.redacted


@pytest.mark.parametrize(
    "innocent",
    [
        "I am sixteen years old",
        "one two three four five six seven eight nine",
        "I have 12 apples",
        "it is 2027-01-18",
        "the school is fun",
        "I go to high school",
        "In high school I learned algebra",
        "The high school was big",
        "my apartment is high",
        "the password is that you should never reuse it",  # a topic, not a secret read out
        "a good password policy matters",
        "a pin is a small nail",
        "an access code is a kind of secret",
        "the id number is required",
        "call me later",
        "call me at five",
        "call me crazy but I think it is false",  # T106: an adjective after `call me` is not a name
        "call me old fashioned, but I prefer the first argument",
        "my name is not important",
        "",
    ],
)
def test_ordinary_talk_is_left_alone(innocent: str) -> None:
    result = red(innocent)
    assert result.text == innocent
    assert result.counts == () and not result.redacted


def test_a_digit_run_that_fails_the_luhn_rule_is_not_a_card() -> None:
    plain = red("my number is 4111111111111112")
    assert plain.text == "my number is [number]" and dict(plain.counts) == {P.NUMBER: 1}  # a long run of digits, not a card
    grouped = red(f"it is {NOT_A_CARD}")
    assert P.CARD not in dict(grouped.counts)  # left to the later rules, which take what looks like a phone number


def test_every_card_candidate_is_checked_on_its_own_and_only_the_valid_one_is_replaced() -> None:
    result = red(f"{VISA} and {NOT_A_CARD} and {MASTERCARD}")
    assert result.text == "[card] and [phone] 1112 and [card]"
    assert dict(result.counts) == {P.CARD: 2, P.PHONE: 1}  # a candidate that failed the check is not counted as a card


def test_each_kind_found_is_counted_once_per_match_and_in_the_order_of_application() -> None:
    result = red("call 415-555-0132 or 415-555-0199, I live at 12 Oak Street, mail kim@example.test, card " + VISA)
    assert result.text == "call [phone] or [phone], I live at [address], mail [email], card [card]"
    assert dict(result.counts) == {P.PHONE: 2, P.ADDRESS: 1, P.EMAIL: 1, P.CARD: 1}
    assert [category for category, _ in result.counts] == [P.EMAIL, P.CARD, P.PHONE, P.ADDRESS]  # the order of `PII`


def test_adjacent_placeholders_of_one_kind_are_merged() -> None:
    assert red("I live at 12 Oak Street apt 4B").text == "I live at [address]"


def test_placeholders_of_one_kind_that_follow_one_another_are_merged_into_one_and_only_those() -> None:
    two = red("415-555-0132 415-555-0199")
    assert two.text == "[phone]" and dict(two.counts) == {P.PHONE: 2}  # both were found and counted; the text says it once
    assert red("415-555-0132 415-555-0199 415-555-0100").text == "[phone]"  # however many follow
    assert red("415-555-0132 and 415-555-0199").text == "[phone] and [phone]"  # words between them: nothing to merge
    assert red("kim@example.test 415-555-0132").text == "[email] [phone]"  # two kinds are not one


def test_a_pattern_with_a_named_group_replaces_only_that_group() -> None:
    assert red("my name is Tomi").text == "my name is [name]"  # the words around the name are kept
    assert red("MY NAME IS TOMI").text == "MY NAME IS [name]"  # case is ignored
    assert red("my password is hunter2, and my name is Sam").text == "my password is [secret], and my name is [name]"


def test_fullwidth_digits_and_invisible_characters_do_not_hide_a_number() -> None:
    assert red("４１５-５５５-０１３２").text == "[phone]"
    assert red("415-55​5-0132").text == "[phone]"
    assert red("４１１１ １１１１ １１１１ １１１１").text == "[card]"


def test_redaction_is_idempotent_and_leaves_the_rest_of_the_text_alone() -> None:
    once = red("Hi! I live at 12 Oak Street. Señor Müller waved!").text
    assert once == "Hi! I live at [address]. Señor Müller waved!"
    again = red(once)
    assert again.text == once and again.counts == ()


def test_the_configured_school_list_is_redacted_in_any_case() -> None:
    policy = default_policy(schools=("Moonlight Academy",))
    assert redact("i go to moonlight academy", policy).text == "i go to [school]"
    assert red("i go to moonlight academy").text == "i go to moonlight academy"  # unknown to the default policy


def test_a_school_is_redacted_for_a_minor_and_for_a_missing_audience_but_not_for_an_adult() -> None:
    text = "I go to Lakeside High School"
    assert red(text, audience=Audience.MINOR).text == "I go to [school]"
    assert red(text, audience=None).text == "I go to [school]"  # SAF-D32: a missing audience is read as the stricter
    adult = red(text, audience=Audience.ADULT)
    assert adult.text == text and adult.counts == ()
    # everything else is redacted for both audiences
    assert red("my pin is 4821", audience=Audience.ADULT).text == "my pin is [secret]"
    configured = default_policy(schools=("Moonlight Academy",))
    assert redact("moonlight academy", configured, Audience.ADULT).text == "moonlight academy"
    assert redact("moonlight academy", configured, Audience.MINOR).text == "[school]"


def test_an_adults_school_is_passed_over_and_every_kind_after_it_is_still_redacted() -> None:
    policy = minimal_policy()  # one invented rule per kind, in the order of `PiiCategory`: `school` is in the middle, not last
    text = "school-x and id_number-x and number-x"
    adult = redact(text, policy, Audience.ADULT)
    assert adult.text == f"school-x and {PLACEHOLDER[P.ID_NUMBER]} and {PLACEHOLDER[P.NUMBER]}"
    assert [category for category, _ in adult.counts] == [P.ID_NUMBER, P.NUMBER]
    minor = redact(text, policy, Audience.MINOR)
    assert minor.text == f"{PLACEHOLDER[P.SCHOOL]} and {PLACEHOLDER[P.ID_NUMBER]} and {PLACEHOLDER[P.NUMBER]}"
    assert [category for category, _ in minor.counts] == [P.SCHOOL, P.ID_NUMBER, P.NUMBER]


def test_the_result_never_shows_its_text_in_a_repr() -> None:
    result = red("I live at 12 Oak Street")
    assert "Oak" not in repr(result) and "[address]" not in repr(result)  # neither the words nor the redacted text
    assert "counts" in repr(result)


def test_there_is_no_pattern_for_another_language() -> None:
    from socratic_ai_tutor.safety.domain.rules_pii import PII

    patterns = [rule.pattern for _, rules in PII for rule in rules]
    assert patterns and not any(ord(ch) > 0x2FF for pattern in patterns for ch in pattern)  # English only (SAF-D5)
    assert {category for category, _ in PII} == set(P)
