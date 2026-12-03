# Fixtures of the safety context

Synthetic structured outputs, shaped like the schemas of `src/socratic_ai_tutor/safety/adapters/prompts.py`. They are **not
recordings of a live model**: no key and no network were used (specs/005-safety tasks T030, T036), and no real child's
words appear in them. Each `claude_*.json` file holds the JSON text a model gateway would hand back for one classifier call;
`faults/` holds the answers a model can give that the domain must refuse.

A recording of the real Claude API (record and replay, `009-platform` FR-PLT-5) replaces them when the gateway exists.
