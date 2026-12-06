"""The licence gate's rule: Dependency Rule 4 and its one named exception list (specs/009-platform PLT-D38, FR-PLT-23, SC-PLT-12).

Dependency Rule 4: every distribution of the runtime closure of `[project] dependencies` has a permissive licence, which the gate reads
from its installed metadata (`License-Expression`, `License`, the `License ::` classifiers, joined as the architecture test joins them).
The rule has one exception, named in `[[tool.socratic_ai_tutor.gate.licence_exceptions]]` of `pyproject.toml`: a distribution that the
rule refuses passes only if it is listed with the **exact licence text** of its installed metadata, and its listed **parent** is in the
closure and requires it. Every entry also says its **decision**, its **reason** and its **review condition**. The check fails:

- `unlisted:<d>`: a distribution outside the rule that no entry names;
- `licence-changed:<d>`: a listed one whose text is not the entry's (a new licence is a new review, even a permissive one);
- `left-the-closure:<d>`: a listed one that is no longer in the closure, so that the list does not rot;
- `parent-not-in-closure:<d>` and `parent-does-not-require:<d>`: a listed one whose parent is gone or no longer needs it;
- `incomplete:<d>:<field>`: an entry without its decision, reason or review condition (or its distribution, licence or parent);
- `malformed:<d>:<field>` and `unknown-field:<d>:<key>`: a value that is not text, and a key the rule does not read, so that a typo or a
  wider match cannot hide in the list;
- `duplicate:<d>`: two entries for one distribution;
- `not-an-exception:<d>`: an entry for a distribution whose licence is permissive;
- `copyleft:<d>`: **always** for a GPL or AGPL licence, listed or not (an entry cannot except it).

`<d>` is the distribution's name as pip normalises it, or `entry-<n>` (its place in the list, from 1) for an entry that names none. Each
failure has its own test over invented metadata (`tests/unit/platform/test_licences.py`); the real closure and the real list are read by
`tests/architecture/test_import_contracts.py`.

Pure: the standard library only. Reading the installed metadata is the architecture test's.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

__all__ = [
    "COPYLEFT", "FORBIDDEN", "PERMISSIVE", "REQUIRED_FIELDS", "Distribution", "check_licences", "is_permitted", "normalise", "refused",
    "requirement_name",
]

PERMISSIVE = re.compile(
    r"\b(MIT|Apache|BSD|ISC|PSF|Python Software Foundation|MPL|Mozilla Public|HPND|Unlicense|CC0|Zlib)\b", re.IGNORECASE
)
FORBIDDEN = re.compile(r"\b(AGPL|GPL|GNU General Public|GNU Affero|Proprietary|Commercial)\b", re.IGNORECASE)
COPYLEFT = re.compile(r"\b(AGPL|GPL|GNU General Public|GNU Affero)\b", re.IGNORECASE)
"""The licences that no entry can except: the GPL and the AGPL (`LGPL` does not match: there is no word boundary inside it)."""

REQUIRED_FIELDS = ("distribution", "licence", "parent", "decision", "reason", "review_condition")

_NAME_END = re.compile(r"[\s;<>=!~\[(]")
_SEPARATORS = re.compile(r"[-_.]+")


@dataclass(frozen=True)
class Distribution:
    """One distribution of the closure as its installed metadata reads: its licence text and what it requires (extras left out)."""

    name: str
    licence: str
    requires: frozenset[str] = frozenset()


def normalise(name: str) -> str:
    """A distribution's name as pip compares it (PEP 503): lower case, runs of `-`, `_` and `.` as one `-`."""
    return _SEPARATORS.sub("-", name.strip()).lower()


def requirement_name(requirement: str) -> str:
    """The distribution that a `Requires-Dist` line names, normalised: `psycopg[pool] (>=3.2); python_version >= "3.9"` is `psycopg`."""
    return normalise(_NAME_END.split(requirement.strip(), maxsplit=1)[0])


def is_permitted(licence: str) -> bool:
    """Whether Dependency Rule 4 accepts the licence text with no exception: permissive and not one of the forbidden."""
    return FORBIDDEN.search(licence) is None and PERMISSIVE.search(licence) is not None


def refused(closure: Iterable[Distribution]) -> frozenset[str]:
    """The distributions of the closure that the rule refuses before any exception, by normalised name."""
    return frozenset(normalise(d.name) for d in closure if not is_permitted(d.licence))


def _text(entry: Mapping[str, object], field: str) -> str | None:
    value = entry.get(field)
    return value if isinstance(value, str) and value.strip() else None


def check_licences(closure: Iterable[Distribution], entries: Iterable[Mapping[str, object]]) -> tuple[str, ...]:
    """What the gate fails on (see the module's list), sorted; empty when the closure passes with these entries."""
    found = {normalise(d.name): d for d in closure}
    problems: set[str] = set()
    listed: set[str] = set()
    complete: list[tuple[str, Mapping[str, object]]] = []
    for place, entry in enumerate(entries, start=1):
        named = _text(entry, "distribution")
        subject = normalise(named) if named is not None else f"entry-{place}"
        flawed = False
        for field in REQUIRED_FIELDS:
            value = entry.get(field)
            if value is not None and not isinstance(value, str):
                problems.add(f"malformed:{subject}:{field}")
                flawed = True
            elif _text(entry, field) is None:
                problems.add(f"incomplete:{subject}:{field}")
                flawed = True
        for key in entry:
            if key not in REQUIRED_FIELDS:
                problems.add(f"unknown-field:{subject}:{key}")
                flawed = True
        licence = entry.get("licence")
        if isinstance(licence, str) and COPYLEFT.search(licence):
            problems.add(f"copyleft:{subject}")
        if named is not None:
            if subject in listed:
                problems.add(f"duplicate:{subject}")
            listed.add(subject)
        if not flawed:
            complete.append((subject, entry))
    for subject, entry in complete:
        _check_entry(subject, entry, found, problems)
    for name, installed in found.items():
        if is_permitted(installed.licence):
            continue
        if COPYLEFT.search(installed.licence):
            problems.add(f"copyleft:{name}")
        elif name not in listed:
            problems.add(f"unlisted:{name}")
    return tuple(sorted(problems))


def _check_entry(subject: str, entry: Mapping[str, object], found: Mapping[str, Distribution], problems: set[str]) -> None:
    installed = found.get(subject)
    if installed is None:
        problems.add(f"left-the-closure:{subject}")
        return
    licence = str(entry["licence"])
    if installed.licence != licence:
        problems.add(f"licence-changed:{subject}")
    elif is_permitted(licence):
        problems.add(f"not-an-exception:{subject}")
    parent = found.get(normalise(str(entry["parent"])))
    if parent is None:
        problems.add(f"parent-not-in-closure:{subject}")
    elif subject not in {normalise(required) for required in parent.requires}:
        problems.add(f"parent-does-not-require:{subject}")
