# Invariant entry schema

Every invariant in a context's `invariants.md` follows this schema (constitution, principle III).
`tools/check_invariants.py` reads the headings and the bold labels, so keep them verbatim.

## Head of `invariants.md`: the model

State the transition system the proofs are about, or link the section of `data-model.md` that does:

- the state variables, including the history variables the properties mention (the event log is the usual one);
- **Init**;
- the actions: every command through `decide` and `evolve` for an aggregate; for a process, every commit, delivery,
  redelivery, crash, restart and recovery step of every participant;
- the assumptions the proofs rely on, numbered (A1, A2, …), each with the integration test that checks it.

The standard rehydration and upcasting argument may be stated once there and cited as `standard`: by O1 and O2 and
induction on the length of the log, every state rehydrated from a log that `decide` produced satisfies J, because the
store is append-only and written only through `decide` (A1); an upcaster that is the identity on the fields J mentions
preserves J.

## Entry

### [CTX]-[I|P][n] · [Short name]

- **Kind**: aggregate ([Aggregate]) | process ([participants])
- **Enforced by**: [function, guard, transaction or protocol step]
- **P**: [the safety property, precisely]
- **CTI**: [a state that satisfies P, is unreachable, and from which one action violates P], or `none: P is inductive
  because ...`
- **S**: [the strengthening conjuncts, named S1, S2, …], or `none`
- **J**: P ∧ S
- **Proof**:
  - *Init (O1)*: [why the initial state satisfies J]
  - *Consecution (O2)*: [case by case over every action: why J before and the action imply J after]
  - *Implication (O3)*: [why J implies P]
  - *Rehydration and upcasting (O4, O5)*: `standard`, or the specific argument
- **Liveness** (only if claimed): [the property, its fairness assumption, the argument]
- **Evidence**:
  - *Property*: `[ID]/pt-init`; `[ID]/pt-step` ([how J-states are generated]); `[ID]/pt-trace` ([the action mix])
  - *Mutants*: `[ID]/mu-1` [a plausible defect the tests must kill]; `[ID]/mu-2` [...]
  - *Unit*: [the named edge cases]
  - *Integration*: [what of the infrastructure the proof assumes, tested against PostgreSQL]
  - *Golden*: [scenario ids in `007-evaluation`], or `n/a`
  - *Formal*: [model file and checks], or `n/a`
