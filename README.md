# ArkAcademy AI Tutor

A voice-first AI tutor for young children. The January 2027 MVP teaches Korean five-year-olds basic English vocabulary
through short, scaffolded Socratic voice conversations, resumes an interrupted lesson exactly where it stopped, and proves
its hard behavioural rules with inductive invariants, property-based tests and mutation tests. It launches in Korea with
Ark Academy's families and curriculum; a technical PoC track measures the partners' capabilities (speech, group audio,
vision) in parallel, outside the pilot build.

**Status (2026-11-27)**: specification only. The owner approved the revision after the strategy analysis, with the new
context `010-vision`, ratified the constitution (1.1.1) and accepted the recommendations of section 8 of the proposal; the
legal review under Korean law and the materials only the owner can provide are open. Ten bounded contexts, 53 invariants
with proofs and evidence plans, 60 golden scenarios. The first product code: the Azure AI Speech adapters of the voice
context, with their tests (`006-voice` VOX-D13).

| Where | What |
|---|---|
| [docs/mvp-proposal.md](docs/mvp-proposal.md) | The MVP proposal: strategy and market, the two tracks, scope, architecture, AI evaluation framework, acceptance criteria, timeline, owner decisions |
| [.specify/memory/constitution.md](.specify/memory/constitution.md) | The constitution: principles, the Invariant Evidence Standard, gates |
| [specs/README.md](specs/README.md) | The context map (one spec per bounded context) and the invariant registry |
| `src/arkacademy/`, `tests/` | Product code and its tests: `uv run --extra dev pytest` (the live Azure smoke test runs only with `AZURE_SPEECH_LIVE=1`) |
| [docs/research/](docs/research/) | Research behind decisions, such as the AudAi audio API review (`006` VOX-Q5) |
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
