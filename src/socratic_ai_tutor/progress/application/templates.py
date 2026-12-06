"""The report's text: fixed English templates over the typed fields of a report (specs/002-learner-progress LRN-D6, LRN-D16, LRN-I4
S4.3, FR-LRN-6; data-model §3).

Every line is a template from the closed catalogue `TEXT`, filled only from typed fields: a name the portal passes (for the guardian's
copy), dates, counts and the concepts' labels. There is no free-text slot and no model on this path. A report states facts and nothing
else: no feeling, attention, effort, difficulty, comparison, score, percentage, ranking, streak or praise. The learner's text and the
guardian's copy are the same report addressed differently (LRN-D16): they differ in the title and in the line about the concepts put
into words, and in nothing else. The wording is provisional until the owner reviews it (LRN-Q2).
"""

from __future__ import annotations

from collections.abc import Mapping

from socratic_ai_tutor.progress.contracts import Audience, DatedConcept, ReportView
from socratic_ai_tutor.shared.learnerdata import Nickname

TEXT: dict[str, str] = {
    "title_learner": "Your progress",
    "title_guardian": "{name}'s progress",
    "title_guardian_unnamed": "The learner's progress",
    "period": "Period: {start} to {end}",
    "met": "Concepts met: {count}",
    "articulated_learner": "Concepts you put into your own words: {count}",
    "articulated_guardian": "Concepts {name} put into their own words: {count}",
    "articulated_guardian_unnamed": "Concepts the learner put into their own words: {count}",
    "dated": "- {concept} ({day})",
    "undated": "- {concept}",
    "understood": "Concepts understood: {count}",
    "definition": "A concept counts as understood after it was put into words, independently, in two sessions on two different days.",
    "sessions": "Sessions completed: {count}",
    "minutes": "Active minutes: {count}",
    "nothing": "Nothing has been recorded yet.",
    "footer": "This shows only what the sessions recorded.",
}


class UnknownAudience(ValueError):
    pass


def render_text(view: ReportView, audience: Audience, labels: Mapping[str, str], name: Nickname | None = None) -> str:
    """The report for the learner or, for a minor, their guardian. A concept without a label is left out of the lists and no text is
    made for it (the counts are the report's own); an opaque id is never shown to a reader."""
    if audience not in ("learner", "guardian"):
        raise UnknownAudience("the audience is learner or guardian")
    guardian = audience == "guardian"
    who = None if name is None else name.reveal()
    if not guardian:
        title = TEXT["title_learner"]
    else:
        title = TEXT["title_guardian_unnamed"] if who is None else TEXT["title_guardian"].format(name=who)
    lines = [title]
    if view.period is not None:
        lines.append(TEXT["period"].format(start=view.period.start.isoformat(), end=view.period.end.isoformat()))
    if not (view.met or view.articulated or view.understood or view.sessions_completed or view.active_minutes):
        lines.append(TEXT["nothing"])
    else:
        lines.append(TEXT["met"].format(count=len(view.met)))
        lines += _dated(view.met, labels)
        lines.append(_articulated(len(view.articulated), guardian, who))
        lines += _dated(view.articulated, labels)
        lines.append(TEXT["understood"].format(count=len(view.understood)))
        lines += [TEXT["undated"].format(concept=labels[concept]) for concept in view.understood if concept in labels]
        lines.append(TEXT["definition"])
        lines.append(TEXT["sessions"].format(count=view.sessions_completed))
        lines.append(TEXT["minutes"].format(count=view.active_minutes))
    lines.append(TEXT["footer"])
    return "\n".join(lines)


def _articulated(count: int, guardian: bool, who: str | None) -> str:
    if not guardian:
        return TEXT["articulated_learner"].format(count=count)
    if who is None:
        return TEXT["articulated_guardian_unnamed"].format(count=count)
    return TEXT["articulated_guardian"].format(name=who, count=count)


def _dated(concepts: tuple[DatedConcept, ...], labels: Mapping[str, str]) -> list[str]:
    return [TEXT["dated"].format(concept=labels[d.concept_id], day=d.day.isoformat()) for d in concepts if d.concept_id in labels]
