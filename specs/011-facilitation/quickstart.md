# Quickstart: Facilitation (validation walk-through)

**Spec**: [spec.md](./spec.md) · **Last amended**: 2026-12-02 (FAC-2026-12-02: context created, proposed, not built)

How to check this context once it is built. Commands that use code not yet written name the task that creates it. No step uses real child
data, a real child's voice, a real conference or a real class (FAC-D18); every roster is synthetic.

1. **Domain and invariants (no network, no Docker).** `uv run pytest tests/unit/facilitation tests/property/facilitation` (T020 to T025,
   T040): every `FAC-I1` to `FAC-I6` `pt-init`, `pt-step` and `pt-trace` passes (CI profile: `HYPOTHESIS_PROFILE=ci`; deep profile:
   `HYPOTHESIS_PROFILE=deep`). One invariant: `uv run pytest --invariant FAC-I2`.
2. **A class at the domain tier.** `uv run pytest tests/golden -k "GS-GRP-01 and T0"`: five synthetic children, one silent; each is invited
   within `k` rounds, nobody twice in a row, the silent child released without comment.
3. **The teacher and the floor.** `uv run pytest tests/golden -k "GS-GRP-03 or GS-GRP-04 or GS-GRP-11"`: overlap credits nobody; a command is
   applied before any move decided earlier; a breakout ends when the acknowledgement stops.
4. **Safety.** `uv run pytest tests/golden -k "GS-GRP-05 or GS-GRP-10"` (T046): an attributed flag ends that child's participation and
   the room hears `grp.safe.room`; an unattributed flag pauses Lumi, alerts the teacher and blames nobody.
5. **Privacy and attribution.** `uv run pytest tests/golden -k "GS-GRP-13 or GS-GRP-14 or GS-GRP-09"`: canaries of a child's record never appear
   in a prompt or an utterance; a guest's speech credits nobody.
6. **Rehydration and the crash-point matrix.** `uv run pytest tests/integration/facilitation tests/contract/facilitation` (T033, T042): the
   worker is killed at every node of the room turn graph (contracts/ports.md) and the store and the speech are compared with the uncrashed
   run; where PostgreSQL 16 is installed (the throwaway server of `tests/pg.py`) the same on the real store with the class gate's locks.
7. **A 45-minute class.** `uv run pytest tests/golden -k "GS-GRP-08"` (T061): drift injected at minutes 8 and 20 on the virtual clock; the
   class ends within its budget, the ladder ends in a hand-back with an alert, and `state_tokens_by_minute` is flat.
8. **Mutation.** `python3 tools/run_mutants.py --only FAC-I1 --only FAC-I2 …` (every `FAC-*/mu-n` is killed) and
   `python3 tools/run_mutmut.py facilitation` (T090: the kill score of `facilitation/domain` is at least 90 %, of
   `facilitation/application` at least 80 %).
9. **Formal model.** `formal/facilitation/run.sh` (T033b, still to write, SHOULD): Apalache reports `IndInv` inductive and `Init ⇒ IndInv`, and
   TLC finds no violation within the bounds; MUST before a real class.
10. **Traceability.** `python3 tools/check_invariants.py` passes; with code, `python3 tools/check_invariants.py --code --only FAC`.
11. **Teacher console demo (development stack, synthetic roster, a fake room).** Start a class from the console, let the fake children
    speak, pause, take over and release, open a breakout and stop its acknowledgement: the console shows the floor, Lumi's state, the
    alert and the hand-back; no transcript appears (T070, T071).
12. **What a real class needs** (none of it is a step here): the benchmark of the exact configuration (`007` EVL-I6: attribution, echo
    exclusion, floor latency), the pre-registered experiment (`008` OUT-D32), the owner's answers FAC-Q1 to FAC-Q9, and the owner's word.
