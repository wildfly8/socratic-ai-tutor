"""Reading the child personas and the glossed calibration items from their YAML files (specs/007-evaluation T042)."""

from __future__ import annotations

from pathlib import Path

from socratic_ai_tutor.evaluation.domain.persona import GlossedTranscript, PersonaCard, parse_glossed_transcript, parse_persona
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError

from .scenario_files import LoadError, read_data


def load_personas(root: Path) -> tuple[dict[str, PersonaCard], tuple[LoadError, ...]]:
    """Every persona under `root` (`<id>.yaml`) by id; a file named other than its persona's id is an error."""
    found: dict[str, PersonaCard] = {}
    failed: list[LoadError] = []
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
        else:
            found[card.persona_id] = card
    return found, tuple(failed)


def load_glossed_items(path: Path) -> tuple[tuple[GlossedTranscript, ...], tuple[LoadError, ...]]:
    """The calibration items of a file (`items:` a list), each decoded; an item that is not glossed is an error, not skipped."""
    data = read_data(path)
    if isinstance(data, LoadError):
        return (), (data,)
    if not isinstance(data, dict) or set(data) != {"items"} or not isinstance(data["items"], list):
        return (), (LoadError(path.name, (SpecError("bad_type", ""),)),)
    items: list[GlossedTranscript] = []
    failed: list[LoadError] = []
    for index, raw in enumerate(data["items"]):
        parsed = parse_glossed_transcript(raw)
        if isinstance(parsed, Invalid):
            failed.append(LoadError(f"{path.name}[{index}]", parsed.errors))
        else:
            items.append(parsed)
    ids = [i.item_id for i in items]
    if len(ids) != len(set(ids)):
        failed.append(LoadError(path.name, (SpecError("duplicate", "items"),)))
    return tuple(items), tuple(failed)
