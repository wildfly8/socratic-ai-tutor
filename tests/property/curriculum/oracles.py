"""Independent oracles for the curriculum evidence: the predicates of the specs written from their text, not from the code.

`oracle_leaks` is `leaks` as contracts/curriculum-api.md and FR-CUR-1 describe it, for texts made of ASCII letters and
digits, Hangul syllables and punctuation (what the generators draw): regular expressions over a text that is folded the
simple way, where the implementation cuts words and compares spans of words.
"""

from __future__ import annotations

import re

LETTER, DIGIT, KOREAN = "a-z", "0-9", "가-힣"
WORD_CHARACTER = f"[{LETTER}{DIGIT}{KOREAN}]"


def fold(text: str) -> str:
    """Case-folded, every run of other characters one space, and a space wherever the kind of character changes."""
    folded = re.sub(f"[^{LETTER}{DIGIT}{KOREAN}]+", " ", text.casefold())
    for left, right in ((LETTER, DIGIT), (DIGIT, LETTER), (LETTER, KOREAN), (KOREAN, LETTER), (DIGIT, KOREAN), (KOREAN, DIGIT)):
        folded = re.sub(f"(?<=[{left}])(?=[{right}])", " ", folded)
    return folded.strip()


def occurrences(folded: str, phrase: str, *, open_end: bool = False) -> list[tuple[int, int]]:
    """Spans of `phrase` (folded words) that start a word and, unless `open_end`, end one; overlaps included."""
    words = r" ".join(re.escape(word) for word in phrase.split())
    ending = "" if open_end else f"(?!{WORD_CHARACTER})"
    pattern = f"(?<!{WORD_CHARACTER})(?=({words}{ending}))"
    return [(match.start(), match.start() + len(match.group(1))) for match in re.finditer(pattern, folded)]


def oracle_leaks(
    text: str,
    lexeme: str,
    variants: tuple[str, ...] = (),
    allow_patterns: tuple[str, ...] = (),
    transliterations: tuple[str, ...] = (),
) -> bool:
    folded = fold(text)
    letters = " ".join(ch for ch in fold(lexeme) if ch != " ")
    matches = [
        span
        for form in (fold(lexeme), letters, *(fold(variant) for variant in variants))
        for span in occurrences(folded, form)
    ]
    matches += [span for item in transliterations for span in occurrences(folded, item, open_end=True)]
    allowed = [
        span
        for pattern in allow_patterns
        for span in occurrences(folded, fold(pattern), open_end=re.search(f"[{KOREAN}]$", fold(pattern)) is not None)
    ]
    return any(not any(a <= start and end <= b for a, b in allowed) for start, end in matches)


# --- CUR-I1: the course ---------------------------------------------------------------------------------------------------


def course_position(course) -> dict[str, int]:
    """`pos(intro(w))` for every introduced word."""
    return {word: index for index, plan in enumerate(course.plans) for word in plan.introduces}


def closure(edges) -> set[tuple[str, str]]:
    """The transitive closure of the prerequisite relation, by repeated composition (Warshall's algorithm)."""
    reach = set(edges)
    nodes = {n for edge in edges for n in edge}
    for middle in nodes:
        for a in nodes:
            for b in nodes:
                if (a, middle) in reach and (middle, b) in reach:
                    reach.add((a, b))
    return reach


def i1_p(course) -> bool:
    """P: (a) the prerequisites are acyclic, (b) each points to a word introduced by a strictly later plan."""
    acyclic = all(a != b for a, b in closure(course.prerequisites))
    position = course_position(course)
    ordered = all(a in position and b in position and position[a] < position[b] for a, b in course.prerequisites)
    return acyclic and ordered


