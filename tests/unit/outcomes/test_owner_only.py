"""The owner-only actions (AGENTS.md): this context builds the records, guards and state machines for a pilot enrollment, the lock, the
offer and its acceptance, and the decision, and builds nothing that performs them.

These scans fail the build if (1) any module of the package other than `domain/owner.py` constructs an `OwnerWord` (the explicit
command value that every such transition requires is made by a test, and in future by the owner's console, never by this
package), (2) the package or the analysis gains an entry point, a scheduler, a messaging or network client or a subprocess, which is
how something could be sent, offered or locked on its own, or (3) the draft protocol could be locked by any word.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.draft_protocol import draft_content
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes.strategies import at, draft_state, owner

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "src" / "socratic_ai_tutor" / "outcomes"
ANALYSIS = ROOT / "analysis"

# what could reach a family or a partner, run a job or a command line: none of it belongs in this context
FORBIDDEN_IMPORTS = {
    "argparse", "click", "typer", "fire", "optparse", "getopt",  # command lines
    "smtplib", "imaplib", "poplib", "ftplib", "telnetlib", "socket", "ssl", "socketserver", "xmlrpc",  # messages and sockets
    "http", "urllib", "requests", "httpx", "httpcore", "aiohttp", "websockets", "fastapi", "starlette", "uvicorn", "twilio",  # clients
    "subprocess", "sched", "apscheduler", "celery", "schedule", "crontab",  # jobs
}


def sources(*roots: Path) -> list[Path]:
    return sorted(path for root in roots if root.exists() for path in root.rglob("*.py") if "__pycache__" not in path.parts)


def imported(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_the_scans_see_the_package() -> None:
    assert len(sources(PACKAGE)) >= 20 and (PACKAGE / "domain" / "owner.py").exists(), "the scan would pass vacuously"


def test_no_production_module_constructs_the_owners_word() -> None:
    offences = []
    for path in sources(PACKAGE, ANALYSIS):
        if path == PACKAGE / "domain" / "owner.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
                if name == "OwnerWord":
                    offences.append(f"{path.relative_to(ROOT)}:{node.lineno} constructs an OwnerWord")
    assert offences == [], "\n".join(offences)


def test_the_package_has_no_entry_point_no_scheduler_and_no_client_that_could_send_something() -> None:
    offences = []
    for path in sources(PACKAGE, ANALYSIS):
        text = path.read_text(encoding="utf-8")
        if path.name == "__main__.py":
            offences.append(f"{path.relative_to(ROOT)} is an entry point")
        if "__name__ == \"__main__\"" in text or "sys.argv" in text:
            offences.append(f"{path.relative_to(ROOT)} reads a command line or runs as a script")
        for module in sorted(imported(path) & FORBIDDEN_IMPORTS):
            offences.append(f"{path.relative_to(ROOT)} imports {module}")
    assert offences == [], "\n".join(offences)


def test_the_scan_would_catch_an_owner_word_and_a_client(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("import smtplib\nfrom socratic_ai_tutor.outcomes.domain.owner import OwnerWord\nOwnerWord('x')\n", encoding="utf-8")
    assert imported(bad) & FORBIDDEN_IMPORTS == {"smtplib"}
    calls = [n for n in ast.walk(ast.parse(bad.read_text())) if isinstance(n, ast.Call)]
    assert any(isinstance(c.func, ast.Name) and c.func.id == "OwnerWord" for c in calls)


@pytest.mark.parametrize("action", list(OwnerAction))
def test_the_draft_protocol_cannot_be_locked_by_any_word(action: OwnerAction) -> None:
    outcome = P.decide(draft_state(draft_content()), P.Lock(owner(action), at()))
    assert isinstance(outcome, Rejection) and outcome.code in {"owner_word_required", "content_incomplete"}
