# Contract: curriculum published language and retrieval

**Owner**: `003-curriculum` · **Consumers**: `001-tutoring`, `002-learner-progress`, `007-evaluation`, `008-outcomes` · **Last amended**: 2026-12-05 (status: built) and 2026-12-03 (CUR-2026-12-03 b: the inquiry language replaces the word and lesson-plan language, the importer's contract has its own file; before it CUR-2026-12-03: the removals of the owner's scope change; CUR-2026-11-29: how `002` builds `ProgressView`; CUR-2026-11-28: the contract as built)

**Status**: built 2026-12-05 (phase 8, T114): `curriculum.contracts` holds the types and ports below and replaced the earlier language (`ItemRef`, `PlanRef`, `PublishedPlan`, `PublishedItem`, `WordLabels`, `AssessmentAssets`, `NoPlan`, `L1Lines`, `PlanParams`). The shape follows what `001`'s data model (§1, §2) reads of a published inquiry and what `002` needs to keep progress per concept; `001`, `002` and `008` adopt the names in their own amendments, and their code that still imports the earlier names is theirs to migrate. `Ladder.at` refuses a level that is not an int from 1 to 4 with `ValueError`.

## Published language (`curriculum.contracts`)

Plain immutable data; the module imports the standard library and `socratic_ai_tutor.shared.lexicon` only. A session pins an `InquiryRef` and never sees another version of that inquiry (CUR-I3). The
published form holds the **teaching** questions only: assessment questions never reach `001` (CUR-D6), and materials are not part of the frozen inquiry, they are retrieved (CUR-P1).

| Type | Fields |
|---|---|
| `ConceptRef` | `concept_id` |
| `InquiryRef` | `inquiry_id`, `version`, `content_hash` |
| `ClaimRef` | `inquiry: InquiryRef`, `claim_id` |
| `TermSpec` | `forms[]` (the principal term first, then its inflections and aliases; a word or a phrase), `allow_patterns[]`, `spelled` (derived from the principal form); the shared kernel's type, re-exported |
| `Fallback` | `text`, `text_hash` (SHA-256 of the text: the verdict's hash), `verdict_ref` (`005`'s `Preapproved` verdict) |
| `RubricElement` | `element_id`, `description`, `accepts[]` (`TermSpec`): covered when the learner's words state one of them |
| `PublishedMisconception` | `misconception_id`, `description`, `trigger: TermSpec`, `probe: Fallback`, `challenge: Fallback` |
| `PublishedClaim` | `claim_id`, `concepts[]` (concept ids, the principal first), `statement`, `rubric[]` (`RubricElement`), `concealed[]` (`TermSpec`), `misconceptions[]` (in the order of the authors) |
| `PublishedQuestion` | `question_id`, `claim_id`, `position` (1-based among the teaching questions, in order), `text: Fallback`, `ladder {l1, l2, l3, l4: Fallback}`, `explanation: Fallback`, `acknowledge: Fallback`, `redirect: Fallback` |
| `PublishedInquiry` | `ref`, `title: Fallback`, `for_minors`, `source {provider, licence, origin {document_id, name, modified_at, content_hash}}`, `concepts[] {concept_id, label}`, `claims[]`, `questions[]` (teaching, in order), `fallbacks {frame, probe, summarise, wrap_up, re_engage → Fallback}`, `prerequisites[]` (inquiry ids) |
| `Material` | `material_id`, `question_id`, `usage` (`scaffold` or `explanation`), `kind` (`excerpt`, `example`, `analogy`, `counter_example`), `text`, `text_hash`, `locator?`: an approved retrievable asset of a pinned version |
| `AssessmentOption` | `option_id`, `text: Fallback`, `correct` |
| `AssessmentQuestion` | `inquiry: InquiryRef`, `question_id`, `claim_id`, `concepts[]`, `format` (`explain` or `choice`), `text: Fallback`, `options[]` (`AssessmentOption`, for `choice`), `rubric[]`, `concealed[]` (the claim's, for the leak check of `008`): never part of a `PublishedInquiry` |
| `ProgressView` | `resolved_claims` (inquiry id → the ids of the claims the learner has evidence for, whatever the outcome), `met_concepts` (concept ids): what `next_inquiry` reads of `002`; ids only, no learner data. `002` builds it with `progress.contracts.ProgressView.for_curriculum()` from the evidence it keeps (CUR-Q7, LRN-D12): an inquiry is complete when every claim of its teaching questions is resolved, and this context, which knows the claims, decides it |
| `NoInquiry` | `reason`: `unknown_course`, `course_complete`, `unpublished` or `blocked` |

The concealed `TermSpec`s of the claims of one `PublishedInquiry` are pairwise disjoint (no form of one is stated by a spec of another): `001`'s WF3 relies on it, and checks disjointness across the inquiries of a plan and against held-out claims at assembly (a review that would collide is left out of the plan).
`PublishedQuestion.position` is the number the concealment computation uses (data-model §5): the claim of the question at position `k` is concealed until that question is resolved, and the claims of later
positions throughout. `001` freezes the whole `PublishedInquiry` into the session (TUT-I8's recovery items read it) and never re-reads a changed version (CUR-I3). The moves of `001`'s envelope map to the texts:
`Frame` to `fallbacks.frame`; `Ask` to `text`; `Scaffold` at level 1 to 4 to `ladder.l1` to `l4`; `Explain` to `explanation`; `Acknowledge` to `acknowledge`; `Redirect` to `redirect`; `Probe` and `Challenge` to the
`probe` and `challenge` of the misconception recognised (a `Probe` that answers no misconception to `fallbacks.probe`); `Summarise` to `fallbacks.summarise`; `WrapUp` and `ReEngage` to `fallbacks.wrap_up` and `fallbacks.re_engage`.

`socratic_ai_tutor.shared.lexicon.states(text: str, spec: TermSpec) -> bool` is pure; it is the one matcher for the tutor's words (a claim's concealed terms) and the learner's (a rubric's `accepts`, a misconception's
`trigger`). A text is read as words: Unicode compatibility forms become plain letters, case is folded, combining marks and invisible format characters are dropped, and a word is a run of letters or of digits
(CUR-D16). It states a term when it holds a form as whole words (a phrase as consecutive words), or the principal form spelled out, its letters as words of their own whatever separates them ("m-o-d-u-s",
"m o d u s"). A match wholly inside an allow-pattern does not count: for the term "valid", the allow-pattern "valid point" lets "that is a valid point" through. `normalize(text)` is the words, lower case, one
space apart. `covers(text, accepts)` is true when `states(text, spec)` holds for some spec of a rubric element's `accepts` (an element is covered by the learner's words; the shared kernel takes the `accepts`, and `001`'s `TermMatcher.covers(text, element)` passes `element.accepts`). A `TermSpec` refuses a form that is not text with at least one letter and an empty `forms`; the Hangul transliterations and `has_hangul` of the earlier module are gone (English only), and the earlier
names `LeakSpec` (with `lexeme` and `variants`) and `leaks` become `TermSpec` and `states` in the code wave: the matcher now reads the learner's words as well, so "leak" no longer names it. Concealment is lexical: a
paraphrase of a claim that uses none of its terms is not seen by `states`, which is why the terms of a claim are chosen to include the phrases that state it and approved by a reviewer, why the packet shows each
pre-explanation text beside the claim's statement for the reviewer's judgment, and why the claim guard at run time (`001`, `005`) and the evaluation rubric of `007` ("no premature answer") cover what the matcher cannot.

