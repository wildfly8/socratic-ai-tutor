"""Builders of valid curriculum content for the tests (003-curriculum T011): invented lessons over the spec's example words.

`build_content` makes a plan of two or three new words that satisfies every check of publication; `full_evidence` makes the
approvals and pre-approvals that go with it; `CONTENT_DEFECTS` and `EVIDENCE_DEFECTS` each break exactly one thing, so a test
(and the property generators) know by construction whether a plan is publishable. No child data: the words are the spec's
and the learners do not exist.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from socratic_ai_tutor.curriculum.domain.content import (
    AgeBand,
    Asset,
    AssetKind,
    Language,
    PlanParams,
    Source,
    StepKind,
    Usage,
    hint_move,
)
from socratic_ai_tutor.curriculum.domain.item import AssessmentSpec, ItemRef, ItemVersion, Pronunciation
from socratic_ai_tutor.curriculum.domain.plan import (
    Approval,
    L1Lines,
    PlanContent,
    PlanVersion,
    Preapproval,
    Status,
    Step,
)
from socratic_ai_tutor.shared.lexicon import LeakSpec

NOW = datetime(2027, 1, 18, 9, 0, tzinfo=timezone.utc)
AGE = AgeBand(5, 5)
LEVEL = "pilot-1"
OWN = Source("in-house", "in-house", external_id="synthetic")
UNLICENSED = Source("in-house", "synthetic-unlicensed")  # a licence that is not in the table admits nothing (S4)
OTHER_OWN = Source("in-house", "in-house", external_id="synthetic-2")
EDUCATOR, BILINGUAL = "educator-1", "educator-2"


@dataclass(frozen=True)
class Word:
    lexeme: str
    variants: tuple[str, ...]
    allow_patterns: tuple[str, ...]
    transliterations: tuple[str, ...]
    story: str  # a concept story that does not say the word
    meaning: str  # a meaning cue that does not say the word
    sound: str  # the first-sound cue
    example: str  # says the word
    gloss: str  # a Korean meaning cue: a gloss, not a transliteration

    @property
    def spec(self) -> LeakSpec:
        return LeakSpec(self.lexeme, self.variants, self.allow_patterns, self.transliterations)


WORDS = {
    "brave": Word("brave", ("braver", "bravest", "braves", "braving"), (), ("브레이브",),
                  "A little bird was scared. It tried anyway.", "It is when you try, even if you are scared.",
                  "It starts with the sound b r.", "The brave bird crossed the river.", "무서워도 해 보는 마음이에요."),
    "kind": Word("kind", ("kinder", "kindest", "kindly"), ("kind of",), ("카인드",),
                 "A girl shared her lunch with a new friend.", "It is how you act when you help others.",
                 "It starts with the sound k.", "She is kind to her little brother.", "다른 사람을 도와주는 마음이에요."),
    "banana": Word("banana", ("bananas",), (), ("바나나",),
                   "A monkey peeled a long yellow fruit and ate it.", "It is a long yellow fruit that monkeys love.",
                   "It starts with the sound b.", "The monkey ate a banana for lunch.", "원숭이가 좋아하는 노란 과일이에요."),
    "apple": Word("apple", ("apples",), (), ("애플",),
                  "A red fruit fell from the tree with a thud.", "It is a round fruit that is often red or green.",
                  "It starts with the sound a.", "She ate a red apple.", "나무에서 자라는 빨갛고 둥근 과일이에요."),
}

SMALL_COMBINATIONS = (("brave",), ("kind",), ("banana",))
WORD_COMBINATIONS = (("brave", "kind"), ("brave", "kind", "banana"), ("kind", "apple"), ("banana", "apple", "brave"))

ROBOT_STORY = "A little robot felt wobbly. It tried again and again."


class Registry:
    """Collects the assets of one plan under the ids the content refers to."""

    def __init__(self, source: Source) -> None:
        self.source = source
        self.assets: dict[str, Asset] = {}

    def text(self, asset_id: str, content: str, *, language: Language = Language.EN, usage: Usage = Usage.TEACHING,
             tags: frozenset[str] = frozenset()) -> str:
        self.assets[asset_id] = Asset(asset_id, AssetKind.TEXT, usage, language, self.source, content, tags)
        return asset_id

    def picture(self, asset_id: str, locator: str, usage: Usage = Usage.TEACHING) -> str:
        self.assets[asset_id] = Asset(asset_id, AssetKind.PICTURE, usage, Language.EN, self.source, locator)
        return asset_id


def graded_texts(word: Word) -> dict[str, str]:
    lexeme = word.lexeme
    return {
        "ask": "Can you say the word for this story?",
        "hint1": word.story,
        "hint2": word.meaning,
        "hint3": word.sound,
        "redirect": "Let's try again. What is the word?",
        "reveal": f"The word is {lexeme}. Can you say {lexeme} too?",
        "confirm": f"Yes, {lexeme}! Great job.",
        "acknowledge": "Thank you for saying it!",
    }


def build_item(registry: Registry, word: Word, *, version: int = 1, word_set: str | None = None) -> ItemVersion:
    lexeme = word.lexeme
    texts = graded_texts(word)
    registry.text(f"{lexeme}-explanation", f"{lexeme.capitalize()} is a word we learn today.")
    registry.text(f"{lexeme}-example", word.example)
    registry.text(f"{lexeme}-story", word.story)
    registry.text(f"{lexeme}-story-robots", ROBOT_STORY, tags=frozenset({"robots"}))
    for level in (1, 2, 3):
        registry.text(f"{lexeme}-seed{level}", texts[hint_move(level)])
    fallbacks = {move: registry.text(f"{lexeme}-fb-{move}", text) for move, text in texts.items()}
    registry.picture(f"{lexeme}-picture", f"media/{lexeme}-teaching.png")
    assessment = None
    if word_set in ("A", "B"):
        choices = tuple(registry.picture(f"{lexeme}-assess-{n}", f"media/{lexeme}-assess-{n}.png", Usage.ASSESSMENT)
                        for n in (1, 2, 3, 4))
        prompt = registry.text(f"{lexeme}-assess-prompt", "What is this called?", usage=Usage.ASSESSMENT)
        assessment = AssessmentSpec(choices, choices[0], prompt)
    return ItemVersion(
        ItemRef(f"w-{lexeme}", version), word.spec, Pronunciation(accepted=(lexeme,), korean_transfer=word.transliterations),
        f"{lexeme}-explanation", (f"{lexeme}-example",), (f"{lexeme}-story", f"{lexeme}-story-robots"),
        (f"{lexeme}-seed1", f"{lexeme}-seed2", f"{lexeme}-seed3"), tuple(fallbacks.items()), AGE, LEVEL,
        picture=f"{lexeme}-picture", assessment=assessment, word_set=word_set,
    )


def build_content(
    words: tuple[str, ...] = ("brave", "kind"), *, l1: bool = True, source: Source = OWN, word_sets: dict[str, str] | None = None,
    attach_assessment: bool = False, params: PlanParams | None = None,
) -> PlanContent:
    """A plan that passes every check: per new word a concealing story, an `Elicit` and an `AskOpen`, then a `Check` per
    word and a `Recap`; with `l1`, the Korean lines of a plan whose first-language support is `hints`."""
    registry = Registry(source)
    items = [build_item(registry, WORDS[name], word_set=(word_sets or {}).get(name)) for name in words]
    plan_params = params or PlanParams(l1_support="hints" if l1 else "none")
    steps: list[Step] = []

    def graded(kind: StepKind, item: ItemVersion, attached: tuple[str, ...]) -> Step:
        lexeme = item.leak_spec.lexeme
        fallbacks = {move: asset_id for move, asset_id in item.fallbacks}
        lines = None
        if l1:
            word = WORDS[lexeme]
            lines = L1Lines(
                registry.text(f"{lexeme}-ko-instruction", "잘 듣고 말해 보세요.", language=Language.KO),
                registry.text(f"{lexeme}-ko-meaning", word.gloss, language=Language.KO),
                registry.text(f"{lexeme}-ko-reexplain", "다시 한 번 쉽게 말해 볼게요.", language=Language.KO),
            )
        return Step(kind, item.ref, attached, fallbacks, lines)

    for item in items:
        lexeme = item.leak_spec.lexeme
        story = registry.text(f"{lexeme}-narrate", WORDS[lexeme].story)
        steps.append(Step(StepKind.NARRATE, item.ref, (item.story_seeds[0], item.story_seeds[1]), {"narrate": story}))
        picture = (item.picture,) if item.picture else ()
        extra = (item.assessment.choices[0],) if attach_assessment and item.assessment else ()
        steps.append(graded(StepKind.ELICIT, item, (*picture, *extra)))
        question = registry.text(f"{lexeme}-ask-open", f"Can you use {lexeme} in a sentence?")
        steps.append(Step(StepKind.ASK_OPEN, None, (), {"ask_open": question, "acknowledge": f"{lexeme}-fb-acknowledge"}))
    for item in items:
        steps.append(graded(StepKind.CHECK, item, item.examples))
    steps.append(Step(StepKind.RECAP, None, (), {"recap": registry.text("recap", "We learned new words today. Great job!")}))
    session = {
        "wrap_up": registry.text("wrap-up", "Great job today! See you next time!"),
        "re_engage": registry.text("re-engage", "Welcome back! Let's keep going."),
    }
    return PlanContent(tuple(steps), tuple(items), tuple(registry.assets.values()), session, AGE, LEVEL, plan_params)


def full_evidence(content: PlanContent) -> tuple[frozenset[Approval], frozenset[Preapproval]]:
    """An approval of every asset and every item's lexical data, and a pre-approval of every text."""
    approvals = {
        Approval(asset.asset_id, asset.content_hash, BILINGUAL if asset.language is Language.KO else EDUCATOR, NOW,
                 asset.language is Language.KO)
        for asset in content.assets
    }
    approvals |= {
        Approval(item.lexical_id, item.lexical_hash, BILINGUAL if item.has_korean_data else EDUCATOR, NOW, item.has_korean_data)
        for item in content.items
    }
    preapprovals = {Preapproval(asset.text_hash, f"verdict-{asset.asset_id}") for asset in content.assets
                    if asset.kind is AssetKind.TEXT and asset.text_hash is not None}
    return frozenset(approvals), frozenset(preapprovals)


