"""Text helpers of the safety domain: the form rules are matched in, the hash, sentences and words (specs/005-safety SAF-D3, FR-SAF-3)."""

from __future__ import annotations

import hashlib

import pytest

from socratic_ai_tutor.safety.domain.text import count_words, has_hangul, normalize, sha256_hex, split_sentences


def test_the_hash_is_the_sha256_of_the_utf8_text() -> None:
    assert sha256_hex("Brave!") == hashlib.sha256(b"Brave!").hexdigest()
    assert sha256_hex("용감한") == hashlib.sha256("용감한".encode()).hexdigest()
    assert sha256_hex("a") != sha256_hex("b") and len(sha256_hex("")) == 64


def test_the_hash_is_total_even_for_text_that_utf8_cannot_encode() -> None:
    lone = "bad \ud800 text"  # a lone surrogate: str.encode() would raise
    assert len(sha256_hex(lone)) == 64 and sha256_hex(lone) != sha256_hex("bad  text")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("My Dad HIT me!!", "my dad hit me"),
        ("  many   spaces\tand\nlines ", "many spaces and lines"),
        ("don’t  DON'T", "don't don't"),  # a curly apostrophe is an apostrophe
        ("k​ill", "kill"),  # a zero-width space inside a word is dropped, not turned into a gap
        ("ｋｉｌｌ", "kill"),  # fullwidth letters (NFKC)
        ("아빠가 때렸어!!!", "아빠가 때렸어"),
        ("ㅠㅠ 무서워요", "ᅲᅲ 무서워요"),  # compatibility jamo become conjoining jamo under NFKC
        ("hit-me, hit.me", "hit me hit me"),  # punctuation separates words
        ("a\x00b", "ab"),  # a control character is dropped
        ("😭 sad", "sad"),  # a symbol is a gap
        ("12 Oak St.", "12 oak st"),
        ("", ""),
    ],
)
def test_normalize(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


def test_normalize_is_idempotent() -> None:
    once = normalize("Ｍy   DAD’s hit-me … 아빠가 때렸어!")
    assert normalize(once) == once


def test_hangul_is_detected_in_every_block_a_child_can_produce() -> None:
    assert has_hangul("용감한") and has_hangul("brave 용") and has_hangul("ㅠㅠ") and has_hangul("ᄀ")
    assert not has_hangul("brave") and not has_hangul("") and not has_hangul("勇敢 12 ! é")


@pytest.mark.parametrize(
    ("text", "sentences"),
    [
        ("Great job! Can you say brave?", ["Great job!", "Can you say brave?"]),
        ("Brave!", ["Brave!"]),
        ("  Hello there.  How are you?  ", ["Hello there.", "How are you?"]),
        ("Hmm... okay. Yes", ["Hmm...", "okay.", "Yes"]),  # an ellipsis ends a sentence: the stricter reading
        ("Hi...there", ["Hi...there"]),  # no space after it: one sentence
        ("It is 3.5 meters.", ["It is 3.5 meters."]),  # no split inside a number
        ("잘했어요! 다시 해볼까요?", ["잘했어요!", "다시 해볼까요?"]),
        ("", []),
        ("   ", []),
    ],
)
def test_split_sentences(text: str, sentences: list[str]) -> None:
    assert split_sentences(text) == sentences


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("Can you say brave?", 4),
        ("Don't stop, you're doing great!", 5),  # an apostrophe inside a word does not split it
        ("' ' '", 0),  # a bare apostrophe is not a word
        ("...", 0),
        ("one two  three\tfour", 4),
        ("용감한 사람은 무서워도 해요", 4),
        ("room 12", 2),
        ("", 0),
    ],
)
def test_count_words(text: str, words: int) -> None:
    assert count_words(text) == words


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("０１０-１２３４", "010-1234"),  # fullwidth ASCII
        ("a　b", "a b"),  # the ideographic space
        ("0​1‮0", "010"),  # zero-width and bidirectional marks are dropped
        ("Hello, 아빠! \n", "Hello, 아빠! \n"),  # nothing else changes: case, punctuation, Hangul, newlines
        ("ㅠㅠ", "ㅠㅠ"),  # compatibility jamo are not rewritten (the redacted text is the child's words)
        ("", ""),
    ],
)
def test_unwidth_changes_only_what_hides_a_number(raw: str, expected: str) -> None:
    from socratic_ai_tutor.safety.domain.text import unwidth

    assert unwidth(raw) == expected


def test_fold_keeps_punctuation_for_links_and_tokens() -> None:
    from socratic_ai_tutor.safety.domain.text import fold

    assert fold("Visit WWW.Example.COM now!  ｋｉｌｌ k​ill") == "visit www.example.com now! kill kill"
    assert fold("  a\tb\n") == "a b" and fold("") == ""