## Ports

```python
Phase = Literal["pre", "explain"]

class Retrieval(Protocol):
    def retrieve(self, ref: InquiryRef, question_id: str, k: int, *, phase: Phase = "pre") -> list[Material]: ...

class CurriculumPort(Protocol):                       # 001's ports.md, with the inquiry language
    def next_inquiry(self, course_id: str, progress: ProgressView) -> PublishedInquiry | NoInquiry: ...
    def inquiries_for(self, concepts: Sequence[ConceptRef]) -> list[PublishedInquiry]: ...   # the newest published inquiry that teaches each concept: the review questions of due concepts
    def inquiries(self, refs: Sequence[InquiryRef]) -> list[PublishedInquiry]: ...            # the sources of a stored plan at their pinned versions; raises UnknownInquiry(ref) for a reference no published version holds
    def claim_terms(self, claims: Sequence[ClaimRef]) -> list[TermSpec]: ...                   # held-out confinement: the concealed terms of the held-out claims (001's heldOut, 008's HeldOutPort)
    def concealed_terms(self, concepts: Sequence[ConceptRef]) -> list[TermSpec]: ...           # the terms of every claim about the concepts: 008's check of overlaps between its sets
    def retrieve(self, ref: InquiryRef, question_id: str, k: int, *, phase: Phase = "pre") -> list[Material]: ...

class AssessmentPort(Protocol):                       # 008-outcomes
    def assessment_questions(self, refs: Sequence[InquiryRef]) -> list[AssessmentQuestion]: ...

class ConceptLabels(Protocol):                        # 002-learner-progress: `ReportService` takes this port
    async def labels(self, concept_ids: Sequence[str]) -> Mapping[str, str]: ...
```

