"""Reading the learner personas from their YAML files (specs/007-evaluation T042, T104)."""

from __future__ import annotations

from pathlib import Path

from socratic_ai_tutor.evaluation.domain.persona import PersonaCard, parse_persona
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError

from .scenario_files import LoadError, read_data


def load_personas(root: Path) -> tuple[dict[str, PersonaCard], tuple[LoadError, ...]]:
    """Every persona under `root` (`<id>.yaml`) by id. A file named other than its persona's id is an error, and so is a voice profile id
    that two personas share (a profile names one voice)."""
    found: dict[str, PersonaCard] = {}
    failed: list[LoadError] = []
    profiles: set[str] = set()
    for path in sorted(root.glob("*.yaml")):
        data = read_data(path)
        if isinstance(data, LoadError):
            failed.append(data)
            continue
        card = parse_persona(data)
        if isinstance(card, Invalid):
            failed.append(LoadError(path.name, card.errors))
        elif card.persona_id != path.stem or card.persona_id in found:
            failed.append(LoadError(path.name, (SpecError("misplaced", "id"),)))
        elif card.voice.profile_id in profiles:
            failed.append(LoadError(path.name, (SpecError("duplicate", "voice.profile"),)))
        else:
            found[card.persona_id] = card
            profiles.add(card.voice.profile_id)
    return found, tuple(failed)
