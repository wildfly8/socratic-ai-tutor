"""The recorded replies of the drafting step, made from synthetic essays (T112). Run `python -m tests.contract.curriculum.draft_fixtures` to
make them again after the prompt, the schema or an essay changed; `test_drafter.py` checks that the committed files are what this makes."""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

from socratic_ai_tutor.curriculum.adapters.drafter import ModelDrafter, RecordingModelPort
from socratic_ai_tutor.curriculum.application.ports import KbDocument, KbText
from socratic_ai_tutor.platform.contracts import FailureKind, ModelFailure, ModelReply, ModelRequest, Usage

DIRECTORY = Path(__file__).resolve().parents[2] / "fixtures" / "curriculum" / "drafts"
ESSAYS = DIRECTORY / "essays"
REPLIES = DIRECTORY / "replies"
CONFIG = "c0nfig-synthetic-1"


def essay(name: str) -> KbText:
    body = (ESSAYS / f"{name}.md").read_text(encoding="utf-8")
    return KbText(KbDocument(f"doc-{name}", f"{name}.md", datetime(2026, 12, 1, tzinfo=UTC)), body, "sha256:" + "0" * 64)


def reply(text: str, stop: str = "end_turn") -> ModelReply:
    return ModelReply(text, "claude-opus-5-5", Usage(100, 50), stop, "curriculum.draft", CONFIG)


def canned() -> dict[str, ModelReply | ModelFailure]:
    """What the recorded model said to each synthetic essay; `unrecorded` is deliberately absent."""
    return {
        "sampling": reply((REPLIES / "valid.json").read_text(encoding="utf-8")),
        "malformed": reply((REPLIES / "malformed.txt").read_text(encoding="utf-8")),
        "refusal": ModelFailure(FailureKind.REFUSED, "curriculum.draft", CONFIG),
        "timeout": ModelFailure(FailureKind.TIMEOUT, "curriculum.draft", CONFIG),
    }


class Scripted:
    def __init__(self, answers: dict[str, ModelReply | ModelFailure]) -> None:
        self.answers = answers

    def complete(self, request: ModelRequest, *, permit: object = None) -> ModelReply | ModelFailure:
        for name, answer in self.answers.items():
            if f"# {_title(name)}" in request.user:
                return answer
        return ModelFailure(FailureKind.UNKNOWN_ROUTE, request.route)


def _title(name: str) -> str:
    return (ESSAYS / f"{name}.md").read_text(encoding="utf-8").splitlines()[0].removeprefix("# ")


def make(directory: Path) -> None:
    drafter = ModelDrafter(RecordingModelPort(Scripted(canned()), directory, {"SOCRATIC_AI_TUTOR_RECORD_DRAFTS": "1"}))
    for name in canned():
        drafter.draft(essay(name))


if __name__ == "__main__":
    make(Path(sys.argv[1]) if len(sys.argv) > 1 else DIRECTORY)
