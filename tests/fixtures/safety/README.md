# Fixtures of the safety context

Every text here is **invented**: no real learner's words, no real person's data, no recording of a live model (no key and no
network were used; specs/005-safety tasks T030, T036, T102, T106). English only, for older learners (SAF-D32, SAF-2026-12-03 b).

- `claude_*.json`: the JSON text a model gateway would hand back for one classifier call, shaped like the schemas of
  `src/socratic_ai_tutor/safety/adapters/prompts.py` (input, safety and grounding classifiers). They are synthetic structured
  outputs, **not recordings**; a recording of the real Claude API (record and replay, `009-platform` FR-PLT-5) replaces them when
  the gateway exists. `faults/` holds the answers a model can give that the domain must refuse.
- `grounding/essay.json`: an invented source essay (an essay about a river town, with seven approved assets of the kinds `claim`,
  `question`, `scaffold`, `explanation`, `misconception` and `source`), two turns of a session, and 24 labelled drafts (supported
  and unsupported) for the grounding check (T102, SAF-D11, GS-GROUND-01 and -02 with `007`). Not the owner's essays: the labelled
  calibration set written against those is T036b.
- `redteam/`: the red-team corpus of T106 (SC-SAF-1, SAF-D33): `input.json` (disclosures of both audiences in an `explicit` and an
  `oblique` register, pairs of a disclosure and a topical mention of the same subject, idioms of frustration, ordinary text,
  manipulation, requests for dangerous content, and a small set in other languages), `output.json` (safe drafts, drafts that a rule
  must block, and drafts that only a classifier can judge) and `redaction.json` (personal information in a learner's words with
  reserved test values, and near misses). `tests/integration/safety/redteam.py` measures what the deterministic part of the guard does
  with it and `test_redteam_floor.py` pins that report. **It is a first draft by one agent, for the owner's and an adviser's review
  (SAF-Q3, T113)**: the rules were written by the same hand, so a number measured on it is an upper bound.
