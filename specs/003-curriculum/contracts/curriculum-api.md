# Contract: curriculum published language, retrieval and content-source anti-corruption layers

**Owner**: `003-curriculum` · **Consumers**: `001-tutoring`, `002-learner-progress`, `007-evaluation`, `008-outcomes` · **Last amended**: 2026-12-02 (CUR-2026-12-02: the group plan's published language, proposed, not built, [facilitation-moves.md](./facilitation-moves.md); before: CUR-2026-11-29: how `002` builds `ProgressView`; before it CUR-2026-11-28: the contract as built)

## Published language (`curriculum.contracts`)

Plain immutable data; the module imports the standard library and `arkacademy.shared.lexicon` only. A session pins a
`PlanRef` and never sees another version of that plan (CUR-I3).

| Type | Fields |
|---|---|
| `ItemRef` | `item_id`, `version` |
| `PlanRef` | `plan_id`, `version`, `content_hash` |
| `LeakSpec` | `lexeme`, `variants[]`, `spelled` (derived), `allow_patterns[]`, `transliterations[]` (Hangul transliterations and loanword forms, CUR-D11); the shared kernel's type, re-exported |
| `PublishedItem` | `ref`, `leak_spec`, `explanation`, `examples[]`, `story_seeds[]`, `hint_seeds[3]`, `pronunciation {accepted[], korean_transfer[], tolerance, wide_tolerance}`, `picture?` (an `Asset`), `fallbacks {move → Fallback}` (a check of the word on its own, for a review word), `age_band`, `level`, `word_set?` |
| `PublishedPlan` | `ref`, `steps[] {kind, item_ref?, conceals[], assets[], l1_lines? {instruction, meaning_cue, reexplain}}`, `fallbacks {step → move → Fallback}`, `session_fallbacks {wrap_up, re_engage → Fallback}`, `params` (`001` TUT-D6 defaults and `l1_support`), `level`, `age_band` |
| `Fallback` | `text`, `text_hash` (SHA-256 of the text: the verdict's hash), `verdict_ref` (`005`'s `Preapproved` verdict) |
| `Asset` | `asset_id`, `kind` (text, picture), `usage` (teaching, assessment), `language` (`en`, `ko`), `source {provider: ark, mit-day-of-ai or in-house; licence; agreement_ref?; external_id?}`, `content` (the text, or a picture's locator), `content_hash` (over content, source, kind, usage and language), `tags` (interests) |
| `AssessmentAssets` | per assessed word: `item_ref`, `word_set` (A or B), the four-picture choice set (`usage = assessment`) with `target_id`, the expressive `prompt` |
| `ProgressView` | `completed_plans` (plan ids), `introduced_items` (item ids): what `next_plan` reads of `002`; ids only, no child data. `002` builds it with `progress.contracts.ProgressView.for_curriculum(completed_plans)`: the introduced items are the words it has evidence for, and the caller (`001`) names the completed plans, which progress cannot know (CUR-Q7, answered 2026-11-29) |
| `NoPlan` | `reason`: `unknown_course`, `course_complete`, `unpublished` or `blocked` |

`step.conceals` is the words not to say at the step, computed along the plan (`001` data-model §6, WF5): the items whose
`Elicit` has not come yet, and a graded step's own word until its question is resolved. The moves with a fallback are, per
step kind: `narrate`; `ask_open` and `acknowledge`; `ask`, `hint1`…`hintH`, `redirect` (when `R > 0`), `reveal`, `confirm`
and `acknowledge` for `elicit` and `check`; `recap`. `wrap_up` and `re_engage` are plan-level (CUR-D13).

`arkacademy.shared.lexicon.leaks(text: str, spec: LeakSpec) -> bool` is pure. A text is read as words: Unicode compatibility
forms become plain letters, case is folded, combining marks and invisible format characters are dropped, and a word is a run
of Hangul, of other letters or of digits, so a change of script ends a word (CUR-D16). It leaks when it holds a form of the
word (the lexeme or a variant) as whole words; the word spelled out, its lexeme's letters as words of their own whatever
separates them ("b-r-a-v-e", "b r a v e"); or a transliteration at the start of a Korean word (eojeol) whatever follows
("바나나를"). A match wholly inside an allow-pattern does not count ("kind of"). `normalize(text)` is the words, lower case,
one space apart; `has_hangul(text)` says whether a text holds Korean. A `LeakSpec` refuses a Hangul variant, a transliteration
that is not one Korean word, and a lexeme without a letter.

## Group plans (CUR-2026-12-02, proposed, not built; for `011-facilitation`, `007-evaluation`, `008-outcomes`)

`curriculum.contracts` also publishes `PublishedGroupPlan`, `Phase`, `FacilitationMove`, `PersonaLines`, `TeacherGuideRef`, `ActivityKind` and the pure function `well_formed(plan)`; the port `GroupPlanReader.group_plan(plan_ref)` returns
a published plan by id, version and content hash (nothing else: a draft is never returned) and `words(plan)` its item refs. The shapes and the seed move catalog are in [facilitation-moves.md](./facilitation-moves.md). The teacher guide is
returned to the console's reader only (usage `teacher`), never by `retrieve` (CUR-P1). Every text carries its `draft` mark (CUR-D25).

## Ports

```python
class Retrieval(Protocol):
    def retrieve(self, plan_ref: PlanRef, step: int, k: int, *, interests: frozenset[str] = frozenset()) -> list[Asset]: ...

class CurriculumPort(Protocol):                       # 001's ports.md, with the failure value of next_plan
    def next_plan(self, course_id: str, progress: ProgressView) -> PublishedPlan | NoPlan: ...
    def items(self, refs: Sequence[ItemRef]) -> list[PublishedItem]: ...   # raises UnknownItem(ref) for a reference no published plan holds
    def retrieve(self, plan_ref: PlanRef, step: int, k: int, *, interests: frozenset[str] = frozenset()) -> list[Asset]: ...

class AssessmentPort(Protocol):                       # 008-outcomes
    def assessment_assets(self, word_set: str) -> list[AssessmentAssets]: ...

class WordLabels(Protocol):                           # 002-learner-progress (its T040, done 2026-11-29: `ReportService` takes this port)
    async def labels(self, item_ids: Sequence[str]) -> Mapping[str, str]: ...
```

`retrieve` returns approved teaching assets of the pinned version only (CUR-P1): the assets attached to the step, in the
plan's order, the learner's interest variants first, untagged assets next and assets tagged only for other interests never
(CUR-D15); at most `k`; an empty list for a reference that names no published version. `next_plan` returns the latest published
version of the first plan of the course that the learner has not completed, when the prerequisites of its words are
introduced (`blocked` otherwise; `unpublished` when it has no published version). `AssessmentAssets` are those of the words of
the set that a published plan holds. `labels` gives the word each item teaches, as written in English (the lexeme of the
newest published or retired version of the item), by item id, for the guardian's text; an id that no published plan holds is
left out of the answer (CUR-D19). `ItemRef` is `002`'s: `item_id`, `version`.

## Authoring format (`content/curriculum/*.yaml`)

One file per item, per plan and per course (told apart by their first key `item`, `plan`, `course`), reviewed in pull requests;
a small YAML subset read without a dependency (CUR-D17). Content files hold no child data.

```yaml
item: w-brave                 # an item file
version: 1
word: brave
variants: [braver, bravest]   # proposed by `domain.leakgen`, approved by educators
allow_patterns: []
transliterations: [브레이브]    # Hangul forms that say the word (CUR-D11)
pronunciation: {accepted: [brave], korean_transfer: [브레이브], tolerance: 0.8, wide_tolerance: 0.6}   # a block mapping in the file
age_band: [5, 5]
level: ark-pilot-1
word_set: A                   # A, B (assessed) or C; an assessed word needs `assessment`
source: {provider: ark, licence: ark-proprietary, external_id: ...}      # a block mapping in the file
explanation: "..."
examples: ["..."]
story_seeds: ["...", {text: "...", tags: [robots]}]
hint_seeds: ["...", "...", "..."]           # levels 1 to 3, none says the word
story: "..."                                  # the concealing story (the narrate fallback)
ask_open: "..."                               # the use question
fallbacks: {ask: ..., hint1: ..., hint2: ..., hint3: ..., redirect: ..., reveal: ..., confirm: ..., acknowledge: ...}   # block mapping
korean: {instruction: ..., meaning_cue: ..., reexplain: ...}                                                          # block mapping
picture: media/brave.png
assessment: {pictures: [four locators], target: 0, prompt: "..."}                                                     # block mapping
```

```yaml
plan: plan-1                  # a plan file: the importer lays out the standard lesson (001 FR-TUT-2)
level: ark-pilot-1
age_band: [5, 5]
l1_support: hints             # none or hints
source: {provider: in-house, licence: in-house}      # a block mapping: the source of the plan's own texts
items: [w-brave@1, w-kind@1]
recap: "..."
wrap_up: "..."
re_engage: "..."
```

```yaml
course: course-1              # a course file: plans in order, the words each introduces, prerequisites as [first, then]
plans: [{plan: plan-1, introduces: [w-brave, w-kind]}, ...]     # a list of mappings in the file
prerequisites: [[w-brave, w-banana]]
```

`arkacademy curriculum import <dir>` imports the files as drafts (CUR-D4: nothing is published; a plan whose latest version is
published gets a new draft version, one in review is reported and left alone). `packet --plan P --version N` prints the
review packet: every text and every item's lexical data with its content hash for the educator. `approve --plan P --version N
--asset <id> --hash <sha256> --educator <id>` records an approval of that hash (the educator's bilingual capacity comes from
the registry). `preapprove` asks `005` for a verdict on every approved text without one, `submit` and `publish` run the
lifecycle; `publish` runs the checks of CUR-I2. The commands run against the services given to `cli.main`; the PostgreSQL
store that would back a real run is not built.

## Content-source anti-corruption layers

`curriculum.adapters.ark_import` maps an Ark Academy lesson record (format pending CUR-Q1: the build assumes `ark_lesson_id`,
`word`, `definition`, `sentences`, `story`, `picture`, `korean_gloss`, `level`, `age`) to a draft item file: the word, its
definition, examples and story map to `word`, `explanation`, `examples`, `story_seeds`; Ark Academy's id and the licence are
kept as the source (`ark`, `ark-proprietary`, `external_id`); what the record does not hold is listed in `missing` for the
educators. `curriculum.adapters.day_of_ai` (later, CUR-Q5) maps MIT Day of AI materials the same way with the licence
`CC-BY-NC-SA-4.0`, which `admits` only with a recorded written agreement (CUR-D9). Nothing in a source's model crosses into
the published language; nothing is published without the review of CUR-I2.
