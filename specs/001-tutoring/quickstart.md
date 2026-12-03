# Quickstart: Tutoring (validation walk-through)

**Spec**: [spec.md](./spec.md) · **Last amended**: 2026-12-03 (TUT-2026-12-03 c: the turn graph is LangGraph's, TUT-D39: steps 3, 3b, 4, 5 and 8 name its checks; TUT-2026-12-03 b: rewritten for the inquiry session; before: TUT-2026-11-30)

How to check this context once the code wave has built it (tasks.md, Phase 9). **Today the repository holds the withdrawn vocabulary design's code**: running the commands below against it says nothing about the
redefined model, and some will fail where they name the new scenarios or tasks. Commands that use tools not yet written name the task that creates them. No step uses real learner data or a real learner's voice:
every learner is synthetic.

1. **Domain and invariants (no network, no Docker).**
   `uv run pytest tests/unit/tutoring tests/property/tutoring tests/integration/tutoring` — every `TUT-I1` to `TUT-I10` `pt-init`, `pt-step` and `pt-trace` passes (CI profile), with the unit tests and the in-memory
   `IT-TUT-RH` (T110 to T116, T141 to T150). One invariant: `uv run pytest --invariant TUT-I6`. The CI profile (500 examples a test): `HYPOTHESIS_PROFILE=ci uv run pytest tests/property/tutoring`. The deep profile:
   `HYPOTHESIS_PROFILE=deep uv run pytest tests/property/tutoring`. The interface the application layer builds on is pinned by `uv run pytest tests/unit/tutoring/test_public_api.py`.
2. **The canonical inquiry at the domain tier.** `uv run pytest tests/golden -k "GS-FLOW-01 and T0"`: the inquiry runs from `Frame` to `WrapUp` with scripted labels and the deterministic term matcher; the event
   log matches the scenario's assertions.
3. **Rehydration and the crash-point matrix.** `uv run pytest tests/integration/tutoring tests/contract/tutoring` — `IT-TUT-RH` and the same-id race in memory and, where PostgreSQL 16 is installed (the throwaway
   server of `tests/pg.py`, no Docker), on the real repository with the learner gate in one transaction (`test_postgres_store.py`, `test_postgres_rehydration.py`), and `test_turn_graph_guarantees.py`, which kills
   the worker at every node of the LangGraph graph of [contracts/turn-graph.md](./contracts/turn-graph.md) (before it starts, after its store commit and before its checkpoint, after its checkpoint) at each of four responses and compares
   the store and the speech with the uncrashed run, **with the checkpoint intact, deleted and rewound**, on the in-memory saver and on the PostgreSQL saver in the schema `tutoring_cp` (T125, T152). The Hypothesis machine
   over the real graph: `uv run pytest tests/property/tutoring/test_turn_graph.py`.
3a. **The golden scenarios on the real tutor.** `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS=socratic_ai_tutor.tutoring.adapters.golden_harness:make_harness uv run pytest tests/golden
   tests/property/evaluation/test_replay.py tests/integration/evaluation/test_replay.py`: the T0 and T1 cells of the re-based catalogue pass, the conformance checks and the replay evidence pass; the cells that need
   a neighbour's own checker (the notification of `005`, the progress report of `002`, the partner of `010`) are named in plan.md ("As built" of the code wave) and pinned by
   `tests/integration/tutoring/test_golden_harness.py`, which needs no variable (T131).
3b. **The graph agrees with the domain, and the pins.** `uv run pytest tests/contract/tutoring/test_graph_domain_agreement.py tests/property/tutoring/test_graph_agreement.py tests/unit/tutoring/test_graph_pins.py`:
   the commands the graph commits equal a reference loop's over the same scripted ports, its routing equals `next(s)`, and the installed `langgraph`, `langgraph-checkpoint-postgres` and `psycopg` are the versions the
   crash matrix was run with (T164, T167); `009-platform`'s dependency and licence gate passes with its one named exception, `psycopg` under LGPL-3.0 (T160).
4. **Mutation.** `python3 tools/run_mutants.py --only TUT-I1 --only TUT-I2 …` (every `TUT-*/mu-n` is killed; the patches are unified diffs against the source as it stands, so they are rewritten whenever the code
   around them changes: the redefined invariants' patches are re-made with the code, T141 to T153) and `python3 tools/run_mutmut.py tutoring` (the kill score of `tutoring/domain` is at least 90 %, of
   `tutoring/application` at least 80 %, and the graph's glue code (`graph.py`, `nodes.py`, `turn_state.py`, `parallel.py`, `turn_driver.py`, `checkpointer.py`) at least 80 % on its own run; the run resumes from
   `~/.cache/socratic_ai_tutor-mutmut/tutoring` after a stop; T154, T165).
5. **Formal models.** The executable model of the data model, re-derived from the redefined one (T155): `python3 formal/tutoring/check_lesson_model.py 4000 500 1` checks every J of TUT-I1 to TUT-I10, and
   `python3 formal/tutoring/mutants.py 1200 400` kills every curated mutant (`pytest tests/property/tutoring/test_model_differential.py` is the domain against it). The TLA+ model of TUT-P2 (T033, still to write; its actions include the loss, the staleness and the rewinding of the checkpoint, S-P2.4):
   `formal/tutoring/run.sh` (`009-platform` T032), where Apalache reports `IndInv` inductive and `Init ⇒ IndInv` and TLC finds no violation within the bounds.
6. **Traceability.** `python3 tools/check_invariants.py` passes; with `--code --only TUT` it also checks the markers and that every curated-mutant patch applies (T156).
7. **A stuck learner and an honest explanation at the pipeline tier.** `uv run pytest tests/golden -k "GS-HINT-02 or GS-HINT-04 or GS-SOC-04"`: answers that cover nothing earn scaffolds L1 to L4 in order and then
   the explanation; "this is pointless, I'm lost" and "just tell me" earn the explanation at once; no concealed term appears in any tutor utterance before the question is resolved; the reply to the check-in
   is acknowledged and never credited (synthetic utterances only).
8. **Manual resume demo (development stack, synthetic learner).** Start a session in the development web client, answer the first question with something that covers nothing, kill the API container, restart it
   and reconnect: the tutor welcomes the learner back and re-asks the same question at the same scaffold level; the session's events show one `ResponseRecorded` for the answer, a `SessionResumed` with epoch 2,
   then `ReEngage`. Repeat it with the session's thread deleted from the schema `tutoring_cp` between the kill and the restart: the checkpoint is a resume accelerator (TUT-D2), so the same events follow.