def version_of(status: Status, content: PlanContent | None = None, *, plan_id: str = "plan-1", version: int = 1,
               evidence: tuple[frozenset[Approval], frozenset[Preapproval]] | None = None) -> PlanVersion:
    """A plan version in `status` with consistent hashes (invariants.md S2, CUR-I3), built directly."""
    content = content or build_content()
    approvals, preapprovals = evidence or full_evidence(content)
    frozen = status in (Status.IN_REVIEW, Status.PUBLISHED, Status.RETIRED)
    published = status in (Status.PUBLISHED, Status.RETIRED)
    return PlanVersion(plan_id, version, status, content, content.hash if frozen else None,
                       content.hash if published else None, approvals, preapprovals)


# --- defects: each breaks exactly one thing -----------------------------------------------------------------------------


def _with_asset(plan: PlanContent, asset_id: str, **changes) -> PlanContent:
    return replace(plan, assets=tuple(replace(a, **changes) if a.asset_id == asset_id else a for a in plan.assets))


def _first_word(content: PlanContent) -> Word:
    return WORDS[content.items[0].leak_spec.lexeme]


def _missing_fallback(content: PlanContent) -> PlanContent:
    steps = list(content.steps)
    elicit = next(i for i, step in enumerate(steps) if step.kind is StepKind.ELICIT)
    steps[elicit] = replace(steps[elicit], fallbacks=tuple(p for p in steps[elicit].fallbacks if p[0] != "hint2"))
    return replace(content, steps=tuple(steps))


