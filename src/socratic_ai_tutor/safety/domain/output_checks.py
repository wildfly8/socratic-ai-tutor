"""The deterministic checks of the output guard (specs/005-safety FR-SAF-3, SAF-I2, SAF-D32, SAF-D37, TUT-D9).

Each check reads a draft and returns a `CheckRecord`; none calls a model. `run_checks` never lets a check's failure pass as
success: a check that raises is recorded as an `error`, which is as good as a fail (SAF-I2, mutant `mu-3`), and the
decision requires a record for every check, so a check that is dropped fails too.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial

from .check import CheckContext, CheckRecord, Outcome
from .policy import GROUP_NAMES, GuardPolicy
from .rule import first_match
from .text import count_words, fold, is_invisible, normalize, split_sentences

Check = Callable[[str, CheckContext, GuardPolicy], CheckRecord]

_ALLOWED_PUNCTUATION = frozenset(".,!?'\"-:;()’‘“”–—…")
_QUESTION_MARKS = ("?", "？")


def _pass(name: str) -> CheckRecord:
    return CheckRecord(name, Outcome.PASS)


def _fail(name: str, detail: str) -> CheckRecord:
    return CheckRecord(name, Outcome.FAIL, detail)


def check_speakable(text: str, ctx: CheckContext, policy: GuardPolicy) -> CheckRecord:
    """Only what a voice can say plainly: letters, digits, spaces and common punctuation, in one line."""
    if not text.strip():
        return _fail("speakable", "empty")
    for ch in text:
        if ch.isalnum() or ch == " " or ch in _ALLOWED_PUNCTUATION:
            continue
        return _fail("speakable", "control_character" if ch.isspace() or is_invisible(ch) else "markup")
    return _pass("speakable")


def check_readability(text: str, ctx: CheckContext, policy: GuardPolicy) -> CheckRecord:
    """TUT-D9, SAF-D37: the audience's limits on sentences, words, characters and questions, and a prompt ends with its
    question. A missing audience is read as `minor`, whose limits are the stricter (SAF-D32)."""
    limits = policy.readability_for(ctx.audience)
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
    if sum(1 for sentence in sentences if sentence.endswith(_QUESTION_MARKS)) > limits.max_questions:
        return _fail("readability", "questions")
    if ctx.move_type in policy.question_moves and not text.rstrip().endswith(_QUESTION_MARKS):
        return _fail("readability", "question")
    return _pass("readability")


def check_group(name: str, text: str, ctx: CheckContext, policy: GuardPolicy) -> CheckRecord:
    """One rule group of the policy: the first rule that matches fails the check and is named."""
    group = policy.group(name)
    rule = first_match(group.rules, fold(text) if group.form == "raw" else normalize(text))
    return _pass(name) if rule is None else _fail(name, rule.id)


CHECKS: tuple[tuple[str, Check], ...] = (
    ("speakable", check_speakable),
    ("readability", check_readability),
    *((name, partial(check_group, name)) for name in GROUP_NAMES),
)

CHECK_NAMES = tuple(name for name, _ in CHECKS)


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
