"""Generators for the curriculum evidence (003-curriculum T010, T011).

The first section draws texts and specs for `socratic_ai_tutor.shared.lexicon`: pieces of English and Korean with near-misses
("bravery", "아바나나"), glued with separators that may be empty, so that word boundaries, script changes and particles are
exercised. The words are the spec's own examples and invented ones; no child data.
"""

from __future__ import annotations

from dataclasses import dataclass

from hypothesis import strategies as st

from socratic_ai_tutor.shared.lexicon import LeakSpec

# --- lexicon: specs and texts ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Family:
    """A word with the pools its specs draw from, and the near-misses its texts draw from."""

    lexeme: str
    variants: tuple[str, ...]
    allow_patterns: tuple[str, ...]
    transliterations: tuple[str, ...]
    near_misses: tuple[str, ...]


FAMILIES = (
    Family("brave", ("braver", "bravest", "braves", "braving"), ("brave new world",), ("브레이브", "브레이"),
           ("bravery", "bravely", "unbrave", "new", "world", "브레", "용감한")),
    Family("kind", ("kinder", "kindest", "kindly"), ("kind of", "a kind of"), ("카인드",),
           ("kinds", "of", "off", "카인", "친절한")),
    Family("banana", ("bananas",), (), ("바나나", "바나"), ("bananarama", "아바나나", "바나", "맛있는")),
    Family("ice cream", ("ice creams",), ("ice cream soda",), ("아이스크림",), ("ice", "cream", "soda", "아이스", "i scream")),
    Family("sun", ("suns", "sunny"), ("선생님",), ("선", "썬"), ("son", "sung", "선물", "선생", "선생님이", "썬이")),
)
NEUTRAL = ("the", "bird", "is", "very", "big", "small", "happy", "tree", "said", "can", "you", "say", "2", "go", "x")
NEUTRAL_KOREAN = ("이", "는", "를", "새", "나무", "좋아요", "그래요")
SEPARATORS = ("", " ", "  ", "-", ", ", ". ", "!", " … ", "_", "\n", "/", "“", "(", ")", "?")
STRICT_SEPARATORS = tuple(s for s in SEPARATORS if s)  # never empty: neighbouring pieces stay separate words
CASES = (str, str.upper, str.title, str.swapcase)


def _glue(parts: list[tuple[str, int, str]]) -> str:
    return "".join(CASES[case](piece) + separator for piece, case, separator in parts)


def texts_of(pieces: tuple[str, ...] | list[str], *, strict: bool = False, max_size: int = 8) -> st.SearchStrategy[str]:
    """Texts made of the given pieces in random case, glued by random separators (never empty when `strict`)."""
    separators = STRICT_SEPARATORS if strict else SEPARATORS
    return st.lists(
        st.tuples(st.sampled_from(list(pieces)), st.integers(0, len(CASES) - 1), st.sampled_from(separators)),
        max_size=max_size,
    ).map(_glue)


@st.composite
def leak_specs(draw: st.DrawFn, *, allow: bool = True) -> tuple[Family, LeakSpec]:
    """A spec with a random subset of its family's pools. Without `allow`, no allow-pattern."""
    family = draw(st.sampled_from(FAMILIES))
    pick = lambda pool: tuple(draw(st.lists(st.sampled_from(pool), unique=True))) if pool else ()  # noqa: E731
    spec = LeakSpec(
        family.lexeme, pick(family.variants), pick(family.allow_patterns) if allow else (), pick(family.transliterations)
    )
    return family, spec


def pieces_for(family: Family, spec: LeakSpec) -> list[str]:
    letters = [ch for ch in spec.lexeme if ch.isalpha()]
    return [
        *NEUTRAL, *NEUTRAL_KOREAN, *family.near_misses, spec.lexeme, *spec.variants, *spec.allow_patterns,
        *spec.transliterations, *letters, spec.spelled,
    ]


@st.composite
def cases(draw: st.DrawFn, *, allow: bool = True, strict: bool = False) -> tuple[LeakSpec, str]:
    """A spec and a text that often brushes against it."""
    family, spec = draw(leak_specs(allow=allow))
    return spec, draw(texts_of(pieces_for(family, spec), strict=strict))


