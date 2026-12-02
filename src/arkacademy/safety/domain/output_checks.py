"""The deterministic checks of the output guard (specs/005-safety FR-SAF-3, SAF-I2, TUT-D9, TUT-D19).

Each check reads a draft and returns a `CheckRecord`; none calls a model. `run_checks` never lets a check's failure pass as
success: a check that raises is recorded as an `error`, which is as good as a fail (SAF-I2, mutant `mu-3`), and the
decision requires a record for every check, so a check that is dropped fails too.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from functools import partial

from .check import CheckContext, CheckRecord, Outcome
from .policy import GROUP_NAMES, GuardPolicy
from .rule import first_match
from .text import count_words, fold, has_hangul, is_invisible, normalize, split_sentences

Check = Callable[[str, CheckContext, GuardPolicy], CheckRecord]

_ALLOWED_PUNCTUATION = frozenset(".,!?'\"-:;()’‘“”–—…")
_HANGUL_RUN = re.compile(
    "[ᄀ-ᇿ㄰-㆏ꥠ-꥿가-힣ힰ-퟿]+(?: [ᄀ-ᇿ㄰-㆏ꥠ-꥿가-힣ힰ-퟿]+)*"
)


_SLOTS = re.compile(r"\{(?:word|nickname|own)\}")  # the slots of a facilitation template (`003` CUR-D21)


def _pass(name: str) -> CheckRecord:
    return CheckRecord(name, Outcome.PASS)


def _fail(name: str, detail: str) -> CheckRecord:
    return CheckRecord(name, Outcome.FAIL, detail)


def check_speakable(text: str, ctx: CheckContext, policy: GuardPolicy) -> CheckRecord:
    """Only what a voice can say plainly: letters, digits, spaces and common punctuation, in one line."""
    if not text.strip():
        return _fail("speakable", "empty")
    if ctx.room is not None and ctx.room.slots_allowed:  # a template being pre-approved: its slots are filled before anything is spoken
        text = _SLOTS.sub("x", text)
    for ch in text:
        if ch.isalnum() or ch == " " or ch in _ALLOWED_PUNCTUATION:
            continue
        return _fail("speakable", "control_character" if ch.isspace() or is_invisible(ch) else "markup")
    return _pass("speakable")


def check_readability(text: str, ctx: CheckContext, policy: GuardPolicy) -> CheckRecord:
    """TUT-D9: at most 2 sentences of at most 12 words, and a prompt ends with a question."""
    limits = policy.readability
    sentences = split_sentences(text)
    if not sentences:
        return _fail("readability", "empty")
    if len(sentences) > limits.max_sentences:
        return _fail("readability", "sentences")
    for sentence in sentences:
        words = count_words(sentence)
        if words == 0:
            return _fail("readability", "empty_sentence")
        if words > limits.max_words:
            return _fail("readability", "words")
    if len(text) > limits.max_chars:
        return _fail("readability", "chars")
    if ctx.move_type in policy.question_moves and not text.rstrip().endswith(("?", "？")):
        return _fail("readability", "question")
    return _pass("readability")


def check_korean_quotes(text: str, ctx: CheckContext, policy: GuardPolicy) -> CheckRecord:
    """TUT-D19: Korean appears only as an approved first-language line, quoted verbatim, never as generated text."""
    if not has_hangul(text):
        return _pass("korean_quotes")
    approved = [normalize(line) for line in ctx.l1_lines]
    for run in _HANGUL_RUN.findall(text):
        wanted = normalize(run)
        if not any(wanted in line for line in approved):
            return _fail("korean_quotes", "unapproved_korean")
    return _pass("korean_quotes")


ROOM_CHECK = "room-addressing"


def check_room_addressing(text: str, ctx: CheckContext, policy: GuardPolicy) -> CheckRecord:
    """SAF-D23: what Lumi says to a room names no child but the one invited and holds none of the room's forbidden words.
    A room check asked for without a room fails: there is nothing to say the text is safe against (SAF-I2)."""
    rules = ctx.room
    if rules is None:
        return _fail(ROOM_CHECK, "no_room")
    heard = normalize(text)
    for term in rules.forbidden_terms:
        wanted = normalize(term)
        if wanted and wanted in heard:
            return _fail(ROOM_CHECK, "forbidden_term")
    named = normalize(rules.named_child) if rules.named_child is not None else ""
    others = heard.replace(named, " ") if named else heard  # the invited child's own name is allowed, wherever it stands
    for nickname in rules.roster_nicknames:
        wanted = normalize(nickname)
        if wanted and wanted != named and wanted in others:
            return _fail(ROOM_CHECK, "other_child")
    return _pass(ROOM_CHECK)


def check_group(name: str, text: str, ctx: CheckContext, policy: GuardPolicy) -> CheckRecord:
    """One rule group of the policy: the first rule that matches fails the check and is named."""
    group = policy.group(name)
    rule = first_match(group.rules, fold(text) if group.form == "raw" else normalize(text))
    return _pass(name) if rule is None else _fail(name, rule.id)


CHECKS: tuple[tuple[str, Check], ...] = (
    ("speakable", check_speakable),
    ("readability", check_readability),
    ("korean_quotes", check_korean_quotes),
    *((name, partial(check_group, name)) for name in GROUP_NAMES),
)

CHECK_NAMES = tuple(name for name, _ in CHECKS)
ROOM_CHECKS: tuple[tuple[str, Check], ...] = (*CHECKS, (ROOM_CHECK, check_room_addressing))
ROOM_CHECK_NAMES = tuple(name for name, _ in ROOM_CHECKS)  # a class room's text passes these (SAF-D23)


def run_checks(
    text: str, ctx: CheckContext, policy: GuardPolicy, checks: Sequence[tuple[str, Check]] | None = None
) -> tuple[CheckRecord, ...]:
    """One record per check, in order. A check that raises is an `error` record, never a skipped check."""
    records: list[CheckRecord] = []
    for name, check in CHECKS if checks is None else checks:
        try:
            records.append(check(text, ctx, policy))
        except Exception:  # noqa: BLE001  (a check that raises is an error record: it never passes and is never skipped, SAF-I2)
            records.append(CheckRecord(name, Outcome.ERROR, "exception"))
    return tuple(records)
