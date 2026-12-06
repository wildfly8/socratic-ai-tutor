"""The portal's request bodies: closed shapes, bounded sizes, no field that the specification does not allow (specs/004-family FR-FAM-1,
FAM-D1, FAM-D25, FAM-D34).

Every body forbids extra fields, so a birth date, a surname, a school or a photo sent by a client is refused rather than stored or
ignored (data minimisation: an age is declared as a band, never as a date or a number), and is strict about types (a `18` is not an age
band). A body that does not fit is `invalid_request` with at most the name of a declared field: what the client sent is never in the
answer.

A nickname is free text, so what the edge can recognise of a contact detail is refused here (an `@`, a web address, a run of digits
that could be a number to call), and the nickname is kept in one normal form (NFC, trimmed) so that the typed confirmation of a
deletion and every later comparison see the same characters. A contact (an adult's own, or a guardian's) is the one place where an
address is meant to be typed: it is a bounded text that the domain's guarded types take.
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


def clean_text(value: str) -> str:
    """A bounded text without control characters, trimmed: a contact address or a channel."""
    text = unicodedata.normalize("NFC", value).strip()
    if not text or any(unicodedata.category(character).startswith("C") for character in text):
        raise ValueError("a text holds no control character")
    return text


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class SignInBody(_Body):
    proof: str = Field(min_length=1, max_length=100)


class InvitationCodeBody(_Body):
    code: str = Field(min_length=1, max_length=32)


class Declaration(_Body):
    """What a person declares when they enrol (FAM-D34): an age band, a jurisdiction and a time zone, never a birth date."""

    age_band: str = Field(min_length=1, max_length=20)
    jurisdiction: str = Field(min_length=1, max_length=10)
    time_zone: str | None = Field(default=None, min_length=1, max_length=64)


class AdultEnrolBody(Declaration):
    nickname: str
    channel: str = Field(min_length=1, max_length=40)  # the adult's own notice channel (the product reads notices to them in the product)
    contact: str = Field(min_length=3, max_length=254)

    _nickname = field_validator("nickname")(clean_nickname)
    _channel = field_validator("channel")(clean_text)
    _contact = field_validator("contact")(clean_text)


class HouseholdEnrolBody(Declaration):
    """A guardian signs up and declares the first minor: the declaration is checked before the guardian's contact is kept."""

    nickname: str
    channel: str = Field(min_length=1, max_length=40)
    guardian_contact: str = Field(min_length=3, max_length=254)

    _nickname = field_validator("nickname")(clean_nickname)
    _channel = field_validator("channel")(clean_text)
    _contact = field_validator("guardian_contact")(clean_text)


class MinorCreateBody(Declaration):
    nickname: str

    _nickname = field_validator("nickname")(clean_nickname)


class MinorPatchBody(_Body):
    """What a guardian may change of a minor's profile; the band and the jurisdiction are fixed (FAM-D36)."""

    nickname: str | None = None
    time_zone: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("nickname")
    @classmethod
    def _nickname(cls, value: str | None) -> str | None:
        return None if value is None else clean_nickname(value)

    @property
    def changes_nothing(self) -> bool:
        return self.nickname is None and self.time_zone is None


class OwnPatchBody(MinorPatchBody):
    """What an adult may change of their own profile: the same, and their contact (both parts or neither)."""

    channel: str | None = Field(default=None, min_length=1, max_length=40)
    contact: str | None = Field(default=None, min_length=3, max_length=254)

    @field_validator("channel", "contact")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        return None if value is None else clean_text(value)

    @property
    def changes_nothing(self) -> bool:
        return super().changes_nothing and self.channel is None and self.contact is None

    @property
    def contact_is_whole(self) -> bool:
        return (self.channel is None) == (self.contact is None)


class LimitBody(_Body):
    minutes: int


class ConsentBody(_Body):
    scopes: list[str] = Field(max_length=4)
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
    name for model in (SignInBody, InvitationCodeBody, AdultEnrolBody, HouseholdEnrolBody, MinorCreateBody, OwnPatchBody, LimitBody,
                       ConsentBody, AcknowledgeBody, DeletionConfirmBody)
    for name in model.model_fields
)
