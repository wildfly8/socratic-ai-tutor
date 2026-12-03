# Formal artifacts: tutoring

**Owner**: `001-tutoring` (the runner is `009-platform`'s) · **Last amended**: 2026-12-03 (TUT-2026-12-03 c: the TLA+ model of TUT-P2 is about LangGraph's checkpointer, which it treats as lossy; TUT-2026-12-03 b: the executable model is withdrawn until it is re-derived from the redefined data model, specs only; before: TUT-2026-11-29, the amendments S6.4 and S9.4 that building the domain found, and `TUT-I6/mu-6`)

## Status (TUT-2026-12-03 b): the Python model must be re-derived

**The executable model below transcribes the data model of the withdrawn vocabulary design** (words, a hint ladder, a reveal, a five-year-old learner), and the invariants it checks and the curated mutants it
kills are the withdrawn design's. `specs/001-tutoring` was redefined on 2026-12-03 as the Socratic inquiry session, so the model is **not evidence** for the restated invariants of
[invariants.md](../../specs/001-tutoring/invariants.md) and no line of that file cites it. **It must be re-derived from the redefined [data-model.md](../../specs/001-tutoring/data-model.md)**: the plan
(`Frame`, `Guide`, `Summarise`; claims with rubrics, concealed terms and misconceptions; the audience), the state (`released`, `articulated`, a question's `ladder`, `redirects`, `follow`, `frus`), `decide` with the
reading of a contribution (§5a) and the evidence of a resolution (§5b), the envelope with the nudge and the follow-ups (§6), `evolve` (§7), the resume context (§8), the checker's predicates for TUT-I1 to TUT-I10 (S1.x to
S10.x as restated, with S6.1, S7.1 and S9.4) and the re-worded curated mutants. That is a later task, **T155** of the tasks of the code wave ([tasks.md](../../specs/001-tutoring/tasks.md), Phase 9); it is
not done in this wave, and these files are not edited here. Until it is done, the differential test `tests/property/tutoring/test_model_differential.py` (the production domain against this model) is withdrawn
with the old domain when the code wave replaces it, and the results below are the history of the withdrawn design. The TLA+ model of resume (last section) is about the protocol, whose steps the redefinition does not
change; since the owner chose LangGraph's checkpointer (TUT-D39) the model must treat the checkpoint as lossy (lost, behind the store or rewound, S-P2.4), and it stays a MUST before the pilot (T033).

## Spec-time model check of the withdrawn design (Python; history until T155)

An executable transcription of §2–§8 of the withdrawn design's data model (the text of commit `71239ce`; [data-model.md](../../specs/001-tutoring/data-model.md) is now the redefined one), used to check the proofs of
the withdrawn design's [invariants.md](../../specs/001-tutoring/invariants.md) before any product code existed. It is evidence about the model,
not about the code; the code's own property and mutation suites are still required, and this model is their reference
oracle (differential tests: the production `LessonSession` and this model must agree on random command sequences:
`tests/property/tutoring/test_model_differential.py`, which loads this file by path; it patches nothing in memory any more).

| File | What |
|---|---|
| `lesson_model.py` | State, `decide` (§5, §6), `evolve` (§7) of `LessonSession`, as written in the withdrawn design's data model, with the evidence grade of a `Correct` answer (TUT-2026-11-27 c) and the concealment of the word of the graded question the lesson is about to ask (S6.4, TUT-D23, TUT-2026-11-29) |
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

Since TUT-2026-12-03 c (the owner chose LangGraph with its PostgreSQL checkpointer, TUT-D39) the model is of **the event store as the source of truth and a checkpoint that is only an accelerator**
([invariants.md](../../specs/001-tutoring/invariants.md), TUT-P2 S-P2.4 and S-P2.6). Its state is the store (the commands applied, by id), the checkpoint of the thread (its node, the store version it recorded, the attempt
counter with its mark, the pending input) and the connections with their epochs; its actions are the nodes of [contracts/turn-graph.md](../../specs/001-tutoring/contracts/turn-graph.md) (a node's store commit and its
checkpoint as two steps), a worker's crash at any point, a restart, a second connection, and, **new**, the checkpoint's **loss**, its **staleness** (behind the store by any number of commands) and its **rewinding** (to an
earlier checkpoint of the thread, or beyond the store's version after a restore). `IndInv` must hold with every one of those actions, and the properties are those of TUT-P2 (a) to (d): no logical input or move ordinal is applied twice, every command whose commit returned is in the store, the resume
context the graph uses equals `resume(rehydrate(store))` whatever the checkpoint holds, and the first move after a resume is legal. The model of this context's aggregate (the Python model above) does not stand in for it: the two are about different things, the domain and the protocol.
