"""Realization: a model words an invitation, a prompt or a praise where the plan allows, and is never trusted (specs/011-facilitation
FAC-D2, FAC-D23, FAC-P2 (c)).

`ModelRealizer` calls a `ModelPort` (the platform's model gateway at the integration step) with the `ContextView` of the move and
nothing else, under a timeout, and checks the draft: not empty, short, no slot left in it, no other child's nickname, none of the words
the room must not hear. A draft is not state. `attempts` are bounded by `k_r`: the runner commits the pre-approved text after them.
"""

from __future__ import annotations

from typing import Protocol

from arkacademy.facilitation.domain import ContextView

from .ports import Draft, MoveIntent, RealizationFailure

MAX_CHARS = 200


class ModelPort(Protocol):
    def complete(self, prompt: str, *, timeout_s: float) -> str | None:
        """The model's one line, or None when it timed out or refused."""


def build_prompt(intent: MoveIntent, view: ContextView) -> str:
    """What the model sees: the kind of move, the plan items it may use, the addressee's nickname and the words of the one utterance
    a move may echo, and the kinds of the last four moves: the context is constant per call (FAC-D6)."""
    parts = [f"move={intent.kind.value}", f"phase={view.phase_id}", f"items={','.join(view.items)}",
             f"recent={','.join(k.value for k in view.recent)}"]
    parts += [f"nickname={n.reveal()}" for n in view.nicknames]
    parts += [f"own={u.reveal()}" for u in view.utterances]
    return "\n".join(parts)


class ModelRealizer:
    def __init__(self, model: ModelPort, model_id: str = "model-synthetic", forbidden: frozenset[str] = frozenset(),
                 other_nicknames: frozenset[str] = frozenset()) -> None:
        self._model, self._id = model, model_id
        self._forbidden = frozenset(w.casefold() for w in forbidden)
        self._others = frozenset(n.casefold() for n in other_nicknames)

    def realize(self, intent: MoveIntent, view: ContextView, *, timeout_s: float) -> Draft | RealizationFailure:
        try:
            text = self._model.complete(build_prompt(intent, view), timeout_s=timeout_s)
        except TimeoutError:
            return RealizationFailure("timeout")
        except Exception:  # noqa: BLE001  a vendor's failure is a typed failure, never an escaping exception (FAC-P2)
            return RealizationFailure("refused")
        if text is None:
            return RealizationFailure("timeout")
        text = text.strip()
        if not text:
            return RealizationFailure("empty")
        folded = text.casefold()
        named = {n.reveal().casefold() for n in view.nicknames}
        if (len(text) > MAX_CHARS or "{" in text or "}" in text or any(w in folded for w in self._forbidden)
                or any(n in folded for n in self._others - named)):
            return RealizationFailure("invalid")
        return Draft(text, self._id)
