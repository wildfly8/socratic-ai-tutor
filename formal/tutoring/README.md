# Formal artifacts: tutoring

**Owner**: `001-tutoring` (the runner is `009-platform`'s) · **Last amended**: 2026-11-27 (TUT-2026-11-27 b)

## Spec-time model check (Python, now)

An executable transcription of [data-model.md](../../specs/001-tutoring/data-model.md) §2–§8, used to check the proofs of
[invariants.md](../../specs/001-tutoring/invariants.md) before any product code exists. It is evidence about the model,
not about the code; the code's own property and mutation suites are still required, and this model is their reference
oracle (differential tests: the production `LessonSession` and this model must agree on random command sequences).

| File | What |
|---|---|
| `lesson_model.py` | State, `decide` (§5, §6), `evolve` (§7) of `LessonSession`, as written in the data model |
| `check_lesson_model.py` | Random command sequences (valid and invalid, duplicates, re-executions, stale epochs, clock regressions, pauses, resumes, ends); after every accepted command it checks every state-predicate J of TUT-I1–I10, the history properties computed independently of the state's fields, S-P3.1, and O4 (replaying the log gives the same state) |
| `mutants.py` | Applies the curated mutants of `invariants.md` to the model; every one must be killed |

Run from the repository root:

```bash
python3 formal/tutoring/check_lesson_model.py 4000 500 1
```

```bash
python3 formal/tutoring/mutants.py 1200 400
```

Results on 2026-11-27: 24,000 random lessons clean; 34 curated mutants, 34 killed. The first run found a gap in the
written proofs (coherence conjuncts false in terminal states reached by a closing move) and three equivalent curated
mutants; both were corrected in `invariants.md` (TUT-2026-11-27 b).

## TLA+ model of resume (to do, MUST before the pilot)

`ResumeProtocol.tla` for TUT-P2, checked with Apalache (inductiveness of `IndInv`) and TLC (bounded exploration):
[tasks.md](../../specs/001-tutoring/tasks.md) T033, runner `009-platform` T032.
