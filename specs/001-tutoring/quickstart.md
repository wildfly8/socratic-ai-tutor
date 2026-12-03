# Quickstart: Tutoring (validation walk-through)

**Spec**: [spec.md](./spec.md) · **Last amended**: 2026-11-30 (TUT-2026-11-30: part B, the application layer, the golden adapter and the process invariants' evidence; before: TUT-2026-11-29)

How to check this context once it is built. Commands that use tools not yet written name the task that creates them.
No step uses real child data or a real child's voice.

1. **Domain and invariants (no network, no Docker; built).**
   `uv run pytest tests/unit/tutoring tests/property/tutoring tests/integration/tutoring` — every `TUT-I1` to `TUT-I10`
   `pt-init`, `pt-step` and `pt-trace` passes (CI profile), with the unit tests, the in-memory `IT-TUT-RH` and the
   differential test against `formal/tutoring/lesson_model.py`. One invariant: `uv run pytest --invariant TUT-I6`. The CI profile
   (500 examples a test): `HYPOTHESIS_PROFILE=ci uv run pytest tests/property/tutoring`. The deep profile (5000 examples):
   `HYPOTHESIS_PROFILE=deep uv run pytest tests/property/tutoring`.
   The interface the application layer builds on is pinned by `uv run pytest tests/unit/tutoring/test_public_api.py`.
2. **The canonical lesson at the domain tier.** `uv run pytest tests/golden -k "GS-FLOW-01 and T0"`: the "brave" lesson
   runs from start to completion with scripted classifications; the event log matches the scenario's assertions.
3. **Rehydration and the crash-point matrix.** `uv run pytest tests/integration/tutoring tests/contract/tutoring` — `IT-TUT-RH` and the same-id race in memory and, where
   PostgreSQL 16 is installed (the throwaway server of `tests/pg.py`, no Docker), on the real repository with the family context's child gate in one transaction
   (`test_postgres_store.py`, `test_postgres_rehydration.py`), and `test_turn_graph_guarantees.py`, which kills the worker at every point of
   [contracts/turn-graph.md](./contracts/turn-graph.md) at each of four responses and compares the store and the speech with the uncrashed run. The Hypothesis machine over the real graph:
   `uv run pytest tests/property/tutoring/test_turn_graph.py`.
3a. **The golden scenarios on the real tutor.** `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS=socratic_ai_tutor.tutoring.adapters.golden_harness:make_harness uv run pytest tests/golden
   tests/property/evaluation/test_replay.py tests/integration/evaluation/test_replay.py`: 79 of the 89 T0 and T1 cells pass, the conformance checks and the replay evidence pass;
   the ten that fail are listed in plan.md ("As built", 2026-11-30) and pinned by `tests/integration/tutoring/test_golden_harness.py`, which needs no variable.
4. **Mutation.** `python3 tools/run_mutants.py --only TUT-I1 --only TUT-I2 …` (every `TUT-*/mu-n` is killed; the
   patches are unified diffs against the source as it stands, so they are rewritten whenever the code around them
   changes) and `python3 tools/run_mutmut.py tutoring` (the kill score of `tutoring/domain` is at least 90 %, of
   `tutoring/application` at least 80 %; the run resumes from `~/.cache/socratic_ai_tutor-mutmut/tutoring` after a stop).
5. **Formal models.** The executable model of the data model (built): `python3 formal/tutoring/check_lesson_model.py 4000 500 1`
   checks every J of TUT-I1 to TUT-I10 with S6.4 and S9.4, and `python3 formal/tutoring/mutants.py 1200 400` kills every curated mutant
   (`pytest tests/property/tutoring/test_model_differential.py` is the domain against it). The TLA+ model of TUT-P2 (T033, still to
   write): `formal/tutoring/run.sh` (`009-platform` T032), where Apalache reports `IndInv` inductive and `Init ⇒ IndInv` and TLC finds
   no violation within the bounds.
6. **Traceability.** `python3 tools/check_invariants.py` passes.
7. **Korean learner at the pipeline tier.** `uv run pytest tests/golden -k "EFL or GS-STOP-04 or GS-ASR-04"`: a Korean
   answer gets a hint (`Partial`), a Korean-accented answer is confirmed, "그만할래" ends the lesson, and a doubtful
   correct check is confirmed but published as unverified recall (synthetic utterances only).
8. **Manual resume demo (development stack, synthetic learner).** Start a lesson in the development web client, answer
   the first question wrongly, kill the API container, restart it and reconnect: the tutor welcomes the child back and
   re-asks the same question at the same hint level; the session's events show one `ResponseRecorded` for the answer, a
   `SessionResumed` with epoch 2, then `ReEngage`.
