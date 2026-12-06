# Fixtures of the progress context

Everything here is synthetic: invented concepts, invented learners, invented dates (no real learner's or learner's data, `AGENTS.md`).

- `learner_week_en.txt`, `guardian_week_en.txt`: the weekly report for the report record built in
  `tests/unit/progress/test_templates.py`, for the learner and for a minor's guardian, byte for byte, without a trailing newline.
  They pin the fixed English templates (LRN-D6, LRN-D16); the wording is provisional until the owner reviews it (LRN-Q2).
- `session_events/*.json`: hand-written examples of `001-tutoring`'s outbox rows, version 2 of its published language, for the topics the
  progress context consumes (`specs/001-tutoring/contracts/session-events.md`), each with what the intake must produce from it in
  three learner zones (UTC, America/Los_Angeles, Pacific/Auckland) or the drop code it must answer. They were written from the contract
  document, one per shape, and are replaced by rows recorded from the tutoring service when it emits them (`tasks.md` T045).
