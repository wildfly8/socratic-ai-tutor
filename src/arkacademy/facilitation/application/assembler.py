"""`ClassAssembler`: the published group plan of `003` as the aggregate's `GroupPlan` (specs/011-facilitation T048, FR-FAC-1).

`003` publishes a plan (`GroupPlanPort.published_plan(plan_id, version, content_hash)`) whose texts are bound to `005`'s `Preapproved`
verdicts by their SHA-256. The aggregate wants a plan whose every line is bound to the hash of its exact text (WF5) and has no slot but
`{nickname}` and `{own}`; so the assembler (1) refuses a plan that is not well formed by `003`'s own `well_formed`, (2) writes each
move's lines in both languages with their verdicts, (3) expands a move with a `{word}` slot into one move per item of each phase that
uses it and asks `005` to pre-approve the exact text (`Preapprover`; a word that cannot be approved is left out and reported, never
improvised), (4) takes the safe-response scripts from `005` by id (`SafeScripts`; a script with no approved line is absent: the
facilitator is silent and hands back, FAC-D10), (5) turns the phases' concealed words into leak specs (`Lexicon`) and the parameters
into the aggregate's, and (6) checks the result with the domain's `problems`. The result is what `OpenClass` carries; a plan that fails
any step is refused with its problems and nothing is opened."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from arkacademy.curriculum.contracts import (
    FacilitationMove,
    GroupPlanPort,
    ItemRef,
    PublishedGroupPlan,
    slots_of,
    well_formed,
)
from arkacademy.curriculum.contracts import MoveKind as PublishedKind
from arkacademy.curriculum.contracts import PhaseKind as PublishedPhaseKind
from arkacademy.facilitation.domain import (
    ClassSession,
    GroupParams,
    GroupPlan,
    Line,
    MoveKind,
    MovePlan,
    Phase,
    PhaseKind,
    PhaseMode,
    PlanRef,
    TurnPattern,
    VerdictRef,
    problems,
    text_hash,
)
from arkacademy.facilitation.domain.values import SCRIPT_KINDS
from arkacademy.shared.lexicon import LeakSpec

PREAPPROVED_POLICY = "005-preapproved"
LANGUAGES = ("ko", "en")


class HeldOut(Protocol):
    """`008`'s `HeldOutPort` as the assembler reads it (OUT-P1 S5): `H(K)` for the roster, read in the class's start, never cached."""

    def held_out_for_class(self, roster: Sequence[str], arm: str | None = None, tx: object | None = None) -> frozenset[ItemRef]: ...
    def joiner_admitted(self, activity_words: Iterable[str], learner_id: str) -> bool: ...


class Preapprover(Protocol):
    """`005`'s pre-approval of one exact text: the verdict id bound to its hash, or None."""

    def preapprove(self, text: str) -> str | None: ...


class SafeScripts(Protocol):
    """`005`'s `group_safe_response(script_id, language)`: an approved line with its verdict id, or None (fail closed)."""

    def line(self, script_id: str, language: str) -> tuple[str, str] | None: ...


class Lexicon(Protocol):
    """What a word of a plan is, for the concealment check: its English lexeme and leak spec."""

    def word(self, ref: ItemRef) -> str | None: ...
    def leak_spec(self, ref: ItemRef) -> LeakSpec | None: ...


@dataclass(frozen=True)
class Assembled:
    plan: GroupPlan | None
    plan_ref: PlanRef | None
    problems: tuple[str, ...]  # fixed codes with where, never a text of the plan
    left_out: tuple[str, ...] = ()  # `move_id:item` expansions `005` could not approve
    held_out: tuple[str, ...] = ()  # `item_id@version` of the class's held-out words: frozen into `ClassOpened`, never in a phase's items


def _kind(kind: PublishedKind) -> MoveKind:
    return MoveKind(kind.value)


