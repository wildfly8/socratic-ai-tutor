"""The authoring format of a group plan (`content/curriculum/groups/*.yaml`, specs/003-curriculum CUR-D7, CUR-D20 to CUR-D25, T062) and its
import as a draft.

A group plan file starts with `group:` and names its course, its words (`id@version`, item files as for a lesson), its moves (an id, a kind,
the Korean text and the English text, a ladder rung or an activity where it has one), its phases, the ladder, the persona's two lines, the
teacher guide and, optionally, parameters. Every text is marked **draft** unless the file says `draft: false` (CUR-D25: the owner approves
group texts, and until then the mark stays; the mark is part of the hashed content, so clearing it is an edit that needs new approvals, S7).
Nothing is published by importing: a plan arrives as a draft.

Errors name the file and the field and never quote a value.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from typing import Any, cast

from ..domain.content import AgeBand, Asset, AssetKind, Language, Usage
from ..domain.group import GroupMove, GroupPlanContent, GuideRef, PersonaLines, Phase
from ..domain.group_published import ActivityKind, GroupPlanParams, MoveKind, PhaseKind, PhaseMode, TurnPattern
from ..domain.item import ItemRef
from .content_files import BuiltItem, ContentError, _ages, _field, _guarded, _source, _strings

_PARAMS: dict[str, type | tuple[type, ...]] = {
    "class_budget_s": int, "wrap_up_s": int, "cap": int, "declined_turns": int, "turn_window_s": int, "silence_s": int, "max_speech_s": int,
    "rung_window_s": int, "clear_window_s": int, "ack_timeout_s": int, "tau": (int, float), "deadman_s": int, "realization_attempts": int,
}


def _dict(document: Mapping[str, object], key: str, where: str, default: object = ...) -> dict[str, Any]:
    return cast(dict[str, Any], _field(document, key, dict, where, default))


def _list(document: Mapping[str, object], key: str, where: str) -> list[Any]:
    return cast(list[Any], _field(document, key, list, where))


def _enum(kind: Any, value: object, where: str) -> Any:
    try:
        return kind(value)
    except ValueError:
        raise ContentError(where, "is not one of its values") from None


def _refs(document: Mapping[str, object], key: str, items: Mapping[str, BuiltItem], where: str) -> tuple[ItemRef, ...]:
    refs = []
    for reference in _strings(document, key, where, []):
        name, _, number = reference.partition("@")
        found = items.get(name)
        if found is None or str(found.item.ref.version) != (number or "1"):
            raise ContentError(f"{where}.{key}", f"names an item that was not imported: {reference}")
        refs.append(found.item.ref)
    return tuple(refs)


def build_group_plan(document: object, items: Mapping[str, BuiltItem], where: str) -> tuple[str, GroupPlanContent]:
    """A group plan file as the content of a draft."""
    if not isinstance(document, dict):
        raise ContentError(where, "a group plan file is a mapping")
    plan_id = str(_field(document, "group", str, where))
    source = _source(document, where)
    words = [items[name.partition("@")[0]] for name in _strings(document, "words", where) if name.partition("@")[0] in items]
    if len(words) != len(_strings(document, "words", where)):
        raise ContentError(f"{where}.words", "names an item that was not imported")
    assets: dict[str, Asset] = {asset.asset_id: asset for built in words for asset in built.assets}
    by_name = {built.item.item_id: built for built in words}

    def text(asset_id: str, language: Language, content: object, field: str, usage: Usage = Usage.TEACHING) -> str:
        if not isinstance(content, str):
            raise ContentError(field, "is a text")
        assets[asset_id] = _guarded(field, lambda: Asset(asset_id, AssetKind.TEXT, usage, language, source, content))
        return asset_id

    def build_move(entry: dict, at: str) -> GroupMove:
        move_id = str(_field(entry, "id", str, at))
        rung, activity = entry.get("rung"), entry.get("activity")
        return GroupMove(
            move_id, _enum(MoveKind, entry.get("kind"), f"{at}.kind"),
            text(f"{move_id}.ko", Language.KO, entry.get("ko"), f"{at}.ko"),
            text(f"{move_id}.en", Language.EN, entry.get("en"), f"{at}.en"),
            rung if isinstance(rung, int) and not isinstance(rung, bool) else None,
            None if activity is None else _enum(ActivityKind, activity, f"{at}.activity"))

    moves = []
    for index, entry in enumerate(_list(document, "moves", where)):
        at = f"{where}.moves[{index}]"
        if not isinstance(entry, dict):
            raise ContentError(at, "a move is a mapping")
        moves.append(_guarded(at, partial(build_move, entry, at)))
    persona_doc = _dict(document, "persona", where)
    persona = _guarded(f"{where}.persona", lambda: PersonaLines(*(
        text(f"persona.{line}.{lang}", Language.KO if lang == "ko" else Language.EN,
             _field(_dict(persona_doc, line, f"{where}.persona"), lang, str, f"{where}.persona.{line}"),
             f"{where}.persona.{line}.{lang}")
        for line in ("intro", "goodbye") for lang in ("ko", "en"))))
    guide_doc = None if document.get("guide") is None else _dict(document, "guide", where)
    guide = None
    if guide_doc is not None:
        guide = GuideRef(text("guide.ko", Language.KO, guide_doc.get("ko"), f"{where}.guide.ko", Usage.TEACHER),
                         text("guide.en", Language.EN, guide_doc.get("en"), f"{where}.guide.en", Usage.TEACHER))
    def build_phase(entry: dict, at: str) -> Phase:
        activity = entry.get("activity")
        return Phase(
            str(_field(entry, "id", str, at)), _enum(PhaseKind, entry.get("kind"), f"{at}.kind"),
            _field(entry, "budget_s", int, at),  # type: ignore[arg-type]
            _enum(PhaseMode, entry.get("mode", "Whole"), f"{at}.mode"),
            _enum(TurnPattern, entry.get("pattern", "RoomOnly"), f"{at}.pattern"),
            _strings(entry, "script", at), _strings(entry, "moves", at),
            None if activity is None else _enum(ActivityKind, activity, f"{at}.activity"),
            _refs(entry, "items", by_name, at), _refs(entry, "conceals", by_name, at), _strings(entry, "attached", at, []),
            str(entry.get("language", "ko")))

    phases = []
    for index, entry in enumerate(_list(document, "phases", where)):
        at = f"{where}.phases[{index}]"
        if not isinstance(entry, dict):
            raise ContentError(at, "a phase is a mapping")
        phases.append(_guarded(at, partial(build_phase, entry, at)))
    params_doc = _dict(document, "params", where, {})
    values: dict[str, Any] = {}
    for key, value in params_doc.items():
        kind = _PARAMS.get(key)
        if kind is None or isinstance(value, bool) or not isinstance(value, kind):
            raise ContentError(f"{where}.params.{key}", "is not a parameter of a group plan")
        values[key] = value
    drafts = frozenset(assets) if _field(document, "draft", bool, where, True) else frozenset()
    band = _ages(document, "age_band", where)
    content = _guarded(where, lambda: GroupPlanContent(
        str(_field(document, "course", str, where)), tuple(phases), tuple(moves), _strings(document, "ladder", where),
        tuple(built.item for built in words), tuple(assets.values()), GroupPlanParams(**values), persona, guide, AgeBand(*band),
        str(_field(document, "level", str, where)), drafts=drafts))
    return plan_id, content