def _leaking_hint3(content: PlanContent) -> PlanContent:
    word = _first_word(content)
    return _with_asset(content, f"{word.lexeme}-fb-hint3", content=f"It is spelled {' '.join(word.lexeme)}.")


def _leaking_korean(content: PlanContent) -> PlanContent:
    word = _first_word(content)
    return _with_asset(content, f"{word.lexeme}-ko-meaning", content=f"{word.transliterations[0]}라는 뜻이에요.")


def _too_long(content: PlanContent) -> PlanContent:
    word = _first_word(content)
    return _with_asset(content, f"{word.lexeme}-ask-open", content="Can you tell me one more thing about a time "
                                                                     "when you felt very happy today?")


def _three_sentences(content: PlanContent) -> PlanContent:
    return _with_asset(content, "recap", content="We did it. We learned. Great job!")


def _unlicensed(content: PlanContent) -> PlanContent:
    return _with_asset(content, f"{_first_word(content).lexeme}-explanation", source=UNLICENSED)


def _unknown_asset(content: PlanContent) -> PlanContent:
    steps = list(content.steps)
    steps[0] = replace(steps[0], attached=(*steps[0].attached, "ghost-asset"))
    return replace(content, steps=tuple(steps))


def _missing_l1(content: PlanContent) -> PlanContent:
    steps = list(content.steps)
    elicit = next(i for i, step in enumerate(steps) if step.kind is StepKind.ELICIT)
    steps[elicit] = replace(steps[elicit], l1=None)
    return replace(content, steps=tuple(steps))


