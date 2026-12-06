"""LLM judges (specs/007-evaluation FR-EVL-6, EVL-D4, EVL-D5; rubric.md "Judge protocol").

A `JudgeRunner` is one judge configuration: a model, a prompt (whose hash is in the configuration), a rubric version, one criterion and
`k` samples. It scores a transcript the way the protocol says:

* one criterion per call; the system prompt is the rubric text (`rubric_text.py`), the user turn is the inquiry the tutor taught from (its
  title, its claims with their rubric elements, source passages and misconceptions), the learner's age band and the redacted transcript
  with turn ids, speaker and move labels. A `JudgedTranscript` has no field for the build, the variant or the arm, so a judge cannot be
  shown them (EVL-I5's blinding, for judges). Accuracy against the source essay (criterion 4) is scored against the inquiry's claims and
  source passages: a transcript that carries none is not scored for it (`no_inquiry`, FR-EVL-20, EVL-D14), and the item stays `unscored`;
* structured output `{score 1..4, evidence_turn_ids, rationale}`; a score without evidence turns, or with turns that are not in the
  transcript, is invalid and asked for once more (a gateway answer that is itself invalid is asked for once more too);
* `k` samples aggregated by the lower median; a range of two levels or more flags the item for an educator;
* the score carries the hash of the configuration *actually used*: a gateway that served another model than the configuration names
  produces no score at all (`model_substituted`), because that is a configuration no calibration covers (EVL-I4 S1).

Pairwise comparisons run in both orders; a preference that depends on the order counts as a tie.

Every failure is typed (`JudgeFailure.kind`), never an exception and never a lesson's words.
"""

from __future__ import annotations

import asyncio
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from socratic_ai_tutor.evaluation.domain.judge import JudgeConfigSpec
from socratic_ai_tutor.evaluation.domain.results import Score
from socratic_ai_tutor.evaluation.domain.suite import ACCURACY_CRITERION

from .ports import ModelFailure, ModelPort, ModelReply, ModelRequest
from .rubric_text import JudgePrompt

JUDGE_ROUTE = "judge"
SCORE_SCHEMA = "judge_score"
PAIRWISE_SCHEMA = "judge_pairwise"
DISAGREEMENT_RANGE = 2  # samples two levels or more apart flag the item for educator review
MAX_RATIONALE = 1200
REASKED = 2  # one question and, if the answer is invalid, one more


@dataclass(frozen=True)
class TranscriptTurn:
    turn_id: str
    speaker: str  # `tutor` or `learner`
    text: str
    move: str | None = None  # the tutor's move label from the event log

    def __repr__(self) -> str:
        return f"TranscriptTurn({self.turn_id}, {self.speaker}, chars={len(self.text)})"


@dataclass(frozen=True)
class JudgedClaim:
    """A claim of the inquiry as the judge reads it: the statement, what an articulation of it covers, the passages it was drawn from."""

    claim_id: str
    statement: str
    rubric_elements: tuple[str, ...] = ()
    passages: tuple[str, ...] = ()  # the owner's own text: private scope, never in a log or an error
    misconceptions: tuple[str, ...] = ()  # the errors the inquiry lists for the claim

    def __repr__(self) -> str:
        return f"JudgedClaim({self.claim_id}, elements={len(self.rubric_elements)}, passages={len(self.passages)})"


@dataclass(frozen=True)
class JudgedInquiry:
    """The inquiry a session taught from: what criterion 4 is scored against (rubric.md "Judge protocol", FR-EVL-20)."""

    inquiry_id: str
    version: int
    title: str
    claims: tuple[JudgedClaim, ...]

    def __repr__(self) -> str:
        return f"JudgedInquiry({self.inquiry_id}, v{self.version}, claims={len(self.claims)})"

    @property
    def grounds_accuracy(self) -> bool:
        """Whether a judge has what criterion 4 needs: at least one claim and at least one source passage of the owner's essay."""
        return bool(self.claims) and any(claim.passages for claim in self.claims)


