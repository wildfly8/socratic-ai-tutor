# Quickstart: Tutoring (validation walk-through)

**Spec**: [spec.md](./spec.md) · **Last amended**: 2026-11-27 (TUT-2026-11-27 c)

How to check this context once it is built. Commands that use tools not yet written name the task that creates them.
No step uses real child data or a real child's voice.

1. **Domain and invariants (no network, no Docker).**
   `uv run pytest tests/unit/tutoring tests/property/tutoring` — every `TUT-*/pt-init`, `pt-step` and `pt-trace` passes
   (CI profile). The deep profile: `HYPOTHESIS_PROFILE=deep uv run pytest tests/property/tutoring`.
2. **The canonical lesson at the domain tier.** `uv run pytest tests/golden -k "GS-FLOW-01 and T0"`: the "brave" lesson
   runs from start to completion with scripted classifications; the event log matches the scenario's assertions.
3. **Rehydration and the crash-point matrix (Docker).** `uv run pytest tests/integration/tutoring` — `IT-TUT-RH`, the
   same-id race, and `test_crash_matrix.py`, which kills the worker at every point of
   [contracts/turn-graph.md](./contracts/turn-graph.md) and compares store and resume context with the uncrashed run.
4. **Mutation.** `uv run mutmut run` (paths in `pyproject.toml`), then `uv run python tools/mutation_gate.py
   tutoring/domain --min 90` and `uv run python tools/curated_mutants.py TUT` (both from `009-platform` T030, T031): the
   kill score meets the threshold and every `TUT-*/mu-n` is killed.
5. **Formal model.** `formal/tutoring/run.sh` (`009-platform` T032): Apalache reports `IndInv` inductive and `Init ⇒
   IndInv`; TLC finds no violation within the bounds.
6. **Traceability.** `python3 tools/check_invariants.py` passes.
7. **Korean learner at the pipeline tier.** `uv run pytest tests/golden -k "EFL or GS-STOP-04 or GS-ASR-04"`: a Korean
   answer gets a hint (`Partial`), a Korean-accented answer is confirmed, "그만할래" ends the lesson, and a doubtful
   correct check is confirmed but published as unverified recall (synthetic utterances only).
8. **Manual resume demo (development stack, synthetic learner).** Start a lesson in the development web client, answer
   the first question wrongly, kill the API container, restart it and reconnect: the tutor welcomes the child back and
   re-asks the same question at the same hint level; the session's events show one `ResponseRecorded` for the answer, a
   `SessionResumed` with epoch 2, then `ReEngage`.
