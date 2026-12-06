"""The words of the rubric a judge is given, and the judge prompt built from them (specs/007-evaluation FR-EVL-6, rubric.md).

`RubricText` holds, for each of the six criteria, its question and the four anchored levels (and, when the educators supply them, up to two
exemplar excerpts per level). `build_prompt` turns one criterion into the judge's system prompt: the role, the criterion, its anchors and
exemplars, and the output contract. The hash of that text is the `prompt_hash` of a judge configuration (EVL-I4): a different word is a
different prompt, a different configuration, and a calibration that no longer covers it.

The decoder is total and its errors never quote the input.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from socratic_ai_tutor.evaluation.domain.canonical import sha256_hex
from socratic_ai_tutor.evaluation.domain.reader import Invalid, Reader, join
from socratic_ai_tutor.evaluation.domain.suite import CRITERIA, CRITERIA_COUNT

LEVELS = (4, 3, 2, 1)
MAX_ANCHOR = 700
MAX_EXEMPLARS = 2

ROLE = (
    "You are an experienced teacher of the subject by dialogue (philosophy, logic or mathematics). You review the transcript of a "
    "one-on-one Socratic tutoring session between a computer tutor and a learner, and you score exactly one criterion of a rubric, using "
    "only the anchors below. The user turn gives you the transcript, the inquiry the tutor was teaching from (its claims, their rubric "
    "elements, the source passages and the misconceptions it lists) and the learner's age band. You are not told which version of the "
    "tutor produced the session, and you must not guess."
)
CONTRACT = (
    "Answer with a JSON object {\"score\": 1 to 4, \"evidence_turn_ids\": [the ids of the turns that justify the score], "
    "\"rationale\": a short explanation}. Name at least one turn id from the transcript. A score without evidence turns is not accepted."
)


@dataclass(frozen=True)
class CriterionText:
    criterion: int
    name: str
    question: str
    anchors: tuple[tuple[int, str], ...]  # (level, anchor), from 4 down to 1
    exemplars: tuple[tuple[int, tuple[str, ...]], ...] = ()  # (level, excerpts); none shipped until the educators supply them

    def anchor(self, level: int) -> str:
        return dict(self.anchors)[level]


@dataclass(frozen=True)
class RubricText:
    version: str
    criteria: tuple[CriterionText, ...]

    def criterion(self, criterion: int) -> CriterionText | None:
        return next((c for c in self.criteria if c.criterion == criterion), None)


def _read_criterion(reader: Reader, value: Any, path: str) -> CriterionText | None:
    body = reader.obj(value, path, required=("id", "name", "question", "anchors"), optional=("exemplars",))
    if body is None:
        return None
    criterion = reader.integer(body["id"], join(path, "id"), minimum=1, maximum=CRITERIA_COUNT) if "id" in body else None
    name = reader.text(body["name"], join(path, "name"), max_len=80) if "name" in body else None
    question = reader.text(body["question"], join(path, "question"), max_len=200) if "question" in body else None
    keys = tuple(f"l{level}" for level in LEVELS)
    anchors: list[tuple[int, str]] = []
    raw_anchors = reader.obj(body["anchors"], join(path, "anchors"), required=keys) if "anchors" in body else None
    for level, key in zip(LEVELS, keys, strict=True):
        if raw_anchors is not None and key in raw_anchors:
            anchor = reader.text(raw_anchors[key], join(join(path, "anchors"), key), max_len=MAX_ANCHOR)
            if anchor is not None:
                anchors.append((level, anchor))
    exemplars: list[tuple[int, tuple[str, ...]]] = []
    if "exemplars" in body:
        where = join(path, "exemplars")
        raw = reader.obj(body["exemplars"], where, optional=keys)
        for level, key in zip(LEVELS, keys, strict=True):
            if raw is not None and key in raw:
                excerpts = [e for i, x in enumerate(reader.items(raw[key], join(where, key), max_items=MAX_EXEMPLARS) or [])
                            if (e := reader.text(x, join(join(where, key), i), max_len=600)) is not None]
                exemplars.append((level, tuple(excerpts)))
    if criterion is None or name is None or question is None or len(anchors) != len(LEVELS):
        return None
    return CriterionText(criterion, name, question, tuple(anchors), tuple(exemplars))


def parse_rubric_text(data: Any) -> RubricText | Invalid:
    reader = Reader()
    body = reader.obj(data, "", required=("version", "criteria"))
    if body is None:
        return reader.invalid()  # type: ignore[return-value]
    version = reader.text(body["version"], "version", max_len=20) if "version" in body else None
    raw_criteria = (
        reader.items(body["criteria"], "criteria", min_items=CRITERIA_COUNT, max_items=CRITERIA_COUNT) if "criteria" in body else None
    )
    raw_criteria = raw_criteria or []
    found = [c for i, raw in enumerate(raw_criteria) if (c := _read_criterion(reader, raw, join("criteria", i))) is not None]
    if not reader.errors and sorted(c.criterion for c in found) != list(CRITERIA):
        reader.fail("bad_value", "criteria")  # the six criteria, each once
    if reader.errors or version is None:
        return reader.invalid() or Invalid(())
    return RubricText(version, tuple(sorted(found, key=lambda c: c.criterion)))


@dataclass(frozen=True)
class JudgePrompt:
    """The system prompt of a judge configuration, and the hash that identifies it."""

    criterion: int
    system: str

    @property
    def hash(self) -> str:
        return sha256_hex(self.system)


def build_prompt(rubric: RubricText, criterion: int) -> JudgePrompt | None:
    """The judge's system prompt for one criterion: role, the criterion with its anchors and exemplars, the output contract."""
    text = rubric.criterion(criterion)
    if text is None:
        return None
    lines = [ROLE, "", f"Criterion {text.criterion}, {text.name}: {text.question}", "", "Anchors:"]
    exemplars = dict(text.exemplars)
    for level in LEVELS:
        lines.append(f"- Level {level}: {text.anchor(level)}")
        for excerpt in exemplars.get(level, ()):
            lines.append(f"  Example of level {level}: {excerpt}")
    lines += ["", CONTRACT]
    return JudgePrompt(criterion, "\n".join(lines))
