# Implementing a bounded context

How a context's code is built here, written from the voice context (`specs/006-voice`, `src/socratic_ai_tutor/voice`,
`tests/**/voice`), which is the worked example. Read the constitution's principles II and III and `AGENTS.md` first.

## Order of work

1. **Spec first.** The context's `spec.md`, `plan.md`, `tasks.md`, `invariants.md`, `data-model.md` and `contracts/` say what
   to build. If building shows a defect or a gap, amend the spec in the same change with a dated History entry
   (`<CODE>-YYYY-MM-DD [letter]`); never weaken an invariant; a question only the owner can answer goes under the spec's
   "Open questions", with a safe default that the code makes a configuration value. Do not guess owner decisions.
2. **Tests first.** Write the test, run it, see it fail for the right reason, then write the code.
3. **Evidence per invariant** (below), then **mutation testing**, then **bookkeeping**.

## Layout

```text
src/socratic_ai_tutor/<ctx>/domain/        pure: the standard library and socratic_ai_tutor.shared only; no I/O, no clock, no randomness
src/socratic_ai_tutor/<ctx>/application/   use cases, ports (Protocols), orchestration; no vendor client, no framework
src/socratic_ai_tutor/<ctx>/adapters/      anti-corruption layers, repositories, vendor clients: the only place they appear
src/socratic_ai_tutor/<ctx>/contracts/     what other contexts may import from this one (types and Protocols, standard library only)
tests/unit/<ctx>/   tests/property/<ctx>/ (strategies.py, oracles.py, test_*.py)   tests/integration/<ctx>/
tests/contract/<ctx>/ (adapters against recorded fixtures)   tests/fixtures/<ctx>/   tests/mutants/<ID>/mu-<n>.patch
```

Every directory under `src` and `tests` has an `__init__.py` (test modules are imported by package path, so two contexts
may both have a `test_gate.py`). Keep the working tree green at every stopping point: write a failing test and then the
code that passes it in the same sitting; never leave a failing test behind.

Contexts reach each other only through `contracts` (import-linter enforces it; `.importlinter`). Domain state machines are
pure (`decide(state, command) -> events | Rejection`, `evolve(state, event) -> state`, or a frozen dataclass whose methods
return `(new_state, effects)`, as `voice.domain.connection.VoiceConnection` does). The application layer receives the
clock (`shared.clock`), ids (`shared.ids`) and everything external through ports.

## Evidence for each invariant `<ID>` (specs/<NNN>/invariants.md lists what each needs)

