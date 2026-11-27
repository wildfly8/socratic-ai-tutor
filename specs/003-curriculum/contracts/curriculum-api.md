# Contract: curriculum published language, retrieval and content-source anti-corruption layers

**Owner**: `003-curriculum` · **Consumers**: `001-tutoring`, `002-learner-progress`, `007-evaluation`, `008-outcomes` · **Last amended**: 2026-11-27 (CUR-2026-11-27 b)

## Published language (`curriculum.contracts`)

| Type | Fields |
|---|---|
| `ItemRef` | `item_id`, `version` |
| `PlanRef` | `plan_id`, `version`, `content_hash` |
| `LeakSpec` | `lexeme`, `variants[]`, `spelled` (derived), `allow_patterns[]`, `transliterations[]` (Hangul transliterations and loanword forms, CUR-D11) |
| `PublishedItem` | `ref`, `leak_spec`, `explanation`, `examples[]`, `story_seeds[]`, `hint_seeds[1..3]`, `pronunciation {accepted[], korean_transfer[], tolerance, wide_tolerance}`, `picture?` (teaching asset id), `age_band`, `level` |
| `PublishedPlan` | `ref`, `steps[] {kind, item_ref?, conceals, assets[], l1_lines? {instruction, meaning_cue, reexplain}}`, `fallbacks {step → move → {text, text_hash, verdict_ref}}`, `params` (`001` TUT-D6 defaults and `l1Support`) |
| `Asset` | `asset_id`, `kind` (text, picture), `usage` (teaching, assessment), `language` (`en`, `ko`), `source {provider: ark, mit-day-of-ai or in-house; licence; agreement_ref?}`, `content_hash` (over content and source), `tags` (interests) |
| `AssessmentAssets` | per assessed word: 4-picture choice sets (`usage = assessment`), the expressive prompt |

`arkacademy.shared.lexicon.leaks(text: str, spec: LeakSpec) -> bool` is pure: Unicode NFKC, case-fold, punctuation and
whitespace normalized; whole-word match of any variant; match of the spelled-out form with any separators ("b-r-a-v-e",
"b r a v e"); a match of a transliteration at the start of a Korean word (eojeol) whatever follows ("바나나를"); a match
inside an allow-pattern does not count.

## Retrieval port

```python
class Retrieval(Protocol):
    def retrieve(self, plan_ref: PlanRef, step: int, k: int, *, interests: frozenset[str] = frozenset()) -> list[Asset]: ...
```

Returns approved teaching assets of the pinned version only (CUR-P1); in the MVP the step's attached assets, preferring
variants tagged with the learner's interests.

## Authoring format (`content/curriculum/*.yaml`)

One file per item and per plan, reviewed in pull requests; imported as drafts by `arkacademy curriculum import`. The
review packet (`arkacademy curriculum packet <plan>`) lists every text with its hash for the educator; approvals are
recorded with `arkacademy curriculum approve --asset <id> --hash <sha256> --educator <id>`; `arkacademy curriculum publish`
runs the checks of CUR-I2. Content files hold no child data.

## Content-source anti-corruption layers

`curriculum.adapters.ark_import` maps Ark Academy's lesson materials (format pending CUR-Q1) to draft items and assets: a
word, its definition, examples and stories map to `lexeme`, `explanation`, `examples`, `story_seeds`; Ark Academy's ids
and the licence are kept as `source` (`ark`, `ark-proprietary`). `curriculum.adapters.day_of_ai` (later, CUR-Q5) maps
MIT Day of AI materials the same way with licence `CC-BY-NC-SA-4.0`, which `admits` only with a recorded written
agreement (CUR-D9). Nothing in a source's model crosses into the published language; nothing is published without the
review of CUR-I2.