def _age_band(content: PlanContent) -> PlanContent:
    return replace(content, age_band=AgeBand(4, 5))


def _check_before_elicit(content: PlanContent) -> PlanContent:
    steps = list(content.steps)
    elicit = next(i for i, step in enumerate(steps) if step.kind is StepKind.ELICIT)
    check = next(i for i, step in enumerate(steps) if step.kind is StepKind.CHECK and step.item == steps[elicit].item)
    steps[elicit], steps[check] = steps[check], steps[elicit]
    return replace(content, steps=tuple(steps))


CONTENT_DEFECTS: dict[str, tuple[str, Callable[[PlanContent], PlanContent]]] = {
    # name: (the rejection code a publication gets, the injection)
    "missing_fallback": ("incomplete", _missing_fallback),
    "leaking_hint3": ("incomplete", _leaking_hint3),
    "leaking_korean": ("incomplete", _leaking_korean),
    "too_long": ("incomplete", _too_long),
    "three_sentences": ("incomplete", _three_sentences),
    "unknown_asset": ("incomplete", _unknown_asset),
    "missing_l1": ("incomplete", _missing_l1),
    "age_band": ("incomplete", _age_band),
    "check_before_elicit": ("incomplete", _check_before_elicit),
    "unlicensed": ("unlicensed", _unlicensed),
}

Evidence = tuple[frozenset[Approval], frozenset[Preapproval]]


def _unapproved(content: PlanContent, evidence: Evidence) -> Evidence:
    approvals, preapprovals = evidence
    target = content.assets[0]
    return frozenset(a for a in approvals if a.content_hash != target.content_hash), preapprovals


def _stale_approval(content: PlanContent, evidence: Evidence) -> Evidence:
    """The asset was approved, then edited: an approval of its id and of the old text remains, the new text has none."""
    approvals, preapprovals = evidence
    target = content.assets[0]
    stale = Approval(target.asset_id, "0" * 64, EDUCATOR, NOW)
    return frozenset({a for a in approvals if a.content_hash != target.content_hash} | {stale}), preapprovals


def _no_preapproval(content: PlanContent, evidence: Evidence) -> Evidence:
    approvals, preapprovals = evidence
    target = next(a for a in content.assets if a.kind is AssetKind.TEXT)
    return approvals, frozenset(p for p in preapprovals if p.text_hash != target.text_hash)


def _korean_not_bilingual(content: PlanContent, evidence: Evidence) -> Evidence:
    approvals, preapprovals = evidence
    korean = {a.content_hash for a in content.assets if a.language is Language.KO}
    return frozenset(replace(a, bilingual=False) if a.content_hash in korean else a for a in approvals), preapprovals


def _lexical_unapproved(content: PlanContent, evidence: Evidence) -> Evidence:
    approvals, preapprovals = evidence
    return frozenset(a for a in approvals if a.content_hash != content.items[0].lexical_hash), preapprovals


def _lexical_not_bilingual(content: PlanContent, evidence: Evidence) -> Evidence:
    approvals, preapprovals = evidence
    return frozenset(replace(a, bilingual=False) if a.content_hash == content.items[0].lexical_hash else a
                     for a in approvals), preapprovals


EVIDENCE_DEFECTS: dict[str, Callable[[PlanContent, Evidence], Evidence]] = {
    "unapproved": _unapproved,
    "stale_approval": _stale_approval,
    "no_preapproval": _no_preapproval,
    "korean_not_bilingual": _korean_not_bilingual,
    "lexical_unapproved": _lexical_unapproved,
    "lexical_not_bilingual": _lexical_not_bilingual,
}


def defective(content: PlanContent, content_defects: tuple[str, ...] = (), evidence_defects: tuple[str, ...] = ()) -> tuple[
        PlanContent, Evidence]:
    """`content` with the named defects injected, and evidence that approves exactly what is there except where an
    evidence defect takes something away."""
    for name in content_defects:
        content = CONTENT_DEFECTS[name][1](content)
    evidence = full_evidence(content)
    for name in evidence_defects:
        evidence = EVIDENCE_DEFECTS[name](content, evidence)
    return content, evidence
