"""The legal and notice texts of the portal: one catalog, English only, every text a draft (specs/004-family FAM-D12, FAM-D22, FAM-Q18).

The consent texts, the AI notice, the declarations and the safety notice are the owner's and counsel's to decide. Until they do, the
words here are PROVISIONAL drafts written to show the screens' structure and to be replaced: each text carries `draft=True`, the API
passes the flag on so that every screen marks the text as a draft, and a production profile is refused while any draft is in the
catalog (`http_portal.configuration_problems`). Approving a text is one edit of this file: the owner's wording, `draft=False` (T138).
The catalog is the only place in the portal where such a text is written; the web client's own message catalog holds screen
furniture (buttons, labels, errors) and no consent wording.

What is not here on purpose: the processor disclosure. The consent screen shows exactly the rows that the processor registry gives
(processor, legal entity, region, purpose, data categories, and the retention once the registry has the column); this module writes no
claim about any processor (FAM-D11), no price and no offer.

The AI notice has a version, which is the hash of its words: an account holder who read an older wording is asked to read the
current one before consenting (`ConsentService` refuses `ai-notice-not-shown`), so changing the notice can never go unnoticed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class PortalText:
    text_id: str
    title: str
    paragraphs: tuple[str, ...]
    draft: bool = True  # every text is a draft until the owner's wording replaces it and says otherwise

    def __post_init__(self) -> None:
        if not self.text_id.strip() or not self.title.strip() or not self.paragraphs or any(not p.strip() for p in self.paragraphs):
            raise ValueError("a text has an id, a title and non-empty paragraphs")


AI_NOTICE = "ai_notice"

_TEXTS = (
    PortalText(AI_NOTICE, "About the AI tutor", (
        "The tutor you talk to is an AI (artificial intelligence) system, not a person. It helps you learn by asking questions and "
        "talking things through, in short sessions.",
        "What the tutor says is written by a language model and is checked for safety before you hear or read it. The order of a "
        "session follows fixed teaching rules.",
        "The tutor does not grade you and gives no score for school or for any official purpose.",
        "The tutor never says that it is a person, does not ask you for personal information, does not advertise or send you "
        "somewhere else, and does not ask you to keep secrets. If you want to stop, it stops.",
    )),
    PortalText("consent_intro_adult", "Your consent", (
        "You are asking to use the tutor for yourself, so the consent is yours. Read each part below. You agree to the required part "
        "and you choose the optional parts one by one.",
        "You can change your choices or withdraw your consent at any time in your settings.",
    )),
    PortalText("consent_intro_guardian", "Guardian consent", (
        "The learner is under 18, so a parent or guardian gives the consent. Read each part below. You agree to the required part "
        "and you choose the optional parts one by one.",
        "You can change your choices or withdraw your consent at any time in this portal. Withdrawing ends any running session.",
    )),
    PortalText("consent_core", "Sessions (required)", (
        "To hold a session, the tutor needs the learner's words, typed or spoken, to be processed by the services named under "
        "Companies and countries.",
        "Without this consent no session can start.",
    )),
    PortalText("consent_audio", "Keeping audio recordings (optional)", (
        "If you agree, the audio of sessions is kept so that it can be listened to again for quality and safety reviews.",
        "This is optional: the tutor works without it. How long recordings are kept will be stated here once it is decided.",
    )),
    PortalText("consent_research", "Research participation (optional)", (
        "If you agree, what happens in sessions may be used, without the learner's name, to study whether the tutor helps people learn.",
        "This is optional and separate from the sessions. For a learner under 18 the learner is asked as well, and both must agree.",
    )),
    PortalText("minor_assent", "For the learner to read", (
        "A parent or guardian decides whether you may use the tutor. You are asked about the research part too, and you can say no.",
        "The tutor is an AI, not a person. If something feels wrong or you want to stop, stop and tell a trusted adult.",
    )),
    PortalText("data_minimisation", "What is kept", (
        "The account keeps a nickname, an age band, a place and a time zone. It never keeps a birth date, a surname, a school or a photo.",
        "A parent or guardian's contact is kept to send safety notices. An adult's own contact is kept for the same purpose.",
    )),
    PortalText("disclosure_intro", "Companies and countries", (
        "These are the companies that process data for the tutor, the country where each does so, and what each is for. "
        "The list is the one in force today.",
        "If the list changes, you are asked again before sessions continue.",
    )),
    PortalText("declaration_help", "Age band, place and time zone", (
        "You tell us an age band (13 to 17, or 18 and over), your country, and your time zone. You never give a birth date.",
        "What you tell us is taken as given and is not checked. The place decides which rules apply to you, and the time zone decides "
        "when your day starts and ends for the daily limit.",
    )),
    PortalText("under_13_refusal", "This service is not for learners under 13", (
        "The tutor is not available to anyone under 13. Nothing has been saved.",
        "If you chose the wrong age band by mistake, you can go back and choose again.",
    )),
    PortalText("not_open_yet", "Sign-up is not open here yet", (
        "Sign-up is not open for this age band or place yet. Nothing has been saved.",
    )),
    PortalText("verification_help", "How a guardian's consent is confirmed", (
        "A guardian's consent is confirmed once, before sessions start. The confirmation reference is kept; the evidence itself is not "
        "stored here.",
    )),
    PortalText("revocation_info", "Withdrawing consent", (
        "You can withdraw consent at any time. A session that is running ends, and no new session can start until consent is given again.",
        "Withdrawing does not delete anything by itself. To delete everything, use the deletion request.",
    )),
    PortalText("deletion_info", "Deleting an account", (
        "A deletion request closes the account at once and removes the learner's data from every part of the service within the period "
        "shown on the screen. It cannot be undone.",
        "To confirm, you type the learner's nickname.",
    )),
    PortalText("safety_notice", "Safety notice", (
        "Sometimes the tutor changes the subject, or ends the session, because of something that was said. This notice tells you that it "
        "happened. It does not repeat what was said.",
        "If you or someone you know may be in danger, contact your local emergency number or a crisis line in your country. "
        "A list of resources for each country will be added here.",
        "Read this notice before you confirm. Sessions can start again after you do.",
    )),
)

TEXT_CATALOG: Mapping[str, PortalText] = MappingProxyType({text.text_id: text for text in _TEXTS})


class DraftTextsInProduction(Exception):
    """A production profile was about to serve a text that is still a draft. `text_ids` name the texts, never their words."""

    def __init__(self, text_ids: tuple[str, ...]) -> None:
        super().__init__("draft texts in a production profile: " + ", ".join(text_ids))
        self.text_ids = text_ids


class PortalTextCatalog:
    """The catalog as the portal serves it, and the `NoticeCatalog` of the consent flow (`current_version`)."""

    def __init__(self, texts: Mapping[str, PortalText] = TEXT_CATALOG) -> None:
        if AI_NOTICE not in texts or any(key != text.text_id for key, text in texts.items()):
            raise ValueError("the catalog holds the AI notice, and each text under its own id")
        self._texts = MappingProxyType(dict(texts))

    @property
    def texts(self) -> Mapping[str, PortalText]:
        return self._texts

    def draft_ids(self) -> tuple[str, ...]:
        return tuple(sorted(text_id for text_id, text in self._texts.items() if text.draft))

    def current_version(self) -> str:
        """The AI notice's version: the hash of its words, marked while it is a draft."""
        notice = self._texts[AI_NOTICE]
        digest = hashlib.sha256(json.dumps([notice.title, *notice.paragraphs], ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
        return f"ai-notice-draft-{digest}" if notice.draft else f"ai-notice-{digest}"

    def as_json(self) -> dict[str, object]:
        return {
            "ai_notice_version": self.current_version(),
            "draft": bool(self.draft_ids()),
            "texts": {text_id: {"draft": text.draft, "title": text.title, "paragraphs": list(text.paragraphs)}
                      for text_id, text in sorted(self._texts.items())},
        }


def refuse_draft_texts(catalog: PortalTextCatalog) -> None:
    """The check of the production profile: it serves no text that is still a draft (FAM-Q3, FAM-Q18)."""
    drafts = catalog.draft_ids()
    if drafts:
        raise DraftTextsInProduction(drafts)