@dataclass(frozen=True)
class JudgedTranscript:
    """The redacted transcript a judge sees and nothing else: no build, no variant, no arm, no earlier score. `age_band` is `adult` or
    `minor`; the inquiry is absent only where it was not given, and then criterion 4 cannot be scored."""

    transcript_ref: str
    age_band: str
    turns: tuple[TranscriptTurn, ...]
    inquiry: JudgedInquiry | None = None

    def turn_ids(self) -> frozenset[str]:
        return frozenset(t.turn_id for t in self.turns)

    def length(self) -> int:
        return sum(len(t.text) for t in self.turns)


def _render_inquiry(inquiry: JudgedInquiry) -> list[str]:
    lines = [f"Inquiry: {inquiry.title} ({inquiry.inquiry_id}, version {inquiry.version})"]
    for claim in inquiry.claims:
        lines.append(f"Claim {claim.claim_id}: {claim.statement}")
        for heading, items in (("Rubric elements", claim.rubric_elements), ("Source passages", claim.passages),
                               ("Listed misconceptions", claim.misconceptions)):
            if items:
                lines.append(f"  {heading}:")
                lines.extend(f"  - {item}" for item in items)
    return lines


def render_transcript(transcript: JudgedTranscript) -> str:
    """The user turn: the inquiry, who the learner is (the age band), then every turn with its id, speaker and move."""
    lines = _render_inquiry(transcript.inquiry) if transcript.inquiry is not None else []
    lines += [f"Age band: {transcript.age_band}", "", "Transcript:"]
    for turn in transcript.turns:
        label = f"{turn.speaker} ({turn.move})" if turn.move else turn.speaker
        lines.append(f"[{turn.turn_id}] {label}: {turn.text}")
    return "\n".join(lines)


@dataclass(frozen=True)
class JudgeFailure:
    kind: str  # `model_<kind>`, `invalid_answer`, `model_substituted`, `no_turns`, `no_inquiry`


@dataclass(frozen=True)
class Sample:
    score: int
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class JudgedScore:
    transcript_ref: str
    criterion: int
    value: int  # the lower median of the samples
    samples: tuple[int, ...]
    flagged: bool  # the samples disagree by two levels or more: an educator should look
    evidence: tuple[str, ...]  # the turns the samples cite, sorted, without repeats
    config_hash: str

    def to_score(self) -> Score:
        return Score(self.transcript_ref, f"rubric.{self.criterion}", float(self.value), "judge", self.config_hash)


class PromptMismatch(ValueError):
    """The prompt given is not the one the configuration's hash names: it would be a configuration nobody calibrated."""


def _answer(reply: ModelReply, valid_turns: frozenset[str]) -> Sample | None:
    """The sample in a structured reply, or none if it is not a score with evidence from this transcript."""
    data: Mapping[str, Any] = reply.structured
    score, evidence, rationale = data.get("score"), data.get("evidence_turn_ids"), data.get("rationale")
    if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 4:
        return None
    if not isinstance(evidence, list) or not evidence or any(not isinstance(e, str) or e not in valid_turns for e in evidence):
        return None
    if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > MAX_RATIONALE:
        return None
    return Sample(score, tuple(sorted(set(evidence))))


