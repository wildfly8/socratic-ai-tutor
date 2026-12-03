# Socratic AI Tutor

A one-on-one AI tutor that teaches through Socratic dialogue. The scope of 2026-12-03 (`docs/socratic-pivot-2026-12-03.md`) is
the product definition: older learners, English, one learner per session, the owner's own proprietary content. The tutor
resumes an interrupted session exactly where it stopped and proves its hard behavioural rules with inductive invariants,
property-based tests and mutation tests. A technical PoC track measures a vision partner's capabilities, gated and outside
the build.

**Status (2026-12-03)**: the scope change is being applied context by context (removals first, then the rename of the
package, then the redefinition of each context). `docs/mvp-proposal.md` describes the earlier product and is superseded for
the product definition by `docs/socratic-pivot-2026-12-03.md`.

| Where | What |
|---|---|
| [docs/mvp-proposal.md](docs/mvp-proposal.md) | The earlier MVP proposal (superseded for the product definition): strategy and market, the two tracks, scope, architecture, AI evaluation framework, acceptance criteria, timeline, owner decisions |
| [.specify/memory/constitution.md](.specify/memory/constitution.md) | The constitution: principles, the Invariant Evidence Standard, gates |
| [specs/README.md](specs/README.md) | The context map (one spec per bounded context) and the invariant registry |
| `src/socratic_ai_tutor/`, `tests/` | Product code and its tests: `uv run --extra dev pytest`  |
| `specs/NNN-<context>/` | `spec.md`, `plan.md`, `tasks.md`, `invariants.md` (proofs and evidence), and the context's contracts and data model |
| `.claude/skills/speckit-*` | Spec Kit v1.4.5 skills: `/speckit-specify`, `/speckit-plan`, `/speckit-tasks`, `/speckit-analyze`, `/speckit-implement`, … |
| `.specify/templates/` | Templates for bounded-context specs, plans, tasks and invariant entries |
| [tools/check_invariants.py](tools/check_invariants.py), [tools/run_mutants.py](tools/run_mutants.py) | The traceability gate of the Invariant Evidence Standard, and the runner that applies every curated mutant and requires its invariant's tests to fail |
| [formal/tutoring/](formal/tutoring/README.md) | The executable model of the lesson aggregate, its randomized invariant check and its mutant runner (spec-time evidence) |

## Working here

- Read [AGENTS.md](AGENTS.md) (approval rules) and the constitution first.
- A change starts as a dated amendment in the owning context's spec ([specs/README.md](specs/README.md), "How to change a
  context"); a new context needs the owner's approval.
- Before every commit:

```bash
python3 tools/check_invariants.py
```

- The tools' own tests:

```bash
python3 -m unittest discover -s tools -p "test_*.py"
```

- The evidence of the code built so far (the voice context): tests, markers and mutant patches, the curated mutants, and
  the mutation score of the domain package:

```bash
uv run --extra dev pytest
python3 tools/check_invariants.py --code --only VOX
python3 tools/run_mutants.py --python .venv/bin/python
HYPOTHESIS_PROFILE=mutants uv run mutmut run --max-children 4
```
