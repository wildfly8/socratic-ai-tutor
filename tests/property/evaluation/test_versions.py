"""EVL-I1: a version referenced by a run never changes (specs/007-evaluation invariants.md). Property evidence.

pt-init: the initial state (no versions, no runs) satisfies J. pt-step: from every catalog satisfying J (versions of every kind,
drafts and frozen, and runs that pin frozen ones), every command (edit, an edit that changes only a rubric's anchors, freeze,
fork, create a run over any versions) leads to a catalog that satisfies J, and no frozen version changed. pt-trace: random
runs from the empty catalog with a ghost record of every version at the moment it was frozen.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.evaluation.domain.artifacts import Artifact, ArtifactKind, ArtifactRef, ArtifactStatus, Edit, Freeze
from socratic_ai_tutor.evaluation.domain.events import Decision
from socratic_ai_tutor.evaluation.domain.run import EvaluationRun
from tests.property.evaluation.oracles import i1_p, i1_step, text_hash
from tests.property.evaluation.strategies import artifact_contents, catalogs, frozen_artifact

DIGEST = "sha256:" + "d" * 64


@dataclass(frozen=True)
class Catalog:
    artifacts: dict
    runs: tuple


def run_over(artifacts: dict, run_id: str) -> EvaluationRun | None:
    """Create a run over the first frozen suite and rubric of the catalog, if the catalog has both (an input to a J state)."""
    suites = sorted(r for r, a in artifacts.items() if r.kind is ArtifactKind.SUITE and a.status is ArtifactStatus.FROZEN)
    rubrics = sorted(r for r, a in artifacts.items() if r.kind is ArtifactKind.RUBRIC and a.status is ArtifactStatus.FROZEN)
    judges = [artifacts[r] for r in sorted(artifacts) if r.kind is ArtifactKind.JUDGE_CONFIG and artifacts[r].status is ArtifactStatus.FROZEN][:2]
    if not suites or not rubrics:
        return None
    decision = EvaluationRun.create(run_id, DIGEST, artifacts[suites[0]], artifacts[rubrics[0]], judges)
    return None if not isinstance(decision, tuple) else EvaluationRun.rehydrate(decision)


@st.composite
def j_catalogs(draw) -> Catalog:
    artifacts = draw(catalogs())
    runs = tuple(r for r in (run_over(artifacts, f"run-{i}") for i in range(draw(st.integers(0, 2)))) if r is not None)
    return Catalog(artifacts, runs)


def apply_events(artifact: Artifact, decision: Decision) -> Artifact:
    assert isinstance(decision, tuple)
    for event in decision:
        artifact = artifact.evolve(event)
    return artifact


def apply_command(catalog: Catalog, command: tuple) -> Catalog:
    """Run one command through the aggregates; a refused command changes nothing."""
    artifacts, runs = dict(catalog.artifacts), catalog.runs
    name, ref = command[0], command[1]
    artifact = artifacts.get(ref)
    if name in ("edit", "edit_anchors", "freeze") and artifact is not None:
        if name == "freeze":
            artifacts[ref] = apply_events(artifact, artifact.decide(Freeze()))
        else:
            content = command[2] if name == "edit" else (
                {**artifact.value, "anchors": {"text": "changed"}} if isinstance(artifact.value, dict) else None)
            decision = artifact.decide(Edit(content)) if content is not None else None
            if isinstance(decision, tuple):
                artifacts[ref] = apply_events(artifact, decision)
    elif name == "fork" and artifact is not None:
        decision = artifact.fork(command[2])
        new_ref = ArtifactRef(ref.kind, ref.artifact_id, command[2])
        if isinstance(decision, tuple) and new_ref not in artifacts:  # a version is created once (the store's unique stream)
            artifacts[new_ref] = Artifact.rehydrate(decision)  # type: ignore[assignment]
    elif name == "create_run":
        _, suite_ref, rubric_ref, judge_refs, run_id = command
        pinned = [artifacts.get(suite_ref), artifacts.get(rubric_ref), *[artifacts.get(j) for j in judge_refs]]
        if None not in pinned:
            decision = EvaluationRun.create(run_id, DIGEST, pinned[0], pinned[1], pinned[2:])
            if isinstance(decision, tuple):
                created = EvaluationRun.rehydrate(decision)
                runs = (*runs, created)  # type: ignore[assignment]
    return Catalog(artifacts, runs)


def commands_for(catalog: Catalog):
    refs = st.sampled_from(sorted(catalog.artifacts)) if catalog.artifacts else st.nothing()
    suites = [r for r in catalog.artifacts if r.kind is ArtifactKind.SUITE]
    rubrics = [r for r in catalog.artifacts if r.kind is ArtifactKind.RUBRIC]
    judges = [r for r in catalog.artifacts if r.kind is ArtifactKind.JUDGE_CONFIG]
    options = []
    if catalog.artifacts:
        options += [
            st.tuples(st.just("edit"), refs, st.sampled_from(["x", {"a": 1}, {"name": "mvp", "scenarios": []}, [1, 2]])),
            st.tuples(st.just("edit_anchors"), refs),
            st.tuples(st.just("freeze"), refs),
            st.tuples(st.just("fork"), refs, st.integers(1, 6)),
        ]
    if suites and rubrics:
        options.append(st.tuples(st.just("create_run"), st.sampled_from(suites), st.sampled_from(rubrics),
                                 st.lists(st.sampled_from(judges), max_size=2, unique=True).map(tuple) if judges else st.just(()),
                                 st.integers(10, 20).map(lambda n: f"run-{n}")))
    return st.one_of(options) if options else st.nothing()


# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I1", "pt-init")
def test_the_empty_catalog_satisfies_j1() -> None:
    assert i1_p({}, ())


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I1", "pt-step")
@given(j_catalogs(), st.data())
def test_every_command_preserves_j1(catalog: Catalog, data) -> None:
    assert i1_p(catalog.artifacts, catalog.runs)  # the generator draws only J states
    if not catalog.artifacts:
        return
    command = data.draw(commands_for(catalog))
    new = apply_command(catalog, command)
    assert i1_p(new.artifacts, new.runs), (command, new)
    i1_step(catalog.artifacts, new.artifacts)
    assert new.runs[: len(catalog.runs)] == catalog.runs, "a run that exists was changed"


@pytest.mark.invariant("EVL-I1", "pt-step")
@given(j_catalogs(), st.data(), st.integers(1, 5))
def test_a_burst_of_commands_preserves_j1(catalog: Catalog, data, length: int) -> None:
    for _ in range(length):
        if not catalog.artifacts:
            return
        old, command = catalog, data.draw(commands_for(catalog))
        catalog = apply_command(catalog, command)
        assert i1_p(catalog.artifacts, catalog.runs), command
        i1_step(old.artifacts, catalog.artifacts)


@pytest.mark.invariant("EVL-I1", "pt-step")
@given(st.data())
def test_an_edit_that_changes_only_the_anchors_of_a_frozen_rubric_never_gets_through(data) -> None:
    rubric = data.draw(artifact_contents(ArtifactKind.RUBRIC))
    ref = ArtifactRef(ArtifactKind.RUBRIC, "main", 1)
    frozen = frozen_artifact(ref, rubric)
    catalog = Catalog({ref: frozen}, ())
    new = apply_command(catalog, ("edit_anchors", ref))
    assert new.artifacts[ref] == frozen and text_hash(new.artifacts[ref].content) == new.artifacts[ref].frozen_hash


# --- pt-trace ---------------------------------------------------------------------------------------------------------


class VersionsTrace(RuleBasedStateMachine):
    """Random runs from the empty catalog. `ghost` records every version as it was when frozen, outside the implementation."""

    def __init__(self) -> None:
        super().__init__()
        self.catalog = Catalog({}, ())
        self.ghost: dict[ArtifactRef, tuple[str, str]] = {}
        self.created = 0

    @rule(kind=st.sampled_from(list(ArtifactKind)), version=st.integers(1, 3), data=st.data())
    def draft(self, kind: ArtifactKind, version: int, data) -> None:
        ref = ArtifactRef(kind, "main", version)
        if ref in self.catalog.artifacts:
            return
        decision = Artifact.draft(ref, data.draw(artifact_contents(kind)))
        assert isinstance(decision, tuple)
        artifacts = {**self.catalog.artifacts, ref: Artifact.rehydrate(decision)}
        self.catalog = Catalog(artifacts, self.catalog.runs)

    def _step(self, command: tuple) -> None:
        old = self.catalog
        self.catalog = apply_command(old, command)
        i1_step(old.artifacts, self.catalog.artifacts)
        for ref, artifact in self.catalog.artifacts.items():
            if artifact.status is ArtifactStatus.FROZEN:
                self.ghost.setdefault(ref, (artifact.content, artifact.frozen_hash))  # type: ignore[arg-type]

    @rule(data=st.data())
    def edit(self, data) -> None:
        if self.catalog.artifacts:
            ref = data.draw(st.sampled_from(sorted(self.catalog.artifacts)))
            kind = ref.kind
            self._step(("edit", ref, data.draw(artifact_contents(kind))))

    @rule(data=st.data())
    def edit_anchors(self, data) -> None:
        if self.catalog.artifacts:
            self._step(("edit_anchors", data.draw(st.sampled_from(sorted(self.catalog.artifacts)))))

    @rule(data=st.data())
    def freeze(self, data) -> None:
        if self.catalog.artifacts:
            self._step(("freeze", data.draw(st.sampled_from(sorted(self.catalog.artifacts)))))

    @rule(data=st.data(), version=st.integers(1, 6))
    def fork(self, data, version: int) -> None:
        if self.catalog.artifacts:
            self._step(("fork", data.draw(st.sampled_from(sorted(self.catalog.artifacts))), version))

    @rule(data=st.data())
    def create_run(self, data) -> None:
        artifacts = self.catalog.artifacts
        suites = [r for r in artifacts if r.kind is ArtifactKind.SUITE]
        rubrics = [r for r in artifacts if r.kind is ArtifactKind.RUBRIC]
        judges = [r for r in artifacts if r.kind is ArtifactKind.JUDGE_CONFIG]
        if suites and rubrics:
            self.created += 1
            chosen = tuple(data.draw(st.lists(st.sampled_from(judges), max_size=2, unique=True))) if judges else ()
            self._step(("create_run", data.draw(st.sampled_from(suites)), data.draw(st.sampled_from(rubrics)), chosen, f"run-{self.created}"))

    @invariant()
    def j1_holds(self) -> None:
        assert i1_p(self.catalog.artifacts, self.catalog.runs)

    @invariant()
    def a_frozen_version_is_what_it_was_when_frozen(self) -> None:
        for ref, (content, digest) in self.ghost.items():
            artifact = self.catalog.artifacts[ref]
            assert (artifact.status, artifact.content, artifact.frozen_hash) == (ArtifactStatus.FROZEN, content, digest)


TestVersionsTrace = VersionsTrace.TestCase
TestVersionsTrace.pytestmark = [pytest.mark.invariant("EVL-I1", "pt-trace")]