class ClassAssembler:
    def __init__(
        self, plans: GroupPlanPort, preapprover: Preapprover, scripts: SafeScripts, lexicon: Lexicon, held_out: HeldOut | None = None
    ) -> None:
        self._plans, self._pre, self._scripts, self._lexicon, self._held = plans, preapprover, scripts, lexicon, held_out
        self._excluded: frozenset[ItemRef] = frozenset()

    def assemble(self, plan_id: str, version: int, content_hash: str, roster: Sequence[str] = (), arm: str | None = None) -> Assembled:
        published = self._plans.published_plan(plan_id, version, content_hash)
        return self.from_published(published, roster, arm)

    def from_published(self, published: PublishedGroupPlan, roster: Sequence[str] = (), arm: str | None = None) -> Assembled:
        held = frozenset() if self._held is None else self._held.held_out_for_class(roster, arm)
        out = self._assemble(published, held)
        return replace(out, held_out=tuple(sorted(f"{r.item_id}@{r.version}" for r in held)))

    def late_joiner_admitted(self, state: ClassSession, learner_id: str) -> bool:
        """A late joiner is offered the running activity only if none of their held-out words is one of its words (OUT-P1 S5). Without a
        port nothing is concealed: the answer is no (fail closed), the child waits for the next phase."""
        if self._held is None:
            return False
        return self._held.joiner_admitted(state.phase.items, learner_id)

    def _assemble(self, published: PublishedGroupPlan, held: frozenset[ItemRef]) -> Assembled:
        self._excluded = held
        found = well_formed(published)
        if found:
            return Assembled(None, None, tuple(f"{p.code}:{p.where}" for p in found[:8]))
        catalog = {m.move_id: m for m in published.moves}
        left_out: list[str] = []
        phases = tuple(self._phase(published, ph, catalog, left_out) for ph in published.phases)
        ladder = tuple(self._lines(catalog[move_id]) for move_id in published.ladder)
        common = tuple(
            self._lines(m)
            for m in published.moves
            if m.kind in (PublishedKind.WAIT_CUE, PublishedKind.RESUME_CUE, PublishedKind.WRAP_UP, PublishedKind.GOODBYE)
        )
        scripts = tuple(s for s in (self._script(sid) for sid in published.safe_scripts) if s is not None)
        plan = GroupPlan(phases, ladder, common, scripts, _params(published))
        issues = problems(plan)
        ref = PlanRef(published.plan_id, published.version, published.content_hash)
        if issues:
            return Assembled(None, None, tuple(f"{p.wf}:{p.where}" for p in issues[:8]), tuple(left_out))
        return Assembled(plan, ref, (), tuple(left_out))

    # -- pieces -------------------------------------------------------------------------------------------------------------------

    def _lines(self, move: FacilitationMove, text_filter: str | None = None) -> MovePlan:
        lines = []
        for language in LANGUAGES:
            t = move.texts.get(language)
            if t is None or not t.verdict_ref:
                continue
            lines.append(Line(language, t.text, VerdictRef(t.verdict_ref, t.text_hash, PREAPPROVED_POLICY, "Preapproved")))
        return MovePlan(move.move_id if text_filter is None else f"{move.move_id}:{text_filter}", _kind(move.kind), tuple(lines))

    def _expanded(self, move: FacilitationMove, ref: ItemRef, left_out: list[str]) -> MovePlan | None:
        word = self._lexicon.word(ref)
        lines = []
        for language in LANGUAGES:
            t = move.texts.get(language)
            if t is None or word is None:
                continue
            text = t.text.replace("{word}", word)
            verdict = self._pre.preapprove(text)
            if verdict is not None:
                lines.append(Line(language, text, VerdictRef(verdict, text_hash(text) or "", PREAPPROVED_POLICY, "Preapproved")))
        if not lines:
            left_out.append(f"{move.move_id}:{ref.item_id}")
            return None
        return MovePlan(f"{move.move_id}:{ref.item_id}", _kind(move.kind), tuple(lines))

    def _phase(self, published: PublishedGroupPlan, ph, catalog: dict[str, FacilitationMove], left_out: list[str]) -> Phase:  # type: ignore[no-untyped-def]
        moves: list[MovePlan] = []
        script: list[str] = []
        items = tuple(r for r in ph.items if r not in self._excluded)  # a held-out word is in no group activity (OUT-P1)
        for move in ph.moves:
            in_script = move.move_id in ph.script and MoveKind(move.kind.value) in SCRIPT_KINDS  # the aggregate says an introduction, an
            if "word" in (
                slots_of(move.texts["ko"].text) or frozenset()
            ):  # invitation, an echo, the wrap-up and the goodbye by its own rules
                expanded = [e for ref in items if (e := self._expanded(move, ref, left_out)) is not None]
                moves.extend(expanded)
                if in_script:
                    script.extend(e.move_id for e in expanded)
            else:
                moves.append(self._lines(move))
                if in_script:
                    script.append(move.move_id)
        specs = tuple(s for ref in ph.conceals if (s := self._lexicon.leak_spec(ref)) is not None)
        items_ids = tuple(ref.item_id for ref in items)
        return Phase(
            ph.phase_id,
            PhaseKind(ph.kind.value),
            ph.budget_s,
            PhaseMode(ph.mode.value),
            TurnPattern(ph.turn_pattern.value),
            tuple(m for m in script if any(x.move_id == m for x in moves)),
            tuple(moves),
            items_ids,
            specs,
            True,
            ph.language,
        )

    def _script(self, script_id: str) -> MovePlan | None:
        lines = []
        for language in LANGUAGES:
            found = self._scripts.line(script_id, language)
            if found is not None:
                text, verdict = found
                lines.append(Line(language, text, VerdictRef(verdict, text_hash(text) or "", PREAPPROVED_POLICY, "Preapproved")))
        from arkacademy.facilitation.domain.values import MoveKind as Kind

        return MovePlan(script_id, Kind.SAFE_RESPONSE, tuple(lines)) if lines else None


def _params(p: PublishedGroupPlan) -> GroupParams:
    q = p.params
    return GroupParams(
        budget_s=q.class_budget_s,
        wrap_up_reserve_s=q.wrap_up_s,
        cap=q.cap,
        max_declines=q.declined_turns,
        turn_window_s=q.turn_window_s,
        longest_silence_s=q.silence_s,
        max_speech_s=q.max_speech_s,
        rung_window_s=q.rung_window_s,
        clear_window_s=q.clear_window_s,
        ack_timeout_s=q.ack_timeout_s,
        tau=q.tau,
        deadman_s=q.deadman_s,
        realize_attempts=q.realization_attempts,
    )


__all__ = ["Assembled", "ClassAssembler", "Lexicon", "Preapprover", "PublishedPhaseKind", "SafeScripts"]
