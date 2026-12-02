"""The guardian-facing legal texts of the parent portal: one catalog, every text a draft (specs/004-family FAM-Q3, FAM-Q6, FAM-D12).

The consent texts and the AI notice are the owner's and counsel's to decide. Until they do, the words here are provisional
drafts written to show the screens' structure and to be replaced: each text carries `draft=True`, the API passes the flag on so
that every screen marks the text as a draft, and `refuse_draft_texts` stops the build that serves a production profile while
any draft is in the catalog (a configuration check, `http_portal.configuration_problems`). Approving a text is one edit of
this file: the owner's wording, `draft=False`. The catalog is the only place in the portal where such a text is written; the
web client's own message catalog holds screen furniture (buttons, labels, errors) and no consent wording.

What is not here on purpose: the processor disclosure. The consent screen shows exactly the rows that the processor registry
gives (processor, legal entity, region, purpose, data categories); this module writes no claim about any processor (FAM-D11).
The retention of each entry is not shown either: the registry has no such field yet and retention awaits counsel (FAM-D8, FAM-Q3).

The AI notice has a version, which is the hash of its words: a guardian who read an older wording is asked to read the current
one before consenting (`ConsentService` refuses `ai-notice-not-shown`), so changing the notice can never go unnoticed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

LANGUAGES = ("ko", "en")  # Korean first, English second


@dataclass(frozen=True)
class TextBody:
    """One text in one language: a title and paragraphs."""

    title: str
    paragraphs: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.title.strip() or not self.paragraphs or any(not p.strip() for p in self.paragraphs):
            raise ValueError("a text has a title and non-empty paragraphs")


@dataclass(frozen=True)
class PortalText:
    text_id: str
    ko: TextBody
    en: TextBody
    draft: bool = True  # every text is a draft until the owner's wording replaces it and says otherwise

    def body(self, language: str) -> TextBody:
        if language == "ko":
            return self.ko
        if language == "en":
            return self.en
        raise ValueError("the language is ko or en")


AI_NOTICE = "ai_notice"

_TEXTS = (
    PortalText(
        AI_NOTICE,
        TextBody(
            "AI 튜터 안내",
            (
                "이 서비스의 선생님은 사람이 아니라 AI(인공지능) 시스템입니다. 아이와 음성으로 짧은 영어 단어 수업을 합니다.",
                "수업의 진행 순서는 정해진 교육 규칙을 따릅니다. 튜터가 하는 말은 언어 모델이 작성하며, "
                "아이가 듣기 전에 안전 검사를 거칩니다.",
                "튜터는 아이의 학습을 학교나 공식적인 목적으로 평가하거나 점수를 매기지 않습니다.",
                "튜터는 자신이 사람이라고 말하지 않고, 아이에게 개인정보를 묻지 않으며, 광고를 하거나 다른 곳으로 안내하지 않고, "
                "어른에게 비밀로 하라고 말하지 않습니다. 아이가 그만하고 싶다고 하면 바로 멈춥니다.",
            ),
        ),
        TextBody(
            "About the AI tutor",
            (
                "The tutor your child talks to is an AI (artificial intelligence) system, not a person. It holds short spoken English "
                "vocabulary lessons with your child.",
                "The order of a lesson follows fixed teaching rules. The tutor's words are written by a language model and are checked "
                "for safety before your child hears them.",
                "The tutor does not grade or score your child for any school or official purpose.",
                "The tutor never says it is a person, never asks your child for personal information, never advertises or sends your "
                "child to other places, and never asks your child to keep a secret from a grown-up. If your child says they want to "
                "stop, the lesson stops.",
            ),
        ),
    ),
    PortalText(
        "consent_intro",
        TextBody(
            "보호자 동의",
            (
                "아이가 수업을 시작하려면 법정대리인(보호자)의 동의가 필요합니다.",
                "동의는 아이별로, 항목별로 따로 하며 언제든지 철회할 수 있습니다.",
                "꼭 필요한 항목인 '수업'에 동의하지 않으면 수업을 시작할 수 없습니다.",
            ),
        ),
        TextBody(
            "Guardian consent",
            (
                "A parent or legal guardian must give consent before your child can start a lesson.",
                "Consent is given for each child and for each item separately, and you can withdraw it at any time.",
                "Without the required item, Lessons, no lesson can start.",
            ),
        ),
    ),
    PortalText(
        "consent_core",
        TextBody(
            "수업 (필수)",
            (
                "아이의 목소리를 글자로 바꾸고, 튜터의 대답을 만들어 들려주는 데 필요한 정보를 처리합니다. "
                "이 동의가 없으면 수업을 할 수 없습니다.",
            ),
        ),
        TextBody(
            "Lessons (required)",
            (
                "Your child's voice is turned into text, and the tutor's reply is written and spoken. This needs the information "
                "handled by the services listed below. Without this consent no lesson can take place.",
            ),
        ),
    ),
    PortalText(
        "consent_audio",
        TextBody(
            "음성 녹음 보관 (선택)",
            ("아이의 음성 녹음은 기본적으로 저장하지 않습니다. 이 항목에 동의하시면 품질 점검을 위해 음성 녹음을 보관할 수 있습니다.",),
        ),
        TextBody(
            "Keeping audio recordings (optional)",
            ("Your child's audio is not stored by default. If you agree to this item, recordings may be kept for quality review.",),
        ),
    ),
    PortalText(
        "consent_research",
        TextBody(
            "연구 참여 (선택)",
            (
                "시범 운영 연구에 참여하는 항목입니다. 아이가 이해할 수 있는 말로 설명해 주시고, 아이가 동의한 경우에만 선택해 주세요.",
            ),
        ),
        TextBody(
            "Research participation (optional)",
            (
                "This item is for taking part in the pilot study. Please explain it to your child in words they understand, and select "
                "it only if your child has agreed.",
            ),
        ),
    ),
    PortalText(
        "consent_group_session",
        TextBody(
            "그룹 수업 (선택)",
            (
                "아이가 선생님과 다른 친구들이 함께하는 화상 그룹 수업에 참여하면, 아이의 목소리가 같은 수업의 다른 친구들에게 들리고 "
                "AI 도우미 '루미'가 아이의 말을 글자로 바꾸어 대답할 수 있습니다. 이 항목은 '수업'과 별도이며, 선택하지 않으면 아이는 "
                "그룹 수업에 참여하지 않습니다. 언제든지 이 항목만 따로 철회할 수 있습니다.",
            ),
        ),
        TextBody(
            "Group classes (optional)",
            (
                "If your child joins a live video class with a teacher and other children, the other children in the class can hear your "
                "child, and the AI helper Lumi may turn your child's words into text and answer. This item is separate from Lessons; if "
                "you do not select it, your child does not take part in group classes. You can withdraw this item on its own at any time.",
            ),
        ),
    ),
    PortalText(
        "classmate_notice",
        TextBody(
            "같은 수업의 다른 친구들에 대한 안내",
            (
                "그룹 수업에서는 같은 수업의 다른 아이들도 아이의 목소리를 듣고, 아이도 다른 아이들의 목소리를 듣습니다.",
                "같은 기기를 함께 쓰는 형제자매나 곁에 있는 어른의 목소리는 이 동의에 포함되지 않습니다. "
                "동의한 아이의 목소리만 루미가 듣고 대답하도록 설정됩니다.",
            ),
        ),
        TextBody(
            "About the other children in the class",
            (
                "In a group class the other children in the class can hear your child, and your child can hear them.",
                "The voice of a brother or sister who shares the device, or of a grown-up beside your child, is not covered by this "
                "consent. Lumi is set up to listen to and answer only the children whose guardians have consented.",
            ),
        ),
    ),
    PortalText(
        "class_disclosure_note",
        TextBody(
            "그룹 수업의 처리 업체",
            (
                "그룹 수업에 쓰이는 화상 회의 및 음성 처리 업체는 공개되는 대로 아래 목록에 표시됩니다. "
                "목록이 바뀌면 다시 동의를 요청합니다.",
            ),
        ),
        TextBody(
            "Companies used for group classes",
            (
                "The video-conference and speech-processing companies used for group classes will be shown in the list below once they "
                "are published. If the list changes, you will be asked to consent again.",
            ),
        ),
    ),
    PortalText(
        "child_assent",
        TextBody(
            "아이에게 읽어 주세요",
            (
                "너는 사람 선생님이 아니라 AI 친구와 영어 단어를 배워 볼 거예요. 네가 말한 것이 연구에 쓰일 수도 있어요. "
                "싫으면 안 해도 괜찮아요.",
            ),
        ),
        TextBody(
            "Please read this to your child",
            (
                "You will learn English words with an AI friend, not a person. What you say may help with a study. "
                "It is okay to say no.",
            ),
        ),
    ),
    PortalText(
        "data_minimisation",
        TextBody(
            "저장하는 아이 정보",
            ("아이의 별명, 연령대(4~6세), 고른 관심사만 저장합니다. 실명, 생년월일, 주소, 사진은 받지 않습니다.",),
        ),
        TextBody(
            "What is kept about your child",
            (
                "Only a nickname, an age band (4 to 6) and the interests you choose are kept. A real name, birth date, address or "
                "photo is not asked for.",
            ),
        ),
    ),
    PortalText(
        "disclosure_intro",
        TextBody(
            "처리 업체와 국가",
            (
                "아래는 선택한 항목에서 아이의 정보를 처리하는 업체, 국가, 목적과 정보의 종류입니다. 동의하기 전에 모두 읽어 주세요. "
                "목록이 바뀌면 다시 동의를 요청합니다.",
            ),
        ),
        TextBody(
            "Companies and countries",
            (
                "Below are the companies, countries, purposes and kinds of information involved in handling your child's information "
                "for the items you selected. Please read them all before you agree. If the list changes, you will be asked to consent "
                "again.",
            ),
        ),
    ),
    PortalText(
        "form_reference_help",
        TextBody(
            "서명한 동의서 확인 번호",
            ("아크아카데미를 통해 제출한 서명 동의서에 적힌 확인 번호를 입력해 주세요.",),
        ),
        TextBody(
            "Signed consent form reference",
            ("Enter the reference on the signed consent form that you handed in through Ark Academy.",),
        ),
    ),
    PortalText(
        "revocation_info",
        TextBody(
            "동의 철회",
            (
                "동의를 철회하면 진행 중인 수업이 끝나고, 그 뒤로 아이에 대한 정보는 더 저장되지 않습니다. "
                "이미 저장된 정보를 지우려면 삭제를 요청해 주세요.",
            ),
        ),
        TextBody(
            "Withdrawing consent",
            (
                "When you withdraw consent, a lesson in progress ends and nothing more is stored about your child. To remove "
                "information that is already stored, please request deletion.",
            ),
        ),
    ),
    PortalText(
        "deletion_info",
        TextBody(
            "삭제 요청",
            ("삭제를 요청하면 아이의 수업이 바로 중단되고, 7일 안에 모든 저장소에서 아이의 정보가 삭제됩니다. 삭제는 되돌릴 수 없습니다.",),
        ),
        TextBody(
            "Deletion request",
            (
                "When you request deletion, your child's lessons stop at once and your child's information is removed from every "
                "store within 7 days. Deletion cannot be undone.",
            ),
        ),
    ),
    PortalText(
        "safety_notice",
        TextBody(
            "안전 알림 확인",
            (
                "수업 중 보호자가 알아야 할 일이 있어 튜터가 수업을 멈췄습니다. "
                "이 알림을 읽었다고 확인하기 전에는 새 수업을 시작할 수 없습니다.",
                "이 알림은 아이에 대한 판단이 아닙니다.",
            ),
        ),
        TextBody(
            "Safety notice",
            (
                "During a lesson something came up that a grown-up should know about, so the tutor stopped the lesson. No new lesson "
                "can start until you confirm that you have read this notice.",
                "This notice is not a judgement about your child.",
            ),
        ),
    ),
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
        """The AI notice's version: the hash of its words in both languages, marked while it is a draft."""
        notice = self._texts[AI_NOTICE]
        words = {language: [notice.body(language).title, *notice.body(language).paragraphs] for language in LANGUAGES}
        digest = hashlib.sha256(json.dumps(words, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
        return f"ai-notice-draft-{digest}" if notice.draft else f"ai-notice-{digest}"

    def as_json(self) -> dict[str, object]:
        return {
            "ai_notice_version": self.current_version(),
            "draft": bool(self.draft_ids()),
            "texts": {
                text_id: {
                    "draft": text.draft,
                    **{language: {"title": text.body(language).title, "paragraphs": list(text.body(language).paragraphs)}
                       for language in LANGUAGES},
                }
                for text_id, text in sorted(self._texts.items())
            },
        }


def refuse_draft_texts(catalog: PortalTextCatalog) -> None:
    """The check of the production profile: it serves no text that is still a draft (FAM-Q3, FAM-Q6)."""
    drafts = catalog.draft_ids()
    if drafts:
        raise DraftTextsInProduction(drafts)
