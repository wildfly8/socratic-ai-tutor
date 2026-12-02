"""A child's words, a nickname and a spoken text never reach a `repr` or an exception message (constitution I, VIII; docs/implementing-a-context.md)."""

from __future__ import annotations

import pytest

from arkacademy.facilitation.contracts import encode_event
from arkacademy.facilitation.domain import TeacherActionKind
from arkacademy.shared.childdata import ChildDataError
from tests.property.facilitation.factories import Class, at, running

SECRET = "zorblax-secret-words"


def test_no_event_and_no_state_shows_a_childs_words_a_nickname_or_a_spoken_text_in_its_repr() -> None:
    c = running(2)
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.say()
    c.say()
    c.ok_speech("main", "u1", "c1", text=SECRET)
    c.credit("main", "c1", "u1")
    c.say()
    for event in c.log:
        assert SECRET not in repr(event) and "Kid1" not in repr(event) and "Kid2" not in repr(event)
    shown = repr(c.s)
    assert SECRET not in shown and "Kid1" not in shown and "Welcome" not in shown and "Take your time" not in shown
    observed = next(e for e in c.log if type(e).__name__ == "SpeechObserved")
    assert SECRET in str(encode_event(observed).payload)  # the codec keeps the redacted words of a known child, on purpose


def test_a_nickname_cannot_be_turned_into_text_by_accident() -> None:
    c = Class()
    c.admit("c1")
    nickname = c.s.participants["c1"].nickname
    with pytest.raises(ChildDataError):
        str(nickname)
    with pytest.raises(ChildDataError):
        f"{nickname}"
    assert nickname.reveal() == "Kid1" and at(0) == at(0)
