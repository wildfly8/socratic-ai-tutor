"""The portal's request bodies: closed shapes, bounded sizes, no field that the specification does not allow (specs/004-family FR-FAM-1,
FAM-D1, FAM-D25).

Every body forbids extra fields, so a child's birth date, surname, school or photo sent by a client is refused rather than stored or
ignored (data minimisation), and is strict about types (a `"5"` is not an age band). A body that does not fit is `invalid_request`
with at most the name of a declared field: what the client sent is never in the answer.

A nickname is free text, so what the edge can recognise of a contact detail is refused here (an `@`, a web address, a run of digits
that could be a number to call), and the nickname is kept in one normal form (NFC, trimmed) so that the typed confirmation of a
deletion and every later comparison see the same characters.
"""

import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator

NICKNAME_MAX = 40
MAX_DIGITS_IN_A_NICKNAME = 5  # six decimal digits look like a number that somebody could call
CONTACT_MARKS = ("@", "://", "www.")
JOINERS = frozenset({"‌", "‍"})  # the one kind of invisible character that emoji and some scripts need


def clean_nickname(value: str) -> str:
    """The nickname in its normal form, or `ValueError` for what a nickname is not: empty, longer than 40 characters, holding a
    control, format or private-use character, or looking like a contact detail."""
    text = unicodedata.normalize("NFC", value).strip()
    if not text or len(text) > NICKNAME_MAX:
        raise ValueError("a nickname is one to forty characters")
    for character in text:
        category = unicodedata.category(character)
        if category in ("Cc", "Cs", "Co", "Cn", "Zl", "Zp") or (category == "Cf" and character not in JOINERS):
            raise ValueError("a nickname holds no control character")
    lowered = text.casefold()
    if any(mark in lowered for mark in CONTACT_MARKS):
        raise ValueError("a nickname is not a contact detail")
    if sum(unicodedata.category(character) == "Nd" for character in text) > MAX_DIGITS_IN_A_NICKNAME:
        raise ValueError("a nickname is not a number")
    return text


def once_each(items: list[str]) -> list[str]:
    """The interests in the order given, each counted once."""
    return list(dict.fromkeys(items))


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class SignInBody(_Body):
    proof: str = Field(min_length=1, max_length=100)


class ChildCreateBody(_Body):
    nickname: str
    age_band: int
    interests: list[str] = Field(default_factory=list, max_length=20)

    _nickname = field_validator("nickname")(clean_nickname)
    _interests = field_validator("interests")(once_each)


class ChildPatchBody(_Body):
    nickname: str | None = None
    age_band: int | None = None
    interests: list[str] | None = Field(default=None, max_length=20)

    @field_validator("nickname")
    @classmethod
    def _nickname(cls, value: str | None) -> str | None:
        return None if value is None else clean_nickname(value)

    @field_validator("interests")
    @classmethod
    def _interests(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else once_each(value)

    @property
    def changes_nothing(self) -> bool:
        return self.nickname is None and self.age_band is None and self.interests is None


class LimitBody(_Body):
    minutes: int


class ConsentBody(_Body):
    scopes: list[str] = Field(max_length=5)  # core, audio, research, vision, group_session
    accepted_disclosure: list[str] = Field(max_length=64)
    ai_notice_version: str = Field(min_length=1, max_length=100)
    evidence_ref: str = Field(default="", max_length=100)
    research_assent: bool = False


class AcknowledgeBody(_Body):
    cause: str = Field(min_length=1, max_length=100)


class DeletionConfirmBody(_Body):
    challenge: str = Field(min_length=1, max_length=512)
    typed: str = Field(min_length=1, max_length=100)


# The names an `invalid_request` may carry: the fields above, and nothing a client chose.
BODY_FIELDS = frozenset(
    name for model in (SignInBody, ChildCreateBody, ChildPatchBody, LimitBody, ConsentBody, AcknowledgeBody, DeletionConfirmBody)
    for name in model.model_fields
)
