---
description: "Task list template for a bounded context of ArkAcademy AI Tutor"
---

# Tasks: [CONTEXT NAME]

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first. Each invariant's evidence (property tests, curated mutants, unit and
integration tests) is its own task and comes before the code that enforces the invariant (constitution, principle III).

## Format: `- [ ] T### [P?] [US?] Description with file path`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[US1]…**: the user scenario of spec.md the task serves; setup, foundational and evidence tasks carry none
- Name the exact files; cite the labels the task implements (`FR-[CTX]-n`, `[CTX]-In`, `[CTX]-Pn`, `[CTX]-Dn`)
- A blocked item says what blocks it and who decides

## Open tasks

### Phase 1: Setup

- [ ] T001 [what, where]

### Phase 2: Foundational (blocks every scenario)

- [ ] T010 [what, where]

### Phase 3: Invariant evidence (tests first)

- [ ] T020 [P] [CTX]-I1 evidence: `pt-init`, `pt-step`, `pt-trace` in `tests/property/[ctx]/test_[name].py`; curated
  mutants `mu-1`…`mu-n` in `tests/mutants/[CTX]-I1/`; unit tests in `tests/unit/[ctx]/`; integration tests in
  `tests/integration/[ctx]/`

### Phase 4+: User scenarios in priority order

- [ ] T030 [US1] [what, where]

### Final phase: Polish and cross-cutting

- [ ] T090 [what, where]

## Done

- [x] [DATE] T000 [what was done]

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property (CI profile), integration and golden T0/T1 green; mutmut kill score ≥ 90 % on the changed domain modules; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The context spec's History, Current model, Decisions in force and invariants are amended; contracts and quickstart updated
- [ ] No secrets and no real child data committed