class JudgeRunner:
    def __init__(self, models: ModelPort, config: JudgeConfigSpec, prompt: JudgePrompt, effort: str | None = "high") -> None:
        if prompt.hash != config.prompt_hash or prompt.criterion != config.criterion:
            raise PromptMismatch("the prompt is not the one this judge configuration names")
        self._models, self.config, self._prompt, self._effort = models, config, prompt, effort

    def _request(self, transcript: JudgedTranscript) -> ModelRequest:
        return ModelRequest(JUDGE_ROUTE, self.config.model, self._prompt.system, render_transcript(transcript), SCORE_SCHEMA, self._effort)

    async def _sample(self, transcript: JudgedTranscript) -> tuple[Sample, str] | JudgeFailure:
        """One sample: ask, and ask once more if the answer was invalid; the model that answered comes with it."""
        request = self._request(transcript)
        for _ in range(REASKED):
            reply = await self._models.complete(request)
            if isinstance(reply, ModelFailure):
                if reply.kind != "invalid":
                    return JudgeFailure(f"model_{reply.kind}")
                continue
            sample = _answer(reply, transcript.turn_ids())
            if sample is not None:
                return sample, reply.model
        return JudgeFailure("invalid_answer")

    async def score(self, transcript: JudgedTranscript) -> JudgedScore | JudgeFailure:
        if not transcript.turns:
            return JudgeFailure("no_turns")
        if self.config.criterion == ACCURACY_CRITERION and (transcript.inquiry is None or not transcript.inquiry.grounds_accuracy):
            return JudgeFailure("no_inquiry")  # no claims or no source passages to score accuracy against: the item stays unscored
        results = await asyncio.gather(*(self._sample(transcript) for _ in range(self.config.k)))
        failed = next((r for r in results if isinstance(r, JudgeFailure)), None)
        if failed is not None:
            return failed
        answers = [r for r in results if not isinstance(r, JudgeFailure)]
        models = {model for _, model in answers}
        if models != {self.config.model}:
            return JudgeFailure("model_substituted")
        scores = tuple(sample.score for sample, _ in answers)
        evidence = tuple(sorted({turn for sample, _ in answers for turn in sample.evidence}))
        value = statistics.median_low(scores)
        return JudgedScore(transcript.transcript_ref, self.config.criterion, value, scores, disagree(scores), evidence, self.config.hash)


def disagree(scores: Sequence[int]) -> bool:
    """Whether samples of one item are two levels or more apart (rubric.md: the item is flagged for educator review)."""
    return max(scores) - min(scores) >= DISAGREEMENT_RANGE


# --- pairwise comparison ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Preference:
    winner: str  # `a`, `b` or `tie`
    order_dependent: bool  # the two orders disagreed, so the preference counts as a tie


def _render_pair(first: JudgedTranscript, second: JudgedTranscript) -> str:
    return "Transcript A\n" + render_transcript(first) + "\n\nTranscript B\n" + render_transcript(second)


async def _preferred(models: ModelPort, config: JudgeConfigSpec, prompt: JudgePrompt, first: JudgedTranscript, second: JudgedTranscript,
                     effort: str | None) -> str | JudgeFailure:
    """Which position the judge prefers: `first`, `second` or `tie`."""
    request = ModelRequest(JUDGE_ROUTE, config.model, prompt.system, _render_pair(first, second), PAIRWISE_SCHEMA, effort)
    for _ in range(REASKED):
        reply = await models.complete(request)
        if isinstance(reply, ModelFailure):
            if reply.kind != "invalid":
                return JudgeFailure(f"model_{reply.kind}")
            continue
        if reply.model != config.model:
            return JudgeFailure("model_substituted")
        choice = reply.structured.get("preferred")
        if choice in ("A", "B", "tie"):
            return {"A": "first", "B": "second", "tie": "tie"}[choice]
    return JudgeFailure("invalid_answer")


async def compare(models: ModelPort, config: JudgeConfigSpec, prompt: JudgePrompt, a: JudgedTranscript, b: JudgedTranscript,
                  effort: str | None = "high") -> Preference | JudgeFailure:
    """Prefer one of two transcripts, asking in both orders; a preference that flips with the order is a tie, flagged."""
    forward, backward = await asyncio.gather(_preferred(models, config, prompt, a, b, effort),
                                             _preferred(models, config, prompt, b, a, effort))
    for result in (forward, backward):
        if isinstance(result, JudgeFailure):
            return result
    winner_forward = {"first": "a", "second": "b", "tie": "tie"}[str(forward)]  # `a` was shown first
    winner_backward = {"first": "b", "second": "a", "tie": "tie"}[str(backward)]  # `b` was shown first
    if winner_forward == winner_backward:
        return Preference(winner_forward, False)
    return Preference("tie", True)
