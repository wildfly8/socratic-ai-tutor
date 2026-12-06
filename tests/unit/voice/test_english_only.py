"""English only, and nothing of the earlier design (006-voice T101; VOX-D25, FR-VOX-3, FR-VOX-9 as rewritten).

The voice of the Socratic AI Tutor speaks English to adults and teenagers. The earlier design (Korean recognition and synthesis,
a character, a picture card, a `display` message, a `languages_detected` field) is withdrawn, and this scan keeps it withdrawn: it reads
every file that belongs to the context (the voice package, its tests, fixtures and mutants, the talk screen in `web/` but not the family
portal, which belongs to `004`) and finds no Hangul, and it reads the voice package's code and finds none of the names of the earlier
design. The tests that say a message of the earlier design is refused name it in order to refuse it, so they are not scanned for names.
"""

from __future__ import annotations

import ast
import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TEXT_SUFFIXES = {".py", ".ts", ".tsx", ".cjs", ".mjs", ".js", ".json", ".html", ".css", ".svg", ".md", ".patch", ".txt", ".toml", ".yaml", ".yml"}
SKIPPED_PARTS = {"__pycache__", "node_modules", "dist", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".hypothesis"}

VOICE = ROOT / "src" / "socratic_ai_tutor" / "voice"
TESTS = ROOT / "tests"
WEB = ROOT / "web"


def _files(base: Path, *, skip_portal: bool = False) -> list[Path]:
    if base.is_file():
        return [base]
    found = []
    for path in sorted(base.rglob("*")):
        relative = path.relative_to(ROOT).parts
        if not path.is_file() or path.suffix not in TEXT_SUFFIXES or SKIPPED_PARTS & set(relative):
            continue
        if skip_portal and "portal" in relative[1:3]:  # web/src/portal, web/tests/portal
            continue
        found.append(path)
    return found


def own_files() -> list[Path]:
    """Every text file that belongs to `006-voice` (the family portal, `web/portal.html` and `web/src/portal`, is `004`'s)."""
    bases: list[tuple[Path, bool]] = [
        (VOICE, False),
        (ROOT / "specs" / "006-voice", False),
        (TESTS / "fixtures" / "voice", False),
        (TESTS / "fakes_voice.py", False),
        (TESTS / "fakes_platform.py", False),
        (WEB / "src", True),
        (WEB / "tests", True),
        (WEB / "index.html", False),
        (WEB / "public", False),
    ]
    for kind in ("unit", "property", "integration", "contract", "e2e"):
        bases.append((TESTS / kind / "voice", False))
    bases += [(TESTS / "e2e" / name, False) for name in ("server.py", "synthetic_audio.py", "talk_screen.cjs", "test_talk_screen.py")]
    bases += [(path, False) for path in sorted((TESTS / "mutants").glob("VOX-*"))]
    return [file for base, skip in bases if base.exists() for file in _files(base, skip_portal=skip)]


def _hangul(text: str) -> list[str]:
    return [c for c in text if unicodedata.name(c, "").startswith("HANGUL")]


OWN = own_files()


@pytest.mark.skipif(not (ROOT / "web").is_dir(), reason="a mutation run copies only src, tests and pyproject.toml: no web/ and no specs/ to scan")
def test_the_scan_finds_the_files_of_the_context_so_that_none_of_the_checks_passes_by_reading_nothing() -> None:
    names = {file.relative_to(ROOT).as_posix() for file in OWN}
    assert len(names) > 120
    for expected in (
        "src/socratic_ai_tutor/voice/application/runner.py",
        "tests/unit/voice/test_english_only.py",
        "tests/e2e/talk_screen.cjs",
        "tests/fixtures/voice/web_protocol.json",
        "web/src/ui/TalkScreen.tsx",
        "web/tests/ui/talkscreen.test.tsx",
        "specs/006-voice/spec.md",
    ):
        assert expected in names, expected
    assert not [n for n in names if "portal" in n.split("/")[1:3]], "the family portal is not this context's"


def test_the_hangul_check_would_find_some() -> None:
    assert _hangul("Socratic") == []
    assert _hangul("a" + chr(0xAC00) + chr(0x1100) + chr(0x3131) + "b") == [chr(0xAC00), chr(0x1100), chr(0x3131)]  # a syllable, a conjoining jamo, a compatibility jamo


@pytest.mark.parametrize("file", OWN, ids=lambda f: f.relative_to(ROOT).as_posix())
def test_no_file_of_the_context_holds_a_hangul_character(file: Path) -> None:
    assert _hangul(file.read_text(encoding="utf-8")) == [], f"{file.relative_to(ROOT)} holds Hangul: the talk screen and the voice are English only"


# --- the names of the earlier design -----------------------------------------------------------------------------------------------


EARLIER_NAMES = frozenset({
    "ENGLISH", "KOREAN", "HANGUL", "DisplayMessage", "DisplayCommand", "display_command", "picture_asset_id", "languages_detected", "language", "languages",
    "SECOND_VOICE", "second_voice", "korean_voice", "english_voice",
})
EARLIER_STRINGS = frozenset({"display", "languages_detected", "picture_asset_id", "ko", "ko-KR", "korean", "hangul"})


def _names_in(source: str) -> tuple[set[str], set[str]]:
    """The identifiers and the string constants of a module (docstrings and comments, which may say what was withdrawn, are neither)."""
    tree = ast.parse(source)
    docstrings = {id(node.body[0].value) for node in ast.walk(tree) if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
    identifiers: set[str] = set()
    strings: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            identifiers.add(node.id)
        elif isinstance(node, ast.Attribute):
            identifiers.add(node.attr)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            identifiers.add(node.name)
        elif isinstance(node, ast.arg | ast.keyword) and node.arg is not None:
            identifiers.add(node.arg)
        elif isinstance(node, ast.alias):
            identifiers.add(node.asname or node.name.split(".")[-1])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            strings.add(node.value)
    return identifiers, strings


def test_the_name_scan_would_find_some() -> None:
    identifiers, strings = _names_in("def f(language): return {'type': 'display'}")
    assert "language" in identifiers and "display" in strings and "display" not in identifiers
    assert _names_in("from x import KOREAN as K\nK")[0] >= {"K"}
    assert _names_in('"""a display message"""\nx = 1') == ({"x"}, set())


@pytest.mark.parametrize("file", sorted(VOICE.rglob("*.py")), ids=lambda f: f.relative_to(ROOT).as_posix())
def test_the_code_of_the_voice_package_names_nothing_of_the_earlier_design(file: Path) -> None:
    identifiers, strings = _names_in(file.read_text(encoding="utf-8"))
    assert not identifiers & EARLIER_NAMES, f"{file.relative_to(ROOT)} names the earlier design: {sorted(identifiers & EARLIER_NAMES)}"
    assert not strings & EARLIER_STRINGS, f"{file.relative_to(ROOT)} holds a string of the earlier design: {sorted(strings & EARLIER_STRINGS)}"
