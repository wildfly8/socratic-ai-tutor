# Contract: curriculum published language, retrieval and partner anti-corruption layer

**Owner**: `003-curriculum` · **Consumers**: `001-tutoring`, `002-learner-progress`, `007-evaluation`, `008-outcomes` · **Last amended**: 2026-11-27 (CUR-2026-11-27)

## Published language (`curriculum.contracts`)

| Type | Fields |
|---|---|
| `ItemRef` | `item_id`, `version` |
| `PlanRef` | `plan_id`, `version`, `content_hash` |
| `LeakSpec` | `lexeme`, `variants[]`, `spelled` (derived), `allow_patterns[]` |
| `PublishedItem` | `ref`, `leak_spec`, `explanation`, `examples[]`, `story_seeds[]`, `hint_seeds[1..3]`, `pronunciation {accepted[], tolerance}`, `picture?` (teaching asset id), `age_band` |
| `PublishedPlan` | `ref`, `steps[] {kind, item_ref?, conceals, assets[]}`, `fallbacks {step → move → {text, text_hash, verdict_ref}}`, `params` (`001` TUT-D6 defaults) |
| `Asset` | `asset_id`, `kind` (text, picture), `usage` (teaching, assessment), `content_hash`, `tags` (interests) |
| `AssessmentAssets` | per assessed word: 4-picture choice sets (`usage = assessment`), the expressive prompt |

`arkacademy.shared.lexicon.leaks(text: str, spec: LeakSpec) -> bool` is pure: Unicode NFKC, case-fold, punctuation and
whitespace normalized; whole-word match of any variant; match of the spelled-out form with any separators ("b-r-a-v-e",
"b r a v e"); a match inside an allow-pattern does not count.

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

## Partner anti-corruption layer

`curriculum.adapters.partner` maps the partner's records (provider and API pending CUR-Q1) to draft items and assets:
the partner's word, definition and examples map to `lexeme`, `explanation`, `examples`; the partner's ids and licence are
kept as `source`. Nothing in the partner's model crosses into the published language; nothing is published without the
review of CUR-I2.