`retrieve` returns approved teaching material of the pinned version only (CUR-P1): the materials attached to the question, in the inquiry's order; for the phase `pre` (the default, so that a caller that names no phase
cannot be handed the explanation) the `scaffold` materials, for `explain` the `scaffold` and then the `explanation` materials; never a draft and never an assessment question; at most `k`; an empty list for a reference that
names no published version. `001` asks for the phase `explain` only after the question is resolved (TUT-I6); asking early is `001`'s defect, and what retrieval returns for `pre` cannot state a term that is still concealed.

`next_inquiry` returns the latest published version of the first inquiry of the course that is not complete, when every prerequisite of it that is in the course is complete (`blocked` otherwise; `unpublished`
when it has no published version; `course_complete` when none is left; `unknown_course`). An inquiry is complete when every claim of its teaching questions is in `resolved_claims[inquiry_id]`; an unfinished inquiry is
therefore returned again, and `001` continues at its first unresolved question (`001` TUT-Q17). `next_inquiry` never skips an inquiry to find a suitable one: the course is ordered, `PublishedInquiry.for_minors` says whether
a minor may be given it, `001` refuses to assemble one that is not `for_minors` for a minor (CUR-D34), and the owner decides whether a course suits minors (CUR-Q12). `inquiries` resolves exact references, published or
retired, for a session that resumes. `inquiries_for` returns, for each concept given, the newest published inquiry that has a teaching question whose claim bears on the concept, without repeats; `001` asks the question
itself, from the claims it reads. `claim_terms` returns the concealed `TermSpec`s of the named claims, without repeats: held-out confinement confines claims (`001`'s `held_out_refs`, `008`'s `HeldOutPort`, which returns claim references);
`concealed_terms` returns those of every claim that bears on each concept, in the newest published or retired version of every inquiry that teaches it, for `008`'s check of overlaps between its sets. `assessment_questions` returns the assessment questions of every claim of the pinned published versions, in the inquiries' and the questions' order (an `explain` question with the claim's rubric, a `choice` question with its options), and nothing for a reference that names no published version; `008` picks the claims it assesses. `labels` gives the label of each
concept, from the newest published or retired version that teaches it, by concept id, for the learner's report (`002`); an id that no published version holds is left out of the answer (CUR-D37).

## Authoring format (`content/inquiries/*.yaml`)

One file per inquiry and per course (told apart by their first key `inquiry` and `course`), reviewed in pull requests; a small YAML subset read without a dependency (CUR-D17: block mappings and lists, quoted
strings, `|` and `>` blocks, flow lists, comments; no anchors, tags or flow mappings). A file holds no learner data, and an essay's own text appears only as the reviewer sees it in a draft (the repository is
private, CUR-Q13).

