# Contract: the knowledge-base importer (an anti-corruption layer)

**Owner**: `003-curriculum` · **Consumers**: none outside this context (`009-platform` supplies the model route) · **Last amended**: 2026-12-05 (status: built) and 2026-12-03 (CUR-2026-12-03 b: new file)

**Status**: built 2026-12-05 (T111 to T113, T115; the drafting step T112: record and replay only, no live call before CUR-Q15). The earlier importers read the content files of sources that the owner removed on 2026-12-03; they are
withdrawn (spec.md, History) and the YAML reader is kept for the authoring files of [curriculum-api.md](./curriculum-api.md).

## Why an anti-corruption layer

The owner's knowledge base is a Google Drive tree read through the read-only `onto-kb` connector. At its top are the owner's examined essays and a README that
maps the subfolders; the subfolders hold source archives: chat archives, Stack Exchange exports and pre-examined folders. The owner's decision is "your essays
only" (`docs/socratic-pivot-2026-12-03.md`, decision 7), and the content is proprietary and stays in the private repository. Nothing of that tree's structure, its ids
or its archives may cross into the domain: the domain sees an **admitted essay** with a **provenance record**, and a draft that a person has not yet reviewed.

```text
 owner's knowledge base ──(export, outside this repository: CUR-Q13)──▶ content/kb/*.md
        content/kb ──▶ KnowledgeBase port ──▶ admission policy ──▶ drafting step ──▶ draft file ──(a person edits)──▶ import ──▶ Draft inquiry
                       (read-only)            (essays only)        (model, replayed    content/inquiries/drafts/        (CUR-D4)      (review workflow:
                                                                    in tests)                                                           approve, publish)
```

## 1. The port (`curriculum.application.ports`)

```python
@dataclass(frozen=True)
class KbDocument:
    document_id: str            # the knowledge base's file id: opaque and stable
    name: str                   # the file name
    modified_at: datetime       # UTC: the file's modified time
    folder: tuple[str, ...]     # the folders above the file inside the export; empty for a top-level file

@dataclass(frozen=True)
class KbText:
    document: KbDocument
    body: str                   # the markdown body: front matter removed, LF newlines, NFC
    content_hash: str           # "sha256:" and the SHA-256 of the body's UTF-8 bytes

class KnowledgeBase(Protocol):                                   # read-only: no write, delete or share
    def documents(self) -> Sequence[KbDocument]: ...             # metadata only, every file the export holds; one bad file never raises
    def read(self, document_id: str) -> KbText | KbFailure: ...  # KbFailure.reason: not_found, unreadable, no_provenance, too_large
```

`documents()` lists everything the export holds, subfolders included, so that the admission policy can exclude it and the exclusion is recorded; it is the policy and
not the port that keeps the archives out (§3). The port has no method that writes. A failure's reason is a fixed code and never quotes the file.

## 2. The directory adapter over `content/kb/`

The owner (or a script the owner runs: CUR-Q13) exports the knowledge base's files into `content/kb/` as markdown; each file begins with a front-matter block that the
export writes:

```text
---
kb_file_id: "<the knowledge-base file id>"
kb_name: "validity-and-truth.md"
kb_modified_time: "2026-11-02T18:04:00Z"
---
<the essay's markdown body>
```

`document_id` is `kb_file_id`, `name` is `kb_name`, `modified_at` is `kb_modified_time`, and `folder` is the path of the file below `content/kb/`. A file without a
well-formed block is listed with an id derived from its path and `read` gives `KbFailure("no_provenance")`. The **content hash** is the SHA-256 of the body after
newlines are made LF and the text NFC, with nothing else changed, so that it is the same on every platform and unchanged by the front matter. A symbolic link, a file
outside the root, an unreadable file and a file larger than the configured limit (`too_large`) are failures, never reads. The adapter is the only code that touches the
directory: the application and the domain see it only through the port. A second adapter over the connector itself would implement the same port;
none is planned.

## 3. The admission policy: "your essays only"

`admit(document: KbDocument, text: KbText | KbFailure) -> Admitted | Excluded(reason)` is a pure function in the application layer. The first rule that applies decides:

| Order | Reason | Excluded when |
|---|---|---|
| 1 | `not_markdown` | the name does not end in `.md` |
| 2 | `not_top_level` | `folder` is not empty: the file sits in a subfolder (the source archives: chat archives, Stack Exchange exports, pre-examined folders) |
| 3 | `readme` | the name is `README.md` in any letter case (it maps the archives; it is not an essay) |
| 4 | `no_provenance` | the front matter lacks `kb_file_id`, `kb_name` or `kb_modified_time`, or one is malformed |
| 5 | `unreadable` | the read failed (`not_found`, `unreadable`, `too_large`) |
| 6 | `empty` | the body is empty after trimming |

Everything else is `Admitted`. The rule is an **allowlist on structure** (a top-level markdown file that is not the README), not a list of folder names, so that an
archive folder that did not exist when this was written is excluded too. It does not judge content: a top-level file that is not an essay passes it, and the reviewer, who sees the
document's name and provenance in the packet (FR-CUR-17), is the check on that. Every decision is an import record (data-model §10) with its reason; the record holds no
content, and a count of exclusions by reason is reported.

## 4. Provenance

Every draft and every version of an inquiry carries `Provenance {system: "onto-kb", document_id, name, modified_at, content_hash}` (data-model §1, WF9): the file id,
the name, the modified time and the hash of the body *as read at import*. The inquiry's `source` is `{provider: in-house, licence: in-house, origin: Provenance}`; the
licence model has no other value (CUR-D12). The drift check (FR-CUR-19) compares it with the export later.

## 5. The drafting step

```python
class InquiryDrafter(Protocol):                                  # curriculum.application.ports
    def draft(self, essay: KbText) -> InquiryDraft | DraftingFailure: ...
```

