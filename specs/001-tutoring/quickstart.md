# Quickstart: Tutoring (validation walk-through)

**Spec**: [spec.md](./spec.md) · **Last amended**: 2026-11-28 (TUT-2026-11-28 b: the commands that exist today)

How to check this context once it is built. Commands that use tools not yet written name the task that creates them.
No step uses real child data or a real child's voice.

1. **Domain and invariants (no network, no Docker; built).**
   `uv run pytest tests/unit/tutoring tests/property/tutoring tests/integration/tutoring` — every `TUT-I1` to `TUT-I10`
   `pt-init`, `pt-step` and `pt-trace` passes (CI profile), with the unit tests, the in-memory `IT-TUT-RH` and the
   differential test against `formal/tutoring/lesson_model.py`. One invariant: `uv run pytest --invariant TUT-I6`. The deep
   profile: `HYPOTHESIS_PROFILE=deep uv run pytest tests/property/tutoring`.
2. **The canonical lesson at the domain tier.** `uv run pytest tests/golden -k "GS-FLOW-01 and T0"`: the "brave" lesson
   runs from start to completion with scripted classifications; the event log matches the scenario's assertions.
3. **Rehydration and the crash-point matrix (Docker).** `uv run pytest tests/integration/tutoring` — `IT-TUT-RH` and the
   same-id race (today against the in-memory store of `tests/integration/tutoring/store.py`; against PostgreSQL once T014
   exists), and `test_crash_matrix.py` (part B), which kills the worker at every point of
   [contracts/turn-graph.md](./contracts/turn-graph.md) and compares store and resume context with the uncrashed run.
4. **Mutation.** `python3 tools/run_mutants.py --only TUT-I1 --only TUT-I2 …` (every `TUT-*/mu-n` is killed; the
   patches are unified diffs against the source as it stands, so they are rewritten whenever the code around them
   changes) and `python3 tools/run_mutmut.py tutoring` (the kill score of `tutoring/domain` is at least 90 %, of
   `tutoring/application` at least 80 %; the run resumes from `~/.cache/arkacademy-mutmut/tutoring` after a stop).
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
