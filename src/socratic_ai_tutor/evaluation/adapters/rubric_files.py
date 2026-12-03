"""Reading the rubric's words from their YAML file (specs/007-evaluation FR-EVL-5, FR-EVL-6): `tests/golden/rubric/rubric@<v>.yaml`."""

from __future__ import annotations

from pathlib import Path

from socratic_ai_tutor.evaluation.application.rubric_text import RubricText, parse_rubric_text
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError

from .scenario_files import LoadError, read_data


def load_rubric_text(path: Path) -> RubricText | LoadError:
    """The rubric text a file holds; the file is named `rubric@<version>.yaml` after the version it says."""
    data = read_data(path)
    if isinstance(data, LoadError):
        return data
    text = parse_rubric_text(data)
    if isinstance(text, Invalid):
        return LoadError(path.name, text.errors)
    if path.name != f"rubric@{text.version}.yaml":
        return LoadError(path.name, (SpecError("misplaced", "version"),))
    return text
