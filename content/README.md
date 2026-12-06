# Content

Teaching content of the Socratic AI Tutor. Nothing here is published, approved or shown to any learner.

- `kb/`: the owner's own essays, exported from the owner's knowledge base as markdown with a front-matter block (`kb_file_id`, `kb_name`,
  `kb_modified_time`; other keys are ignored). Only top-level essays are admitted (`specs/003-curriculum/contracts/knowledge-base-importer.md`).
  The selection of the first two essays (`zeno-incomplete-definition.md`, `lottery-epistemic-closure.md`) is provisional: the coordinating
  session made it on 2026-12-03 under the owner's blanket instruction, and the owner's confirmation or replacement is open (`003` T101, CUR-Q13).
- `inquiries/drafts/`: draft inquiry files in the authoring format (`specs/003-curriculum/contracts/curriculum-api.md`), every unit
  `authorship: ai-drafted` (drafted in an assistant session, `draft_ref.route: assistant-session`, CUR-D39). A draft is a proposal for a
  reviewer: it has no approval, no pre-approval and no published version, and publishing needs the owner's named reviewers (`003` T101, T118).

Rehearse without a store (nothing is persisted):

```bash
.venv/bin/python -m socratic_ai_tutor.curriculum.adapters.cli kb-list
.venv/bin/python -m socratic_ai_tutor.curriculum.adapters.cli import content/inquiries/drafts --packet
```

The repository is private. No learner data and no real person's data belongs here (`AGENTS.md`).
