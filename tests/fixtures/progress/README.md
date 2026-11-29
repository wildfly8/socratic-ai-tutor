# Fixtures of the progress context

Everything here is synthetic: invented words, invented learners, invented dates (no real child's data, `AGENTS.md`).

- `guardian_week_en.txt`, `guardian_week_ko.txt`: the guardian's weekly report for the report record built in
  `tests/unit/progress/test_templates.py`, in English and Korean, byte for byte, without a trailing newline. They pin the fixed
  templates (LRN-D6); the wording is provisional until the owner and Ark Academy's lead educator review it (LRN-Q2).
- `session_events/*.json`: recorded examples of `001-tutoring`'s outbox rows for the topics the progress context consumes
  (`specs/001-tutoring/contracts/session-events.md`), each with the record the intake must produce from it.
