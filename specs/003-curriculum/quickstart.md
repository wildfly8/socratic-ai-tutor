# Quickstart: Curriculum (validation walk-through)

**Spec**: [spec.md](./spec.md) · **Last amended**: 2026-12-03 (CUR-2026-12-03 b: new file for the inquiry model; nothing below is built yet)

How to check this context once the redefinition is built. Each step names the task of phase 8 (tasks.md) that creates the tooling it uses; until that task is done the step is a plan, not a command that runs. No step uses a real essay,
a real reviewer or a real learner: the fixtures are synthetic essays invented for the tests, and the owner's essays enter only through `content/kb/` on the owner's word (CUR-Q13).

1. **The domain and the four invariants (no network, no Docker; T102 to T109).**
   `uv run pytest tests/unit/curriculum tests/property/curriculum` — every `CUR-I1` to `CUR-I3` and `CUR-P1` `pt-init`, `pt-step` and `pt-trace` passes (CI profile) with the unit tests. One invariant:
   `uv run pytest --invariant CUR-I2`. The deep profile: `HYPOTHESIS_PROFILE=deep uv run pytest tests/property/curriculum`.
2. **The matcher (T103).** `uv run pytest tests/unit/shared/test_lexicon_terms.py tests/property/curriculum/test_lexicon.py` — a form, an alias and the principal form spelled out are stated; case, punctuation and
   compatibility forms do not hide a term; an allow-pattern context does not count; `TermSpec` refuses an empty list of forms.
3. **A synthetic essay to a published inquiry, in memory (T110, T111, T113, T115).**
   `uv run pytest tests/integration/curriculum -k synthetic_course`: `kb-list` shows two essays admitted and the excluded files with their reasons; `draft` replays a recorded drafting reply and writes a draft file in which every text unit
   is `ai-drafted`; `import` makes the draft; `packet` lists every unit with its hash, authorship and approval and the problems that would block publication; the test's reviewer (a stand-in in the directory) approves each unit by hash;
   `005`'s stub pre-approves the spoken texts; `submit` and `publish` succeed; retrieval gives `scaffold` material before the explanation and `explanation` material from it on, and never the assessment question; the course orders two
   inquiries and refuses a cycle.
4. **What must be refused (T107, T109).** In the same test module: publishing with a text edited after its approval (`unapproved`); a level 2 scaffold, a level 4 partial explanation and a title that say a concealed term (`leak`) while the
   explanation of the same question says it without complaint; an explanation that says a term of a later question (`leak`); a rubric form that no concealed term covers (`rubric_term_not_concealed`); a form shared by two claims
   (`shared_term`: the concealed forms of an inquiry's claims must be disjoint; a form shared with a claim of another published inquiry is only a warning in the packet); an approval by an id outside the directory and by the drafter's own id; a source under a licence the table lacks (`unlicensed`).
5. **The importer's exclusions (T111).** `uv run pytest tests/contract/curriculum -k kb_directory`: a fixture export with one file of each excluded kind (a subfolder file, a `README.md`, a non-markdown file, a file without front matter, an empty
   file, a symbolic link) and two essays; the policy admits exactly the two essays and records the others with their reasons; the content hash is the same with CRLF newlines (SC-CUR-5).
6. **The drafting step against recordings (T112).** `uv run pytest tests/contract/curriculum -k drafter`: a valid reply, a malformed one, a refusal, a timeout and a missing recording each give a draft or a typed failure; no unit lacks its
   `ai-drafted` mark; the provenance is the importer's. Replay only: re-recording runs with `SOCRATIC_AI_TUTOR_RECORD_DRAFTS=1` against a live model, only on the owner's word (CUR-Q15), and never in CI.
7. **Drift (T113).** The same module: an essay edited after publication is reported as changed, a renamed one as renamed, a missing one as missing, and the published version is byte for byte what it was (CUR-I3, CUR-D38).
8. **Mutation (T117, T092).** `python3 tools/run_mutants.py --python .venv/bin/python --only CUR-I1 --only CUR-I2 --only CUR-I3 --only CUR-P1` (every `CUR-*/mu-n` is killed; the 14 patches are rewritten with the code) and
   `python3 tools/run_mutmut.py curriculum` (the kill score of `curriculum/domain` is at least 90 %, of `curriculum/application` at least 80 %); the lexicon: `python3 tools/run_mutmut.py shared`.
9. **Architecture (T112).** `.venv/bin/lint-imports`: the drafting adapter has no import path to the workflow or to approval, the domain imports no model port, and the contexts reach each other only through `contracts`.
10. **PostgreSQL (T038, with T002).** `uv run pytest tests/integration/curriculum -k postgres` on the throwaway server of `tests/pg.py`: the trigger refuses a content update of a published version, the approvals are append-only, a
    publication killed mid-transaction leaves neither the status nor the index rows, retrieval after a fork returns the pinned version's material.
11. **Traceability.** `python3 tools/check_invariants.py` passes; with the code built, `python3 tools/check_invariants.py --code --only CUR` also passes.
12. **Manual walk-through (a reviewer, synthetic essay, in-memory services).** `socratic_ai_tutor curriculum kb-list`, `draft --document <id>`, edit the draft file, `import <dir>`, `packet --inquiry I --version 1`, mark the units in
    the packet, `approve --inquiry I --version 1 --from-file marked.txt --reviewer <id>`, `preapprove`, `submit`, `publish`; then edit one text and try to publish again: it is refused with `unapproved`, and publishes after the new hash is
    approved. An agent never runs `approve` or `publish` on real content (`AGENTS.md`: approving any text is the owner's).
