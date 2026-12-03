"""The guardian's text: fixed Korean and English templates over the typed fields of a report (specs/002-learner-progress LRN-D6,
LRN-I4 S4.3, FR-LRN-6).

Every line is a template from the closed catalogue `TEXT`, filled only from typed fields: a name the portal passes, dates,
counts and the words' labels. There is no free-text slot and no model on this path. A report states facts and nothing else: no
feeling, attention, effort, frustration, comparison, score, streak or praise. The wording is provisional until the owner and the lead
educator review it (LRN-Q2).
"""

from __future__ import annotations

from collections.abc import Mapping

from socratic_ai_tutor.progress.contracts import GuardianReportView
from socratic_ai_tutor.shared.childdata import Nickname

TEXT: dict[str, dict[str, str]] = {
    "en": {
        "title_named": "{name}'s English progress",
        "title": "Your child's English progress",
        "period": "Period: {start} to {end}",
        "met": "Words met: {count}",
        "recalled": "Words recalled on their own: {count}",
        "mastered": "Words mastered: {count}",
        "dated": "- {word} ({day})",
        "undated": "- {word}",
        "lessons": "Lessons completed: {count}",
        "minutes": "Active minutes: {count}",
        "nothing": "Nothing has been recorded yet.",
        "footer": "This shows only what the lessons recorded.",
    },
    "ko": {
        "title_named": "{name}의 영어 학습 현황",
        "title": "자녀의 영어 학습 현황",
        "period": "기간: {start} ~ {end}",
        "met": "만난 단어: {count}개",
        "recalled": "스스로 떠올린 단어: {count}개",
        "mastered": "익힌 단어: {count}개",
        "dated": "- {word} ({day})",
        "undated": "- {word}",
        "lessons": "완료한 수업: {count}회",
        "minutes": "학습 시간: {count}분",
        "nothing": "아직 기록된 내용이 없습니다.",
        "footer": "수업에서 기록된 내용만 보여 드립니다.",
    },
}


class UnknownLanguage(ValueError):
    pass


class MissingWordLabel(ValueError):
    """A word of the report has no label: the text is not made rather than showing an opaque id to a guardian."""


def render_text(view: GuardianReportView, language: str, labels: Mapping[str, str], child_name: Nickname | None = None) -> str:
    texts = TEXT.get(language) if isinstance(language, str) else None
    if texts is None:
        raise UnknownLanguage("the language is ko or en")
    words = [d.item_id for d in view.met] + [d.item_id for d in view.recalled] + list(view.mastered)
    if any(item not in labels for item in words):
        raise MissingWordLabel("a word has no label")
    lines = [texts["title"] if child_name is None else texts["title_named"].format(name=child_name.reveal())]
    if view.period is not None:
        lines.append(texts["period"].format(start=view.period.start.isoformat(), end=view.period.end.isoformat()))
    if not (view.met or view.recalled or view.mastered or view.lessons_completed or view.active_minutes):
        lines.append(texts["nothing"])
    else:
        lines.append(texts["met"].format(count=len(view.met)))
        lines += [texts["dated"].format(word=labels[d.item_id], day=d.day.isoformat()) for d in view.met]
        lines.append(texts["recalled"].format(count=len(view.recalled)))
        lines += [texts["dated"].format(word=labels[d.item_id], day=d.day.isoformat()) for d in view.recalled]
        lines.append(texts["mastered"].format(count=len(view.mastered)))
        lines += [texts["undated"].format(word=labels[item]) for item in view.mastered]
        lines.append(texts["lessons"].format(count=view.lessons_completed))
        lines.append(texts["minutes"].format(count=view.active_minutes))
    lines.append(texts["footer"])
    return "\n".join(lines)
