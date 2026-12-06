# Quickstart: Learner progress (validation walk-through)

**Spec**: [spec.md](./spec.md) · **Last amended**: 2026-12-03 (LRN-2026-12-03 c: the steps run as built; before: LRN-2026-12-03 b, new file for the concept model)

How to check this context, built by phase 2 (tasks.md). Each step names the task that created the tooling it uses; steps 6 and 10 need work outside this context (T067, T036 and T037). No step uses a real learner: every learner, session and
concept in a test or a fixture is synthetic.

1. **The domain and the five invariants (no network, no Docker; T052 to T058).**
   `uv run pytest tests/unit/progress tests/property/progress` — every `LRN-I1` to `LRN-I4` and `LRN-P1` `pt-init`, `pt-step` and `pt-trace` passes (CI profile), with the unit tests. One invariant: `uv run pytest --invariant LRN-I2`. The deep profile:
   `HYPOTHESIS_PROFILE=deep uv run pytest tests/property/progress`.
2. **A learner over two days, in memory (T058).** `uv run pytest tests/integration/progress -k "week_scenario or understanding"`: a synthetic learner puts a concept into their own words on Monday (`Practicing`, box 2, confidence high, due on Tuesday); a second independent articulation the same day in
   another session does not make it `Understood`; one on Tuesday does; an `Unverified` record after it changes nothing; a `Supported` one demotes it to `Practicing`; an `Explained` one resets the box to 1; the report lists the concepts met, put into words and understood with their days, the week's
   sessions and minutes, and nothing else; the guardian's copy of a minor's report has the same fields and the same cut-off.
3. **Intake against `001`'s language (T052, T059).** `uv run pytest tests/contract/progress`: rows written from `001`'s `@v2` published language give one evidence record for each concept of a resolved question, a session fact for a close with `active_s`, and a typed drop for every malformed
   input, a `@v1` schema, an `Unfinished` resolution and a close without `active_s`; the grade, the labels and the scaffold level are not in any record.
4. **Redelivery, reordering, crashes, revocation (T057, T060).** `uv run pytest tests/integration/progress -k "delivery or postgres"`: the same events delivered twice and out of order give the same state; a crash between the two records of one event applies both or neither; a revocation after the commit stops
   later evidence and a redelivery after a purge brings nothing back; against PostgreSQL (the throwaway server of `tests/pg.py`, no Docker) with `004`'s real gate and its row-level security.
5. **The audit (T058).** The same suite: `audit_reports` re-renders every stored report from the evidence at its cut-off and finds a forged one; `audit_outbox` compares the outbox with `processed_events`.
6. **Across contexts (T061, T067).** `uv run pytest tests/integration/cross` (those scenarios are re-made on the new names by the cross rig's owner, T067; until then this step does not run): `ProgressView.for_curriculum()` feeds `003`'s `next_inquiry`, which returns an unfinished inquiry again and continues after a complete one; a due concept resolves to a published inquiry through `inquiries_for`; the report's text is written
   with `003`'s labels and is not made for a concept the curriculum does not know; a revocation, a deletion and a re-consent behave across progress, vision and safety.
7. **Mutation (T065).** `python3 tools/run_mutants.py --python .venv/bin/python --only LRN-I1 --only LRN-I2 --only LRN-I3 --only LRN-I4 --only LRN-P1` (every `LRN-*/mu-n` is killed; the 21 patches are rewritten with the code) and `python3 tools/run_mutmut.py progress` (the kill score of `progress/domain`
   is at least 90 %, of `progress/application` at least 80 %).
8. **Architecture.** `.venv/bin/lint-imports`: `progress` may not import the platform's model gateway (no model on the report path, LRN-I4 S4.3), and the contexts reach each other only through `contracts`.
9. **Traceability.** `python3 tools/check_invariants.py` passes; with the code built, `python3 tools/check_invariants.py --code --only LRN` also passes.
10. **Manual walk-through (development stack, synthetic learner; after T036 and T037).** Complete a short session on two different days with an independent articulation each time; open the learner's progress screen (`004`) and read the report: the concept moves from met to understood on the
    second day, the sessions and minutes are those of the week, and no line says how the learner felt or did; a minor's guardian opens the same report in the portal; revoke consent and see that no further evidence appears.
