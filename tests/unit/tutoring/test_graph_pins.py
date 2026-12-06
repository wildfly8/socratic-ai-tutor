"""The versions the crash-point matrix was run against (specs/001-tutoring T167, TUT-Q19; contracts/turn-graph.md "Crash-point matrix").

TUT-P2's evidence is a crash-point matrix over LangGraph's checkpointer with the checkpoint intact, deleted and rewound
(`tests/integration/tutoring/test_crash_matrix.py` on PostgreSQL, `tests/property/tutoring/test_crash_matrix_memory.py` over the in-memory
saver). What a checkpoint holds, when the library writes it, how it replays pending writes and what `interrupt()` returns on a resume are the
library's behaviour, not this repository's, and they can change in a release. `009-platform` pins the packages exactly and checks that the
installed ones are the locked ones (`tests/architecture/test_langgraph_pins.py`); this test is the other half: **the installed versions are the
ones the matrix was last run green against**, recorded here and in plan.md "As built". An upgrade of the pins therefore fails this test until
the matrix has been run again, with the checkpoint intact, deleted and rewound, on the in-memory and the PostgreSQL saver, and the record below
(and plan.md's) has been brought up to date in the same change.
"""

from __future__ import annotations

import importlib.metadata as metadata

import pytest

RECORDED = {
    "langgraph": "1.2.25",
    "langgraph-checkpoint": "4.3.2",
    "langgraph-checkpoint-postgres": "3.2.1",
    "psycopg": "3.3.9",
    "psycopg-pool": "3.3.3",
}
"""The set the crash-point matrix passed on (2026-12-03). `langgraph-checkpoint` is the library's serializer and the base class of every saver; it is
a dependency of the two above and not a pin of its own, but a change of it changes what a checkpoint is."""

MATRIX = ("tests/integration/tutoring/test_crash_matrix.py", "tests/property/tutoring/test_crash_matrix_memory.py")


def installed(names: dict[str, str]) -> dict[str, str | None]:
    found: dict[str, str | None] = {}
    for name in names:
        try:
            found[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            found[name] = None
    return found


def differences(recorded: dict[str, str], present: dict[str, str | None]) -> list[str]:
    """One line per package whose installed version is not the recorded one (or that is not installed)."""
    return [f"{name}: recorded {version}, installed {present.get(name) or 'nothing'}" for name, version in recorded.items() if present.get(name) != version]


def test_the_installed_versions_are_the_ones_the_crash_matrix_was_run_against() -> None:
    changed = differences(RECORDED, installed(RECORDED))
    assert changed == [], (
        "the library of the turn graph's checkpoint changed since the crash-point matrix was last run green against it: "
        + "; ".join(changed)
        + f". Run {' and '.join(MATRIX)} with the checkpoint intact, deleted and rewound, on the in-memory and the PostgreSQL saver, then update "
        "RECORDED here and the record in specs/001-tutoring/plan.md in the same change (TUT-Q19)."
    )


def test_the_comparison_names_every_package_that_differs_and_none_that_does_not() -> None:
    assert differences({"a": "1.0", "b": "2.0", "c": "3.0"}, {"a": "1.0", "b": "2.1", "c": None}) == [
        "b: recorded 2.0, installed 2.1",
        "c: recorded 3.0, installed nothing",
    ]
    assert differences({"a": "1.0"}, {"a": "1.0"}) == []
    assert differences({"a": "1.0"}, {}) == ["a: recorded 1.0, installed nothing"]


def test_a_record_that_differs_from_the_installed_version_fails_the_check() -> None:
    wrong = dict(RECORDED, langgraph="0.0.1")
    with pytest.raises(AssertionError):
        assert differences(wrong, installed(wrong)) == []


def test_the_record_holds_exactly_the_packages_of_the_checkpoint_path() -> None:
    assert set(RECORDED) == {"langgraph", "langgraph-checkpoint", "langgraph-checkpoint-postgres", "psycopg", "psycopg-pool"}