Every test that is evidence carries `@pytest.mark.invariant("<ID>", "<kind>")` (`tools/check_invariants.py --code` reads the
markers; `pytest --invariant <ID>` runs one invariant's tests). The kinds:

- `pt-init`: the initial state satisfies J (the strengthened invariant).
- `pt-step`: from **every state that satisfies J and nothing else**, every input leads to a state that satisfies J
  (generate states directly from J; do not replay reachable runs: that is not inductiveness). Write the oracles
  (`oracles.py`) from the spec's text, independently of the implementation, and check the step's effects too.
- `pt-trace`: a Hypothesis `RuleBasedStateMachine` from Init with a ghost record kept outside the implementation
  (voice: `tests/property/voice/test_single_speaker.py`).
- `unit`: the concrete examples the spec names (and the refusals, with their exact messages).
- `integration`: the invariant through the application layer with fakes of the neighbours (voice: the runner and the
  gateway hub against a fake tablet, vendors and tutoring service); against PostgreSQL once an adapter exists.
- **Curated mutants** (at least two, as the invariant's `Mutants` line lists them): create each with
  `python3 tools/make_mutant.py <ID>/mu-<n> <file> --old-file … --new-file …` (one deliberate change, the old text exactly once),
  then `python3 tools/run_mutants.py --python .venv/bin/python --only <ID>` must report every one KILLED by that
  invariant's own tests. If a mutant survives, the tests are too weak: fix the tests. A mutant that no test could ever
  tell apart is not a mutant: reword it in `invariants.md` (a clarification, dated) and say so.

## A real PostgreSQL for repository tests

`tests/pg.py` (loaded by `tests/conftest.py`) gives two fixtures: `pg_server` (one throwaway PostgreSQL 16 per test session,
on a Unix socket in a temporary directory; no Docker, no port) and `pg_database` (a fresh empty database per test;
`await pg_database.connect()` returns an `asyncpg` connection, `.dsn` a DSN). Tests that use them are skipped when
PostgreSQL 16 is not installed (`apt install postgresql`). Repositories use `asyncpg` (Apache-2.0); `psycopg` is LGPL-3.0 and
Dependency Rule 4 excludes it except for the one exception the owner accepted on 2026-12-03 (the LangGraph checkpointer of `001-tutoring`). Row-level security, `FOR UPDATE SKIP LOCKED` and forced RLS are exercised in
`tests/infra/test_postgres_harness.py`: copy its way of setting a scope (`select set_config('app.child_id', $1, true)` in the
transaction) and of connecting as a non-superuser role, because a superuser bypasses row-level security.

## Mutation testing and the other gates

```bash
uv run --extra dev pytest                                   # everything; must stay green
python3 tools/check_invariants.py --code --only <CODE>      # markers and patches for this context's invariants
python3 tools/run_mutants.py --python .venv/bin/python --only <ID>     # the curated mutants
python3 tools/run_mutmut.py <ctx> --python .venv/bin/python --show     # >= 90 % on domain, >= 80 % on application
.venv/bin/lint-imports                                      # architecture contracts
python3 tools/check_invariants.py                           # artifact mode: the specs stay consistent
```

`run_mutmut.py` works in a copy of `src` and `tests` kept under `~/.cache/socratic_ai_tutor-mutmut/<contexts>` (not in the working tree),
so several contexts can be measured at once, and a run that is killed (a restart of the machine, a usage limit) RESUMES where it
stopped: only functions whose source changed are mutated again, and the survivors of earlier runs are tested again against the
current tests (mutmut alone remembers a result and would not). Each run rebuilds the map from functions to tests first (about a
minute). `--fresh` starts over, `--ephemeral` uses a throwaway directory, and two runs cannot share one copy. Run it through
`slot.sh` when several workers share the machine (at most two mutation runs at a time).
`python3 tools/run_mutmut.py shared` measures the shared kernel (`src/socratic_ai_tutor/shared`, tests `tests/unit/shared`) as a domain
package (>= 90 %). `tools/run_mutants.py` collects only the test modules that carry the invariant's marker, so a half-written
module elsewhere does not stop it. The tools' own tests (`python3 -m unittest discover -s tools -p 'test_*.py'`) belong to the gate. Survivors are usually error
messages nobody pinned (assert them: `pytest.raises(..., match="^exact message$")`), counters nobody checked twice, state
fields nobody compared whole, and a few equivalent mutants (a default, an unused value): simplify the code so the
equivalent mutant disappears, or leave it. A real behavioural survivor is a missing test.

## Rules that every line obeys

- A learner's words, a guardian's contact, a token, audio or a frame never reach a log line, an exception message, a
  `repr`, a metric or a test fixture: use `shared.childdata` types (the module keeps its name until the mechanical rename of
  the `child` identifiers), hide `repr`, count instead of quote. Test data is synthetic (invented essays, concepts and
  learners); never real learner data (`AGENTS.md`).
- No secret in code, tests, fixtures or docs. Names of environment variables, not values.
- Typed failures at every boundary (a timeout and a typed failure, never an escaping exception); counts, not content.
- Decide on facts, not on facts inferred from other facts (`voice.domain.connection`'s guards test `tts is None`, not
  `mode != SPEAKING`): a state that no run reaches must not make a guard misfire.
- A decoder is total: every input gives a value or a typed error that does not quote the input.
- Do not add a dependency without checking its licence against Dependency Rule 4 (`tests/architecture` checks the closure);
  do not add a framework the constitution does not name.
- Never commit or push: only the owner's word does (`AGENTS.md`). Leave the working tree for the owner.

## Bookkeeping (in the same change as the code)

- `tasks.md`: move each finished task to Done with a line saying what was built and where; add tasks you find.
- `plan.md`: the code tree and "As built and measurements": test counts, mutation scores, defects found, what is not built.
- `spec.md`: a dated History entry, "Current model" status, and any decision (`<CODE>-D<n>`) the build made; questions go to
  "Open questions and pending owner decisions".
- `python3 tools/check_invariants.py` must pass.

## What "done" means for a context

Every invariant has its markers (`--code --only <CODE>` passes) and its curated mutants killed; mutation scores meet the
thresholds; the import contracts hold; the whole suite is green and fast; the specs say what is built and what is not.
What cannot be built here (a vendor's key, a service that does not exist, an owner decision) is behind a port, with a
fake, and listed under "not built" with the reason.