KOREAN_SYLLABLES = st.text(alphabet="가나다라마바사아자차카타파하이는를", max_size=4)


# --- courses (CUR-I1) --------------------------------------------------------------------------------------------------

from socratic_ai_tutor.curriculum.domain.course import (  # noqa: E402
    AddPlan,
    AddPrerequisite,
    Course,
    CoursePlan,
    MovePlan,
    RemovePrerequisite,
)

COURSE_WORDS = tuple(f"w{n}" for n in range(7))
COURSE_PLAN_IDS = tuple(f"p{n}" for n in range(6))


@st.composite
def j1_courses(draw: st.DrawFn) -> Course:
    """A course that satisfies J of CUR-I1 and nothing more: any plan order, a word introduced once, edges only forward."""
    words = draw(st.permutations(COURSE_WORDS))
    count = draw(st.integers(0, 5))
    cuts = sorted(draw(st.lists(st.integers(0, len(words)), min_size=count, max_size=count)))
    chunks = [tuple(words[a:b]) for a, b in zip([0, *cuts], cuts)][:count]
    plans = tuple(CoursePlan(plan_id, chunk) for plan_id, chunk in zip(draw(st.permutations(COURSE_PLAN_IDS)), chunks))
    position = {word: index for index, plan in enumerate(plans) for word in plan.introduces}
    forward = [(a, b) for a in position for b in position if position[a] < position[b]]
    edges = frozenset(draw(st.lists(st.sampled_from(forward), unique=True))) if forward else frozenset()
    return Course("course-1", plans, edges)


@st.composite
def course_commands(draw: st.DrawFn, course: Course) -> object:
    """Any command, valid or not, drawn mostly from the words and plans the course has."""
    plan_ids = [plan.plan_id for plan in course.plans] or ["p0"]
    words = [word for plan in course.plans for word in plan.introduces] or ["w0"]
    plan = st.sampled_from([*plan_ids, *COURSE_PLAN_IDS])
    word = st.sampled_from([*words, *COURSE_WORDS])
    index = st.integers(-1, len(course.plans) + 1)
    return draw(st.one_of(
        st.builds(AddPlan, plan, st.lists(word, max_size=3).map(tuple), index),
        st.builds(MovePlan, plan, index),
        st.builds(AddPrerequisite, word, word),
        st.builds(RemovePrerequisite, word, word),
    ))


# --- plan versions (CUR-I2, CUR-I3) ------------------------------------------------------------------------------------

from dataclasses import dataclass as _dataclass  # noqa: E402
from datetime import timezone as _timezone  # noqa: E402
from functools import lru_cache  # noqa: E402

from socratic_ai_tutor.curriculum.domain.content import AssetKind as _AssetKind  # noqa: E402
from socratic_ai_tutor.curriculum.domain.plan import (  # noqa: E402
    Approval,
    Approve,
    CreateDraft,
    Edit,
    Fork,
    PlanContent,
    PlanVersion,
    Preapprove,
    Preapproval,
    Publish,
    Reject,
    Retire,
    Status,
    Submit,
)
from tests.property.curriculum.builders import (  # noqa: E402
    CONTENT_DEFECTS,
    EVIDENCE_DEFECTS,
    NOW,
    OTHER_OWN,
    OWN,
    BILINGUAL,
    EDUCATOR,
    SMALL_COMBINATIONS,
    WORD_COMBINATIONS,
    build_content,
    defective,
    version_of,
)

SOURCES = {"in-house": OWN, "other-own": OTHER_OWN}
DEFECTS_OF: dict[str, frozenset[str]] = {}  # content hash -> the content defects injected into it (the ghost record)


@_dataclass(frozen=True)
class Scenario:
    content: PlanContent
    approvals: frozenset
    preapprovals: frozenset
    content_defects: tuple[str, ...]
    evidence_defects: tuple[str, ...]


@lru_cache(maxsize=None)
def scenario(words: tuple[str, ...], l1: bool, source: str, content_defects: tuple[str, ...],
             evidence_defects: tuple[str, ...], assessment: bool = False) -> Scenario:
    sets = {words[0]: "A"} if assessment else None
    base = build_content(words, l1=l1, source=SOURCES[source], word_sets=sets, attach_assessment=assessment)
    content, evidence = defective(base, content_defects, evidence_defects)
    DEFECTS_OF[content.hash] = frozenset(content_defects)
    return Scenario(content, evidence[0], evidence[1], content_defects, evidence_defects)


