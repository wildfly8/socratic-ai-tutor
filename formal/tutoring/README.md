# Formal artifacts: tutoring

**Owner**: `001-tutoring` (the runner is `009-platform`'s) · **Last amended**: 2026-12-03 (T155: the executable model is re-derived from the redefined data model, checked, mutated and held to the domain by a differential test; TUT-2026-12-03 c: the TLA+ model of TUT-P2 is about LangGraph's checkpointer, which it treats as lossy; TUT-2026-12-03 b: the earlier model was withdrawn with the vocabulary design; before: TUT-2026-11-29)

## Status (T155, 2026-12-03): the Python model is re-derived

`lesson_model.py` is a new, independent transcription of [data-model.md](../../specs/001-tutoring/data-model.md) §2 to §8 (the Socratic inquiry session): the plan and its well-formedness (WF1 to WF4), the state, `decide` with the
five common rules (§5), the reading of a contribution (§5a) and the evidence of a resolution (§5b), the envelope with the nudge and the follow-ups and the forbidden and concealed terms (§6), `evolve` (§7) and the resume
context (§8). It was written from the data model, not from the code, and **imports nothing of the product**; the withdrawn vocabulary design's model (words, hints, reveals) is gone from these files (its results are in
the history of the repository, commit `71239ce`, and nothing below is carried over from them).

It is **evidence about the model**, and a **reference oracle for the code**: the checker proves nothing about the production domain, but the differential test below makes the domain and the model agree event by event, so
a rule that the model checks and the domain breaks is found there. The code's own property and mutation suites ([invariants.md](../../specs/001-tutoring/invariants.md) "Evidence") are still required and are the
evidence of the invariants for the code.

What the model abstracts, on purpose (the assumptions are those of invariants.md; A3 is the matcher):

- a text is a set of words and a term is one word (`states` is `in`, `covers` is "the element accepts one of the words"): the matcher's own semantics (forms, inflections, phrases, allow-patterns) are the shared kernel's, and its
  metamorphic and mutant tests are the kernel's (`TUT-I6/mu-4` and `mu-5` are mutants of the matcher: not expressible here);
- the guard's verdict on a draft is one of five outcomes (`ok`, `none`, `hash`, `kind`, `revoked`): the safety context is not modelled; WF5 (the fallback texts of the plan) is the plan assembler's, not the aggregate's;
- times are whole seconds, ids are strings.

| File | What |
|---|---|
| `lesson_model.py` | The plan generator with injectable defects (`make_plan`, `inject`, `problems`), the state, `decide` and its guards (`guard_record`, `guard_move`, `guard_pause`, `guard_resume`, `guard_end`), the envelope (§6, rules 1 to 8d, the policy's reasons), `forbidden` and `concealed`, `evolve` (§7, one effect per event type), `fold` (O4), `next_step` and `resume` (§8) |
| `check_lesson_model.py` | Random command sequences (valid and invalid: duplicates and re-executions, stale epochs, clock regressions, wrong prompts, label/text mismatches, leaks, stale verdicts, pauses, resumes, ends, in several moods of the learner); after every accepted command it checks the state predicates J of TUT-I1 to TUT-I10 and their strengthenings (S1.x to S10.x), the **history** predicates computed from the log alone and never from the state's own fields (the open question and its counters, the claims resolved and their evidence, the frustration, the time, the stop and the disclosure; TUT-I7 (d), S9.3, S9.4 included), S-P3.1 (a non-empty envelope), and O4 (replaying the log gives the same state). It keeps its own copy of the constants (`H_SPEC`, `S_SPEC`, `W_SPEC`) and of the reading rule of §5a, so a mutant of the model's constants is caught, not followed. With 1,000 sessions or more it also demands that every move, every rule of §6, every policy reason, every way of `ReEngage`, every outcome and evidence kind and every closing status was reached |
| `mutants.py` | Applies the curated mutants of invariants.md to the model, and seven of its own, by exact source edits (`old` must occur once, or the mutant is reported as not applied); every one must be killed. 47 mutants: 40 of invariants.md's 42 (all but `TUT-I6/mu-4` and `mu-5`, the kernel's) and `TUT-I1/S1.3`, `TUT-I3/S3.2`, `TUT-I4/K`, `TUT-I4/ladder-spent`, `TUT-I5/S5.2`, `TUT-I9/S9.3`, `TUT-I9/S9.4`, which no curated mutant reaches |

