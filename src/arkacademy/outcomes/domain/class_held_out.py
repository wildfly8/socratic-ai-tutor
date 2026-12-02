"""The held-out set of a class (specs/008-outcomes OUT-P1 S5, OUT-D31; FR-OUT-16).

A group activity cannot be personalized for one child of a room, so the only safe rule is the 1:1 rule applied to the room: the
class held-out set `H(K)` is the union of the held-out sets of the enrolled children on the roster (`held_out_words`, each as that
child's schedule says now) and, when the class pilot has given the class an arm, the words of the other arm (the ones the teacher
teaches and Lumi must not touch). It is derived every time from the enrollments and the locked class word sets, never stored and
never cached: the roster changes, a child's window opens (a cached set is the counterexample to induction of OUT-P1).

`grown` is the rule for a running activity: a roster change never shrinks the set the activity froze. `joiner_admitted` is the rule
for a child who joins late: Lumi's running activity is offered to them only if none of their held-out words is a word of the
activity; otherwise they stay with the teacher until the plan boundary. `plan_conflicts` is the check of a plan (the words that
`003`'s `words(plan)` names) against the set. Words are compared by item id, whatever the version, as the exposure index does.
"""

from __future__ import annotations

from collections.abc import Iterable

from .enrollment import Enrollment
from .held_out import held_out_words
from .protocol import ProtocolContent
from .words import WordRef, WordSets


def class_held_out_words(
    home: ProtocolContent | None, enrollments: Iterable[Enrollment | None], class_sets: WordSets | None, class_arm: str | None
) -> frozenset[WordRef]:
    """`H(K)`: the union over the roster of each enrolled child's held-out set (empty for a child who is not enrolled, withdrew or
    completed, and for
    a roster read without the home pilot's content) and the other arm's words of the class pilot (none while the class has no arm)."""
    words: set[WordRef] = set()
    if home is not None:
        for enrollment in enrollments:
            words |= held_out_words(home, enrollment)
    if class_sets is not None and class_arm is not None:
        words |= set(class_sets.held_out(class_arm))
    return frozenset(words)


def grown(frozen: Iterable[WordRef], now: Iterable[WordRef]) -> frozenset[WordRef]:
    """The set a running activity must conceal: what it froze and what the roster's sets are now (it never shrinks, S5)."""
    return frozenset(frozen) | frozenset(now)


def plan_conflicts(plan_words: Iterable[str], held: Iterable[WordRef]) -> frozenset[str]:
    """The item ids of `plan_words` that are held out: a plan with any of them must not be used for the class."""
    return frozenset(plan_words) & {word.item_id for word in held}


def joiner_admitted(activity_words: Iterable[str], joiner_held_out: Iterable[WordRef]) -> bool:
    """A child who joins a running activity is offered it only if none of their held-out words is a word of the activity (S5)."""
    return not plan_conflicts(activity_words, joiner_held_out)