def model_step(plans: list[tuple[str, tuple[str, ...]]], edges: set[tuple[str, str]], command):
    """What the spec says a command does, on a plain model: ('refused', code) or ('ok', plans, edges)."""
    from arkacademy.curriculum.domain.course import AddPlan, AddPrerequisite, MovePlan

    ids = [plan_id for plan_id, _ in plans]
    introduced = {word for _, words in plans for word in words}
    if isinstance(command, AddPlan):
        if command.plan_id in ids:
            return ("refused", "plan_exists")
        if len(set(command.introduces)) != len(command.introduces) or introduced & set(command.introduces):
            return ("refused", "word_introduced")
        if not 0 <= command.index <= len(plans):
            return ("refused", "bad_position")
        return ("ok", [*plans[: command.index], (command.plan_id, command.introduces), *plans[command.index:]], edges)
    if isinstance(command, MovePlan):
        if command.plan_id not in ids:
            return ("refused", "unknown_plan")
        if not 0 <= command.index < len(plans):
            return ("refused", "bad_position")
        moving = plans[ids.index(command.plan_id)]
        rest = [plan for plan in plans if plan[0] != command.plan_id]
        moved = [*rest[: command.index], moving, *rest[command.index:]]
        if moved == plans:
            return ("ok", plans, edges)
        position = {word: i for i, (_, words) in enumerate(moved) for word in words}
        if any(not position[a] < position[b] for a, b in edges):
            return ("refused", "order")
        return ("ok", moved, edges)
    position = {word: i for i, (_, words) in enumerate(plans) for word in words}
    pair = (command.first, command.then)
    if isinstance(command, AddPrerequisite):
        if command.first not in position or command.then not in position:
            return ("refused", "unknown_word")
        if pair in edges:
            return ("ok", plans, edges)
        if command.first == command.then or (command.then, command.first) in closure(edges):
            return ("refused", "cycle")
        if not position[command.first] < position[command.then]:
            return ("refused", "order")
        return ("ok", plans, edges | {pair})
    return ("ok", plans, edges - {pair})


# --- CUR-I2 and CUR-I3: the plan version ------------------------------------------------------------------------------------


def approved_oracle(content, approvals, preapprovals) -> bool:
    """`Approved(content)` from the spec's words: every asset's current hash has an educator approval, every text a verdict
    for its text hash, every Korean text and every item's Korean data an approval by a bilingual educator."""
    from arkacademy.curriculum.domain.content import AssetKind, Language

    for asset in content.assets:
        signed = [a for a in approvals if a.content_hash == asset.content_hash]
        if not signed:
            return False
        if asset.language is Language.KO and not any(a.bilingual for a in signed):
            return False
        if asset.kind is AssetKind.TEXT and not any(p.text_hash == asset.text_hash for p in preapprovals):
            return False
    for item in content.items:
        signed = [a for a in approvals if a.content_hash == item.lexical_hash]
        if not signed or (item.has_korean_data and not any(a.bilingual for a in signed)):
            return False
    return True


def licensed_oracle(content) -> bool:
    """`Licensed(content, commercial)`: the owned licences, and CC BY-NC-SA 4.0 with a recorded agreement."""
    return all(
        asset.source.licence in ("ark-proprietary", "in-house")
        or (asset.source.licence == "CC-BY-NC-SA-4.0" and asset.source.agreement_ref is not None)
        for asset in content.assets
    )


def expected_publish_code(content, approvals, preapprovals, defects_of) -> str | None:
    """None when the plan is publishable, else the first failing predicate in the order complete, approved, licensed.
    Completeness is known from construction: `defects_of` lists the defects injected into the content."""
    from tests.property.curriculum.builders import CONTENT_DEFECTS

    if any(CONTENT_DEFECTS[name][0] == "incomplete" for name in defects_of[content.hash]):
        return "incomplete"
    if not approved_oracle(content, approvals, preapprovals):
        return "unapproved"
    if not licensed_oracle(content) or "unlicensed" in defects_of[content.hash]:
        return "unlicensed"
    return None


def publishable_oracle(state, defects_of) -> bool:
    return expected_publish_code(state.content, state.approvals, state.preapprovals, defects_of) is None


def i2_p(state, defects_of) -> bool:
    """P: published or retired means complete, leak-free, readable, licensed and approved for the exact content."""
    from arkacademy.curriculum.domain.plan import Status

    return state.status not in (Status.PUBLISHED, Status.RETIRED) or publishable_oracle(state, defects_of)


def i2_s2(state) -> bool:
    """S2: a version in review, published or retired holds the content that was submitted."""
    from arkacademy.curriculum.domain.plan import Status

    return state.status is Status.DRAFT or state.content.hash == state.submitted_hash


def j2(state, defects_of) -> bool:
    return i2_p(state, defects_of) and i2_s2(state)


def i3_p(state) -> bool:
    """P of CUR-I3: a published or retired version's content hash is the one it was published with."""
    from arkacademy.curriculum.domain.plan import Status

    return state.status not in (Status.PUBLISHED, Status.RETIRED) or state.content.hash == state.published_hash