The differential test is `tests/property/tutoring/test_model_differential.py`. It loads `lesson_model.py` by path, builds the same plan for both (`real_plan`), drives both with the same random commands, and demands that
they produce the same events, the same state (as a view), the same envelope and policy reason, the same forbidden words, the same resume context and the same answer to "is this plan well formed" (WF1 to WF4, and that every
defect the model injects is one the domain refuses); every J of the oracles of `tests/property/tutoring` holds on the domain's side and its state is the fold of its log; it also demands that the sequences reach every move and every close, and that a model that differs from the domain by one rule is caught (three sensitivity
cases). Its tests carry the `pt-trace` marker of TUT-I1 to TUT-I10.

Run from the repository root:

```bash
python3 formal/tutoring/check_lesson_model.py 4000 500 1      # sessions, steps per session, seed
```

```bash
STRICT_TERMINAL=1 python3 formal/tutoring/check_lesson_model.py 2000 500 7
```

```bash
python3 formal/tutoring/mutants.py 1200 400                    # 47 mutants, every one killed
```

```bash
.venv/bin/python -m pytest tests/property/tutoring/test_model_differential.py -q
```

Results on 2026-12-03:

- `check_lesson_model.py 4000 500 S` clean for the six seeds S = 1 to 6: 24,000 random sessions, 382,060 accepted commands (about 63,700 per seed; per seed 585 to 628 ill-formed plans refused, 168,500 to 174,700 commands
  rejected, about 21,600 to 22,200 duplicates that must change nothing), the coverage requirement met; `STRICT_TERMINAL=1 ... 2000 500 7` clean (2,000 sessions, 31,176 accepted commands).
- `mutants.py 1200 400`: 47 mutants, **47 killed**, none not applied.
- The differential test: 7 tests pass (the domain and the model agree; the sequences reach every move and every close; WF agreement; every defect is refused by the domain; a model that differs is caught).

## TLA+ model of resume (to do, MUST before the pilot)

`ResumeProtocol.tla` for TUT-P2, checked with Apalache (inductiveness of `IndInv`) and TLC (bounded exploration):
[tasks.md](../../specs/001-tutoring/tasks.md) T033, runner `009-platform` T032.

Since TUT-2026-12-03 c (the owner chose LangGraph with its PostgreSQL checkpointer, TUT-D39) the model is of **the event store as the source of truth and a checkpoint that is only an accelerator**
([invariants.md](../../specs/001-tutoring/invariants.md), TUT-P2 S-P2.4 and S-P2.6). Its state is the store (the commands applied, by id), the checkpoint of the thread (its node, the store version it recorded, the attempt
counter with its mark, the pending input) and the connections with their epochs; its actions are the nodes of [contracts/turn-graph.md](../../specs/001-tutoring/contracts/turn-graph.md) (a node's store commit and its
checkpoint as two steps), a worker's crash at any point, a restart, a second connection, and, **new**, the checkpoint's **loss**, its **staleness** (behind the store by any number of commands) and its **rewinding** (to an
earlier checkpoint of the thread, or beyond the store's version after a restore). `IndInv` must hold with every one of those actions, and the properties are those of TUT-P2 (a) to (d): no logical input or move ordinal is applied twice, every command whose commit returned is in the store, the resume
context the graph uses equals `resume(rehydrate(store))` whatever the checkpoint holds, and the first move after a resume is legal. The model of this context's aggregate (the Python model above) does not stand in for it: the two are about different things, the domain and the protocol.
