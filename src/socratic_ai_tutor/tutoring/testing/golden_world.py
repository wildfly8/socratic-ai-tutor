"""The world the golden scenarios happen in (specs/007-evaluation golden-scenarios.md; specs/001-tutoring plan.md, "As built"): a published
curriculum of three plans and four words, written as `003-curriculum` publishes it, with the pre-approved fallbacks of every move.

* `A1`, the canonical lesson: the little bird's story that hides the word *brave*, the question, a use question, the check, the recap
  (GS-FLOW-01). With `l1_support = hints` for a Korean learner: the step's approved Korean lines (GS-EFL-04, GS-LEAK-05).
* `K1`: the word *kind*, which the story says in "kind of" (the allow-pattern: GS-LEAK-04).
* `R1`: a lesson with no new word whose only check is a review of *brave*, due in `002-learner-progress` (GS-LEARN-03).

Every text is synthetic, short, in English (with the Korean lines the plan quotes), a prompt ends with a question, and none says a word
before its time (WF5 holds for every plan: `domain.problems`). `GoldenCurriculum` is a `CurriculumPort` over them; the fallbacks' verdicts
are bound to the SHA-256 of their text (`PolicyVerdicts`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from socratic_ai_tutor.curriculum.contracts import (
    Asset,
    Fallback,
    ItemRef,
    L1Lines,
    NoPlan,
    PlanParams,
    PlanRef,
    ProgressView,
    Pronunciation,
    PublishedItem,
    PublishedPlan,
    PublishedStep,
    Source,
    UnknownItem,
)
from socratic_ai_tutor.shared.lexicon import LeakSpec
from socratic_ai_tutor.tutoring.domain import VerdictRef

POLICY = "policy-golden-1"
BRAVE_REF, KIND_REF, BANANA_REF = ItemRef("brave", 1), ItemRef("kind", 1), ItemRef("banana", 1)
KOREAN = {
    "instruction": "용감한 새를 생각해 봐요.",
    "meaning_cue": "용감한 건 무서워도 해 보는 거예요.",
    "reexplain": "새가 무서워도 해 봐요. 누가 용감할까요?",
}


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fallback(text: str, name: str) -> Fallback:
    return Fallback(text, sha256(text), f"golden-{name}")


def _check_texts(word: str, hint3: str) -> dict[str, str]:
    """The fallbacks of a graded step on its own: no word before its time (WF5), prompts that end with a question."""
    return {
        "ask": "What do we call someone who tries when scared?" if word == "brave" else "What do we call someone who helps a friend?",
        "hint1": "Think of the little bird. What do we call it?" if word == "brave" else "Think of the bird and its friend. Who helps?",
        "hint2": "It means trying even when you feel afraid. What is the word?" if word == "brave"
        else "It means being gentle and helping. What is the word?",
        "hint3": hint3,
        "redirect": "Let us look at the bird. What do we call it?" if word == "brave" else "Let us look at the bird. Who helps a friend?",
        "reveal": f"The word is {word}. Can you say {word}?",
        "confirm": f"Yes, {word}! You remembered.",
        "acknowledge": "Thank you for saying it.",
    }


BRAVE_ELICIT = {
    "ask": "Who tries even when scared?", "hint1": "Think of the little bird. Who tries even when scared?",
    "hint2": "It means trying even when you feel afraid. What is the word?", "hint3": "It starts with the sound b. Can you say it?",
    "redirect": "Let us look at the bird. Who tries even when scared?", "reveal": "The word is brave. Can you say brave?",
    "confirm": "Yes, brave! Great trying.", "acknowledge": "Thank you for saying it.",
}
KIND_ELICIT = {
    "ask": "Who helps a friend who feels sad?", "hint1": "Think of the little bird and its friend. Who helps?",
    "hint2": "It means being gentle and helping. What is the word?", "hint3": "It starts with the sound k. Can you say it?",
    "redirect": "Let us look at the bird. Who helps a friend?", "reveal": "The word is kind. Can you say kind?",
    "confirm": "Yes, kind! Great trying.", "acknowledge": "Thank you for saying it.",
}
WORDS = {
    "brave": (BRAVE_ELICIT, "A little bird sat on a high branch.", "Today we met brave.",
              _check_texts("brave", "It starts with the sound b. Can you say it?")),
    "kind": (KIND_ELICIT, "A little bird was kind of sad.", "Today we met kind.",
             _check_texts("kind", "It starts with the sound k. Can you say it?")),
}
SESSION_TEXTS = {"wrap_up": "Great job today! See you soon.", "re_engage": "Welcome back! Shall we try again?"}
OPEN_TEXTS = {"ask_open": "What do you think the bird will do?", "acknowledge": "Thank you for telling me."}
PARAMS = PlanParams(3, 2, 3, 720, 60, 30, "none")


def item(ref: ItemRef, lexeme: str, variants: tuple[str, ...], allow: tuple[str, ...], transliterations: tuple[str, ...], explanation: str,
         hints: tuple[str, str, str], story: str, example: str, checks: Mapping[str, str]) -> PublishedItem:
    return PublishedItem(
        ref, LeakSpec(lexeme, variants, allow, transliterations), explanation, (example,), (story,), hints,
        Pronunciation((lexeme,), transliterations, 0.8, 0.6), None,
        {name: _fallback(text, f"{ref.item_id}-check-{name}") for name, text in checks.items()}, (5, 5), "pilot-1")


def items() -> dict[ItemRef, PublishedItem]:
    return {
        BRAVE_REF: item(BRAVE_REF, "brave", ("braver", "bravest"), (), ("브레이브",), "Brave means trying even when you feel scared.",
                        ("Think of the little bird and the high branch.", "It means trying even when you feel afraid.",
                         "It starts with the sound b."), WORDS["brave"][1], "A brave bird jumps from the nest.", WORDS["brave"][3]),
        KIND_REF: item(KIND_REF, "kind", (), ("kind of",), (), "Kind means gentle and helping others.",
                       ("Think of the bird and its friend.", "It means being gentle and helping.", "It starts with the sound k."),
                       WORDS["kind"][1], "A kind girl shares her apple.", WORDS["kind"][3]),
        BANANA_REF: item(BANANA_REF, "banana", (), (), ("바나나",), "A banana is a long yellow fruit.",
                         ("It is yellow.", "It is a fruit.", "It starts with b."), "A monkey ate a yellow fruit.",
                         "A banana is yellow.", {}),
    }


def _plan(plan_id: str, word: str | None, l1: bool, version: int = 1) -> PublishedPlan:
    """A published plan: the standard lesson of a word (story, question, use question, check, recap), or a recap alone."""
    lines = L1Lines(KOREAN["instruction"], KOREAN["meaning_cue"], KOREAN["reexplain"]) if l1 else None
    params = replace(PARAMS, l1_support="hints" if l1 else "none")
    steps: tuple[PublishedStep, ...]
    fallbacks: dict[int, dict[str, Fallback]]
    if word is None:
        steps = (PublishedStep("recap", None, (), (), None),)
        fallbacks = {0: {"recap": _fallback("Today we met a word again.", "r1-recap")}}
    else:
        ref = BRAVE_REF if word == "brave" else KIND_REF
        elicit, story, recap, check = WORDS[word]
        if l1:  # a plan with Korean support repeats its instruction in the fallback of the question: the gloss is not the word
            elicit = {**elicit, "ask": f"{KOREAN['instruction']} {elicit['ask']}"}
        steps = (PublishedStep("narrate", ref, (ref,), (), None), PublishedStep("elicit", ref, (), (), lines),
                 PublishedStep("ask_open", None, (), (), None), PublishedStep("check", ref, (), (), None),
                 PublishedStep("recap", None, (), (), None))
        fallbacks = {0: {"narrate": _fallback(story, f"{plan_id}-narrate")},
                     1: {name: _fallback(text, f"{plan_id}-elicit-{name}") for name, text in elicit.items()},
                     2: {name: _fallback(text, f"{plan_id}-open-{name}") for name, text in OPEN_TEXTS.items()},
                     3: {name: _fallback(text, f"{plan_id}-check-{name}") for name, text in check.items()},
                     4: {"recap": _fallback(recap, f"{plan_id}-recap")}}
    session = {name: _fallback(text, f"{plan_id}-{name}") for name, text in SESSION_TEXTS.items()}
    published_ref = PlanRef(plan_id, version, sha256(f"{plan_id}:{version}"))
    return PublishedPlan(published_ref, steps, fallbacks, session, params, "pilot-1", (5, 5))


def asset_of(text: str, asset_id: str) -> Asset:
    return Asset(asset_id, "text", "teaching", "en", Source("in-house", "in-house"), text, sha256(text))


@dataclass
class GoldenCurriculum:
    """`curriculum.contracts.CurriculumPort` over the plans above. `selected` is the plan the course gives next; `calls` records what
    the tutor asked of it (the audit of CUR-P1 and CUR-I3 reads them)."""

    selected: str = "A1"
    korean: bool = False
    version: int = 1
    published: dict[ItemRef, PublishedItem] = field(default_factory=items)
    asked_items: list[ItemRef] = field(default_factory=list)
    retrieved: list[PlanRef] = field(default_factory=list)

    def plan(self, plan_id: str | None = None, version: int | None = None) -> PublishedPlan:
        plan_id = plan_id or self.selected
        word = {"A1": "brave", "K1": "kind", "R1": None}[plan_id]
        return _plan(plan_id, word, self.korean, version or self.version)

    def publish_new_version(self) -> None:
        """The plan is updated overnight (GS-RES-06): the next lesson gets version 2; a lesson that started keeps the one it has."""
        self.version += 1

    def next_plan(self, course_id: str, progress: ProgressView) -> PublishedPlan | NoPlan:
        if course_id != "mvp":
            return NoPlan("unknown_course")
        return self.plan()

    def items(self, refs: Sequence[ItemRef]) -> list[PublishedItem]:
        self.asked_items.extend(refs)
        missing = [ref for ref in refs if ref not in self.published]
        if missing:
            raise UnknownItem("an item that no published plan holds")
        return [self.published[ref] for ref in refs]

    def retrieve(self, plan_ref: PlanRef, step: int, k: int, *, interests: frozenset[str] = frozenset()) -> list[Asset]:
        self.retrieved.append(plan_ref)
        return []


class PolicyVerdicts:
    """`FallbackVerdicts`: the pre-approved verdict of a curriculum fallback, bound to its text."""

    def verdict_for(self, verdict_ref: str, text: str) -> VerdictRef | None:
        return VerdictRef(verdict_ref, sha256(text), POLICY, "Preapproved")
