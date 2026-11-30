# Formal artifacts: tutoring

**Owner**: `001-tutoring` (the runner is `009-platform`'s) · **Last amended**: 2026-11-29 (TUT-2026-11-29: the model carries the amendments S6.4 and S9.4 that building the domain found, and `TUT-I6/mu-6`; before: TUT-2026-11-27 c)

## Spec-time model check (Python, now)

An executable transcription of [data-model.md](../../specs/001-tutoring/data-model.md) §2–§8, used to check the proofs of
[invariants.md](../../specs/001-tutoring/invariants.md) before any product code exists. It is evidence about the model,
not about the code; the code's own property and mutation suites are still required, and this model is their reference
oracle (differential tests: the production `LessonSession` and this model must agree on random command sequences:
`tests/property/tutoring/test_model_differential.py`, which loads this file by path; it patches nothing in memory any more).

| File | What |
|---|---|
| `lesson_model.py` | State, `decide` (§5, §6), `evolve` (§7) of `LessonSession`, as written in the data model, with the evidence grade of a `Correct` answer (TUT-2026-11-27 c) and the concealment of the word of the graded question the lesson is about to ask (S6.4, TUT-D23, TUT-2026-11-29) |
| `check_lesson_model.py` | Random command sequences (valid and invalid, duplicates, re-executions, stale epochs, clock regressions, pauses, resumes, ends; `Correct` answers of both grades and malformed grades); after every accepted command it checks every state-predicate J of TUT-I1–I10, the history properties computed independently of the state's fields (TUT-I7 (d) included), S-P3.1, and O4 (replaying the log gives the same state); since TUT-2026-11-29 also S6.4 (the word of the question that is open, or about to be asked, is concealed; and the `Ask` of a `Check` does not say it) and S9.4 (a recorded request to stop is never lost; and, from the log alone, no teaching move follows one) |
| `mutants.py` | Applies the curated mutants of `invariants.md` to the model, and one of the model's own (`TUT-I9/S9.4`: the response that records a request to stop forgets to raise the flag); every one must be killed |

Run from the repository root:

```bash
python3 formal/tutoring/check_lesson_model.py 4000 500 1
```

```bash
python3 formal/tutoring/mutants.py 1200 400
```

Results on 2026-11-27, after the evidence grade (TUT-2026-11-27 c): 24,000 random lessons clean (six seeds of 4,000,
about 703,000 accepted commands), 2,000 more clean with `STRICT_TERMINAL=1`; 36 curated mutants, 36 killed, including
`TUT-I7/mu-5` (a doubtful answer learned) and `TUT-I7/mu-6` (a confirmation that publishes `Confident` whatever the
answer's grade). The first run of the day (TUT-2026-11-27 b, 34 mutants) found a gap in the written proofs (coherence
conjuncts false in terminal states reached by a closing move) and three equivalent curated mutants; both were corrected
in `invariants.md`.

Results on 2026-11-30 (Pacific: 00:30, after the amendments S6.4 and S9.4, TUT-2026-11-29): `check_lesson_model.py 4000 500 1`
clean (4,000 lessons, 119,563 accepted commands, 306,680 rejected, 40,423 duplicates); `mutants.py 1200 400`: 38 curated mutants,
38 killed, including `TUT-I6/mu-6` (killed by S6.4) and `TUT-I9/S9.4` (killed by S9.4); the differential test
`tests/property/tutoring/test_model_differential.py` passes (3 tests).

## TLA+ model of resume (to do, MUST before the pilot)

`ResumeProtocol.tla` for TUT-P2, checked with Apalache (inductiveness of `IndInv`) and TLC (bounded exploration):
[tasks.md](../../specs/001-tutoring/tasks.md) T033, runner `009-platform` T032.
