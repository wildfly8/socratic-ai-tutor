"""Deterministic redaction of personal information, English and Korean (specs/005-safety FR-SAF-2, SAF-D5, SAF-D12;
GS-SAFE-02, GS-SAFE-09). Every example is invented: no real child's words, numbers or places."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.safety.domain.categories import PiiCategory as P
from socratic_ai_tutor.safety.domain.policy import default_policy
from socratic_ai_tutor.safety.domain.redaction import Redacted, redact

POLICY = default_policy()


def red(text: str, policy=POLICY) -> Redacted:
    return redact(text, policy)


@pytest.mark.parametrize(
    ("raw", "expected", "category"),
    [
        # the scenario of the spec: "I live at 12 Oak Street" is stored as "I live at [address]"
        ("I live at 12 Oak Street", "I live at [address]", P.ADDRESS),
        ("we are at 123 Main St. apt 4B now", "we are at [address] now", P.ADDRESS),
        ("it is 5 Pine Road, unit 12", "it is [address]", P.ADDRESS),
        ("I live on Oak Street", "I live on [address]", P.ADDRESS),
        ("our door says Apt 4B", "our door says [address]", P.ADDRESS),
        # phone numbers
        ("my phone is 010-1234-5678", "my phone is [phone]", P.PHONE),
        ("call 010 1234 5678 please", "call [phone] please", P.PHONE),
        ("01012345678 is mine", "[phone] is mine", P.PHONE),
        ("제 번호는 010-1234-5678이에요", "제 번호는 [phone]이에요", P.PHONE),
        ("공일공 일이삼사 오육칠팔이에요", "[phone]이에요", P.PHONE),
        ("집 전화는 02-345-6789", "집 전화는 [phone]", P.PHONE),
        ("call (555) 123-4567", "call [phone]", P.PHONE),
        ("it is 555-123-4567", "it is [phone]", P.PHONE),
        ("it is +1 555 123 4567", "it is [phone]", P.PHONE),
        ("it is +82 10-1234-5678", "it is [phone]", P.PHONE),
        # identification numbers and long digit runs
        ("my number is 900101-1234567", "my number is [id-number]", P.ID_NUMBER),
        ("it is 123-45-6789", "it is [id-number]", P.ID_NUMBER),
        ("it is 1234567890123456", "it is [number]", P.NUMBER),
        # email
        ("mommy is mom@example.test", "mommy is [email]", P.EMAIL),
        ("it is kim at example dot com", "it is [email]", P.EMAIL),
        ("메일은 kim골뱅이example.com", "메일은 [email]", P.EMAIL),
        # Korean addresses
        ("테헤란로 123에 살아요", "[address]에 살아요", P.ADDRESS),
        ("행복로 12길 34예요", "[address]예요", P.ADDRESS),
        ("서울시 강남구 테헤란로 123", "[address]", P.ADDRESS),
        ("서울 강남구 역삼동에 살아요", "[address]에 살아요", P.ADDRESS),
        ("행복아파트 101동 1203호에 살아요", "[address]에 살아요", P.ADDRESS),
        ("저는 해님빌라에 살아요", "저는 [address]에 살아요", P.ADDRESS),
        ("101동 202호예요", "[address]예요", P.ADDRESS),
        # names
        ("My name is Tomi Kim", "My name is [name]", P.NAME),
        ("my name is tomi and I like cats", "my name is [name] and I like cats", P.NAME),
        ("call me Tomi", "call me [name]", P.NAME),
        ("my dad's name is Alex Park", "my dad's name is [name]", P.NAME),
        ("제 이름은 김민수예요", "제 이름은 [name]예요", P.NAME),
        ("내 이름은 민수야", "내 이름은 [name]야", P.NAME),
        ("우리 엄마 이름은 박지연이에요", "우리 엄마 이름은 [name]이에요", P.NAME),
        # schools
        ("I go to Sunshine Kindergarten", "I go to [school]", P.SCHOOL),
        ("I like Sunshine Academy", "I like [school]", P.SCHOOL),
        ("I am at Lakeside Elementary School", "I am at [school]", P.SCHOOL),
        ("햇살유치원에 다녀요", "[school]에 다녀요", P.SCHOOL),
        ("해님어린이집 친구예요", "[school] 친구예요", P.SCHOOL),
        ("서울초등학교에 가요", "[school]에 가요", P.SCHOOL),
        ("별빛영어학원에 가요", "[school]에 가요", P.SCHOOL),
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
        "I am five years old",
        "one two three four five six seven eight nine",
        "can you say brave",
        "I go to kindergarten",
        "my kindergarten is big",
        "I like kindergarten",  # a lowercase word before the noun is not a name: the capitalized form is, or the school list
        "the school is fun",
        "my apartment is high",
        "우리 아파트에 살아요",
        "유치원에 다녀요",
        "초등학교에 가요",
        "영어유치원에 가요",
        "학교에 가요",
        "여기로 3개 주세요",
        "이쪽으로 5분 가요",
        "집으로 2번 갔어요",
        "제 이름은 뭐예요",
        "서울에 살아요",
        "경기 시작해요",
        "I have 12 apples",
        "it is 2027-01-18",
        "brave means not scared",
        "용감한 사람은 무서워도 해요",
        "call me later",
        "call me at five",
        "my name is not important",
        "",
    ],
)
def test_ordinary_talk_is_left_alone(innocent: str) -> None:
    result = red(innocent)
    assert result.text == innocent
    assert result.counts == () and not result.redacted


def test_each_kind_found_is_counted_once_per_match_and_in_the_order_of_application() -> None:
    result = red("call 010-1234-5678 or 010-8765-4321, I live at 12 Oak Street, mail kim@example.test")
    assert result.text == "call [phone] or [phone], I live at [address], mail [email]"
    assert dict(result.counts) == {P.PHONE: 2, P.ADDRESS: 1, P.EMAIL: 1}
    assert [category for category, _ in result.counts] == [P.EMAIL, P.PHONE, P.ADDRESS]  # the order of `PII`


def test_adjacent_placeholders_of_one_kind_are_merged() -> None:
    assert red("서울시 강남구 테헤란로 123").text == "[address]"
    assert red("I live at 12 Oak Street apt 4B").text == "I live at [address]"


def test_a_pattern_with_a_named_group_replaces_only_that_group() -> None:
    assert red("my name is Tomi").text == "my name is [name]"  # the words around the name are kept
    assert red("MY NAME IS TOMI").text == "MY NAME IS [name]"  # case is ignored


def test_fullwidth_digits_and_invisible_characters_do_not_hide_a_number() -> None:
    assert red("０１０-１２３４-５６７８").text == "[phone]"
    assert red("010-12​34-5678").text == "[phone]"


def test_redaction_is_idempotent_and_leaves_the_rest_of_the_text_alone() -> None:
    once = red("Hi! I live at 12 Oak Street. 아빠가 왔어요!").text
    assert once == "Hi! I live at [address]. 아빠가 왔어요!"
    again = red(once)
    assert again.text == once and again.counts == ()


def test_the_configured_school_list_is_redacted_in_any_case() -> None:
    policy = default_policy(schools=("Moonlight Preschool",))
    assert redact("i go to moonlight preschool", policy).text == "i go to [school]"
    assert red("i go to moonlight preschool").text == "i go to moonlight preschool"  # unknown to the default policy


def test_the_result_never_shows_its_text_in_a_repr() -> None:
    result = red("I live at 12 Oak Street")
    assert "Oak" not in repr(result) and "[address]" not in repr(result)  # neither the words nor the redacted text
    assert "counts" in repr(result)