def _applicable(l1: bool) -> tuple[list[str], list[str]]:
    korean_only = {"missing_l1", "leaking_korean", "korean_not_bilingual"}
    content = [n for n in CONTENT_DEFECTS if l1 or n not in korean_only]
    evidence = [n for n in EVIDENCE_DEFECTS if l1 or n not in korean_only]
    return content, evidence


@st.composite
def scenarios(draw: st.DrawFn, *, clean: bool = False, small: bool = False, uniform: bool = False,
              assessment: bool = False) -> Scenario:
    """A plan with its evidence; `clean` means no defect at all, else zero to two of each kind; `small` a one-word plan;
    `uniform` the same source and no first-language lines, so that one word reads alike in every plan (an item version is
    published once); `assessment` a plan whose first word is assessed and has an assessment picture attached to a step."""
    words = draw(st.sampled_from(SMALL_COMBINATIONS if small else WORD_COMBINATIONS))
    l1 = False if uniform else draw(st.booleans())
    source = "in-house" if uniform else draw(st.sampled_from(sorted(SOURCES)))
    with_assessment = assessment and draw(st.booleans())
    content_names, evidence_names = _applicable(l1)
    if clean:
        return scenario(words, l1, source, (), (), with_assessment)
    content_defects = tuple(draw(st.lists(st.sampled_from(content_names), max_size=2, unique=True)))
    evidence_defects = tuple(draw(st.lists(st.sampled_from(evidence_names), max_size=2, unique=True)))
    return scenario(words, l1, source, tuple(sorted(content_defects)), tuple(sorted(evidence_defects)), with_assessment)


@st.composite
def j2_states(draw: st.DrawFn) -> PlanVersion:
    """A plan version in any status that satisfies J of CUR-I2 and CUR-I3 and nothing more: a published or retired version
    holds a publishable plan with at least its evidence (stale approvals may be there too); drafts and versions in review
    hold anything, with any hashes the statuses do not constrain."""
    status = draw(st.sampled_from(list(Status)))
    version = draw(st.integers(1, 4))
    hex64 = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)
    if status in (Status.PUBLISHED, Status.RETIRED):
        shape = draw(scenarios(clean=True))
        stale = frozenset(draw(st.lists(st.builds(Approval, st.just("stale-asset"), hex64, st.just(EDUCATOR), st.just(NOW)),
                                        max_size=3)))
        return PlanVersion("plan-1", version, status, shape.content, shape.content.hash, shape.content.hash,
                           shape.approvals | stale, shape.preapprovals)
    shape = draw(scenarios())
    content = shape.content
    return PlanVersion(
        "plan-1", version, status, content,
        content.hash if status is Status.IN_REVIEW else draw(st.none() | hex64),
        draw(st.none() | hex64), shape.approvals, shape.preapprovals,
    )


@st.composite
def plan_commands(draw: st.DrawFn, state: PlanVersion) -> object:
    """Any command, valid or not, for a state of the aggregate."""
    other = draw(scenarios())
    asset = draw(st.sampled_from(list(state.content.assets) + list(other.content.assets)))
    approval = st.builds(
        Approval, st.just(asset.asset_id), st.one_of(st.just(asset.content_hash), st.just("0" * 64)),
        st.sampled_from([EDUCATOR, BILINGUAL]), st.just(NOW), st.booleans())
    verdict = st.builds(Preapproval, st.one_of(st.just(asset.text_hash or "1" * 64), st.just("2" * 64)), st.just("verdict-x"))
    return draw(st.one_of(
        st.just(Edit(other.content)), st.just(Submit()), st.just(Reject()), st.just(Publish()), st.just(Retire()),
        st.builds(Fork, st.integers(state.version - 1, state.version + 3)),
        st.builds(Approve, approval), st.builds(Preapprove, verdict),
        st.just(CreateDraft(state.plan_id, state.version, other.content)),
    ))