```yaml
inquiry: validity-and-truth          # an inquiry file; the id is the slug; the version is assigned by the aggregate, never by the file
title: "When does a conclusion have to follow?"
for_minors: false                    # the default; adults only (CUR-D34)
source:
  provider: in-house
  licence: in-house
  origin:
    system: onto-kb
    document_id: "<the knowledge-base file id>"
    name: "validity-and-truth.md"
    modified_at: "2026-11-02T18:04:00Z"
    content_hash: "sha256:<64 hex digits>"      # of the essay's body (contracts/knowledge-base-importer.md)
authorship: ai-drafted               # of the whole file as imported; a unit may say `person`
draft_ref:                           # of the model call, when ai-drafted
  route: curriculum.draft            # a draft written in an assistant's session: route assistant-session and both hashes `none` (CUR-D39)
  config_hash: "<the reply's configuration hash>"
  request_hash: "<platform.contracts.model.request_hash of the request>"
concepts:
  - id: validity
    label: "validity"
claims:
  - id: c1
    concepts: [validity]             # the principal concept first
    statement: "An argument is valid when it is impossible for its premises to be true and its conclusion false."
    rubric:
      - id: e1
        description: "the truth of the premises rules out a false conclusion"
        accepts:                     # TermSpecs: forms and allow_patterns
          - forms: ["impossible", "impossibility", "cannot be false"]
    concealed:                       # every form of every `accepts` spec is concealed here (CUR-D29)
      - forms: ["valid", "validity", "validly"]
        allow_patterns: ["valid point"]
      - forms: ["impossible", "impossibility", "cannot be false"]
    misconceptions:
      - id: m1
        description: "Taking a valid argument to be one with true premises or a true conclusion."
        trigger:
          forms: ["true conclusion", "true premises are enough"]
        probe: "If an argument had a true conclusion by luck, would that make it a good argument?"
        challenge: "The grass is green and the sky is blue, so two plus two is four. The conclusion is true. Does the argument convince you?"
questions:
  - id: q1
    claim: c1
    usage: teaching
    text: "Suppose the premises of an argument are true. What can you say about its conclusion?"
    ladder:
      l1: "Let me put it another way: if all the premises hold, must the conclusion hold too?"
      l2: "Can you picture an argument with true premises and a false conclusion?"
      l3: "Think of 'All birds fly; a penguin is a bird; so a penguin flies'. What went wrong, and what does that show?"
      l4: "Part of the idea is that the link between premises and conclusion can be so tight that the conclusion cannot fail."
    explanation: "An argument is valid when it is impossible for the premises to be true and the conclusion false."
    acknowledge: "Yes, that is the idea: when the premises are true, the conclusion cannot be false."
    redirect: "Let us come back to the question: what follows if the premises are true?"
  - id: q2
    claim: c1
    usage: assessment
    format: explain
    text: "In your own words, what makes an argument good at passing truth from its premises to its conclusion?"
  - id: q3
    claim: c1
    usage: assessment
    format: choice
    text: "Which of these statements about arguments holds?"
    options:                         # exactly one holds; the options may state the claim (CUR-D6)
      - id: o1
        text: "An argument is valid when its conclusion is true."
        correct: false
      - id: o2
        text: "An argument is valid when it is impossible for its premises to be true and its conclusion false."
        correct: true
      - id: o3
        text: "An argument is valid when its premises are true."
        correct: false
      - id: o4
        text: "An argument is valid when people agree with its conclusion."
        correct: false
materials:
  - id: x1
    question: q1
    usage: scaffold
    kind: example
    text: "A weather forecaster says: if it rains, the match is cancelled; it is raining; so the match is cancelled."
  - id: x2
    question: q1
    usage: explanation
    kind: excerpt
    locator: "paragraph 3"
    text: "<an excerpt of the essay, as the reviewer approves it>"
prerequisites: []
fallbacks:
  frame: "Today we will think about when a conclusion has to follow from what we are given."
  probe: "Can you say a little more about why you think so?"
  summarise: "We saw that an argument can be built so that its conclusion cannot fail if its premises hold."
  wrap_up: "Thank you for thinking this through with me. We can stop here."
  re_engage: "Take your time. Shall we pick up where we were?"
```

```yaml
course: logic-first-steps            # a course file: the inquiries in order and extra prerequisites as [first, then]
inquiries: [validity-and-truth, soundness]
prerequisites:
  - [validity-and-truth, soundness]
```

The importer turns each prerequisite an inquiry declares, and each pair in a course file, into `AddPrerequisite` commands of the course; the aggregate refuses a cycle or an order that breaks one (CUR-I1), and the file is
refused with the reason. A **draft file** written by the drafting step (`content/inquiries/drafts/<id>.yaml`) has the same form with every text unit `authorship: ai-drafted`; a reviewer edits it in place, and importing it
creates or updates the draft version.

`socratic_ai_tutor curriculum …` (the commands run against the services given to `cli.main`; the PostgreSQL store is task T038):

| Command | What it does |
|---|---|
| `kb-list` | lists the documents of the export with their admission (`admitted`, or `excluded` and the reason): no content is printed |
| `draft --document <id> [--live]` | runs the drafting step on one admitted essay and writes the draft file; by default it replays the recording and fails with `no_recording` when there is none; `--live` makes a model call and runs only on the owner's word (CUR-Q15) |
| `import <dir>` | imports the inquiry and course files as drafts (CUR-D4: nothing is published; a draft with an approval or a person's edit is reported and left alone when the file is an untouched proposal; an inquiry whose latest version is published gets a new draft version) |
| `packet --inquiry I --version N` | prints the review packet: every unit with its content hash, authorship and approval, each pre-explanation text beside the statement of the claim it must not give away, the provenance, and the problems that would block publication |
| `approve --inquiry I --version N (--unit U --hash <sha256> \| --from-file F) --reviewer R` | records a reviewer's approval of that hash, or of each `unit hash` line of a file the reviewer marked from the packet (the reviewer must be in the directory; an agent never runs it, `AGENTS.md`) |
| `preapprove --inquiry I --version N` | asks `005` for a verdict on every approved spoken text without one |
| `submit`, `publish`, `retire`, `fork` (each with `--inquiry I --version N`) | run the lifecycle; `publish` runs the checks of CUR-I2 |
| `drift` | reports published inquiries whose essay changed, was renamed or went missing in the export (FR-CUR-19); changes nothing |

## Content sources

The owner's essays, read through the importer behind an anti-corruption layer, are the only source ([knowledge-base-importer.md](./knowledge-base-importer.md)); the product's own licence `in-house` is the only licence.
Nothing in the knowledge base's model crosses into the published language and nothing is published without the review of CUR-I2.