`InquiryDraft` is an inquiry content (data-model §2) whose every text unit has `authorship = ai-drafted` and a `DraftRef`, with the provenance set by the importer from the
essay and never by the model, and the inquiry id derived from the file name (a collision takes the first eight hex digits of the document id's hash as a suffix).
`DraftingFailure.reason` is one of `no_recording`, `model_failure`, `refused`, `malformed` and `too_long`; a failure produces no file and publishes nothing.

A draft file may also be written outside this port, in an AI assistant's session (CUR-2026-12-03 c, CUR-D39): it is `authorship: ai-drafted` with `draft_ref` `{route: assistant-session,
config_hash: none, request_hash: none}`, which names no recorded call and is accepted for that route only; its `source.origin.content_hash` may be left for the importer to complete from the
export (`stamp`, `import`). The importer treats it as any other proposal: a draft, never an approval.

The adapter `curriculum/adapters/drafter.py` is built over `platform.contracts.model.SyncModelPort`: it makes a `ModelRequest` on the route `curriculum.draft` (a system
prompt from a versioned template in the adapters' `prompts/` folder, the essay body in the user turn, and the JSON schema of the draft as `schema`), reads the reply with a
**total decoder** into an inquiry content (a field the model does not give is simply missing: the draft is incomplete, and the packet and `Complete` say what), and keeps nothing
else. The reply's text is untrusted input (constitution IV): it is parsed and checked, never executed, and it cannot name a reviewer, an approval or a status. The route is
the platform's configuration (`009-platform`): it carries no learner data, so it needs no `permit`, and it is configured with the fake model only until CUR-Q15 (whether essay
text may go to the provider) is answered. What the drafting step proposes: the title, concepts with ids and labels, claims with the concepts they bear on, rubric elements (with their
`accepts` term specs) and proposed concealed terms, misconceptions with a trigger, a probe and a challenge, teaching questions with a ladder, an explanation, an acknowledgement and a redirect,
assessment questions (explain and choice, with options), scaffold and explanation materials (excerpts with their locator), prerequisites as ids, the five inquiry-level texts, and `for_minors` as `false`. What it never does:
approve, submit, publish, name a reviewer, write the store or read a learner's data.

**Record and replay.** `RecordingModelPort` wraps a `SyncModelPort` and writes each reply as a file keyed by `request_hash(request)` under
`tests/fixtures/curriculum/drafts/`, and only when recording is switched on explicitly (`SOCRATIC_AI_TUTOR_RECORD_DRAFTS=1`, which runs only on the owner's word when the wrapped port is
live). `ReplayModelPort` returns the recorded reply for a request hash and a `ModelFailure` for one that was not recorded, which the drafter reports as `no_recording`. Tests and the
CI gate use replay only: a live model call never happens in CI. The fixtures are made from **synthetic essays**, invented for the tests, and never from the owner's essays.

## 6. The import and its idempotence

- **`draft`** (the drafting command): lists the documents, admits, reads, and for an admitted essay with no unchanged import record runs the drafter and writes the draft file
  `content/inquiries/drafts/<inquiry_id>.yaml` for a reviewer to edit in a pull request. An import record `(document_id, content_hash, prompt version)` makes the same essay
  with the same prompt produce no new file. A changed essay writes a proposal next to an existing draft file (`<inquiry_id>.proposal-<first 8 hex of the new hash>.yaml`) and never over it.
- **`import <dir>`** (the import command): reads inquiry and course files, builds a content for each, and calls the workflow's `CreateDraft` or `Edit` (data-model §7). The units of a file that are
  all `ai-drafted` form an **untouched proposal**: it never replaces a stored draft that holds an approval or a unit with `authorship = person`; the importer reports
  `draft_in_progress` and leaves it. A file with units marked `person` is a person's edit and replaces the draft's content as `Edit` does (approvals stay bound to hashes). An
  inquiry whose latest version is published gets a new draft version; one in review is reported and left alone.
- Neither command publishes, approves, submits or pre-approves anything (CUR-D4, CUR-D31).

## 7. Proprietary content and privacy

- `content/kb/` and `content/inquiries/` hold the owner's proprietary essays and texts derived from them. The repository must be private for as long as they do (CUR-Q13), and
  nothing in them is committed without the owner's word (`AGENTS.md`).
- No essay text and no unit text appears in a log line, an exception message, a `repr`, a metric or telemetry: failures name ids, codes and counts (`docs/implementing-a-context.md`).
- The drafter sends essay text only to the `curriculum.draft` route and only after CUR-Q15 is answered; no learner data enters this context at all.
- The imported essay is the owner's own content: the source and licence are `in-house` (CUR-D12); no third-party text is admitted, and a file that is not the owner's is the owner's to keep out of the export (§3).

## 8. Contract tests

- **The adapter** against a fixture export of synthetic essays that holds one file of each excluded kind (a subfolder file standing for each archive kind, a `README.md`, a `.txt` file, a file
  without front matter, an empty file, a symbolic link) and two essays: `documents()` lists all of them, the policy admits exactly the two essays, the reads give the same hash with CRLF
  newlines, and a malformed block is `no_provenance`; `SC-CUR-5`.
- **The drafter** against recorded replies (a valid one, a malformed one, a refusal, a timeout, a missing recording): each gives a draft or the typed failure, no unit lacks `ai-drafted`,
  the provenance is the importer's, the decoder is total.
- **The import** is idempotent, writes a proposal beside a changed draft, and reports `draft_in_progress`.
- **Architecture**: `curriculum.adapters.drafter` may not import `curriculum.application.workflow` or the approval commands (an import-linter contract: the drafting step has no path to approval), and
  `socratic_ai_tutor.curriculum.domain` imports no model port.
