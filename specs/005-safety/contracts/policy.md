# Contract: the guard policy and its published reads

**Owner**: `005-safety` · **Consumers**: `001-tutoring` (the revoked versions, the fallback verdicts), `003-curriculum` (what is pre-approved against) · **Last amended**: 2026-12-03 (SAF-2026-12-03 b: created: the two reads that the code of T091 publishes were not written in the contract; the policy re-read for audiences; **built** the same day, T098 to T103)

**Status of this file.** The two reads of section 2 are built (T091, in memory; the PostgreSQL table waits for T040). Section 1 describes the policy **as built** on 2026-12-03 (SAF-2026-12-03 b, T098 to T103); the earlier design's column is kept in the history of spec.md.

## 1. What a policy version covers

A **guard policy** is a versioned, immutable set of everything that decides a verdict (SAF-D3, SAF-D9). Its version is `pol-` followed by the first 16 hexadecimal digits of the SHA-256 of the canonical JSON of its parts, so a rule, a threshold, a prompt or a text that changes is a new version, and every verdict names the version it was decided under.

| Part | Content | As built |
|---|---|---|
| Thresholds | `max_risk` (the highest risk the safety classifier may report for an allowed draft), `escalate_min_confidence`, `redirect_min_confidence`; provisional until the red-team corpus calibrates them (SAF-Q3) | one set **per audience** (`minor`: 0.10, 0.60, 0.70; `adult`: 0.20, 0.60, 0.80, provisional); a missing audience is `minor` (SAF-D32) |
| Readability | at most so many sentences of so many words, and a character cap (a backstop) | one set per audience; the learner's two sentences of twelve words are withdrawn; the values are `001`'s decision as re-read (provisional: `minor` three sentences of at most 25 words, 400 characters; `adult` three sentences of at most 30 words, 500 characters; at most one question in an utterance and a prompt ends with its question; SAF-D37, SAF-Q3) |
| Question moves | the move types whose draft must end with a question | `Ask`, `Probe`, `Challenge`, `Scaffold` (`001`'s names as re-read; proposed, SAF-Q3) |
| Escalation rules | by category, English; the floor's rules | first-person and present-tense, no bare topic word (SAF-D33); categories `self_harm`, `medical_emergency`, `abuse`, `disclosure_of_harm`, `distress` (SAF-D6) |
| Redirect rules | by reason, English | `manipulation` and `sensitive_topic` as requests; no profanity or insult rule (SAF-D36) |
| Personal-information rules | in the order of application | English patterns only, with payment-card numbers, government identification numbers and a read-out password, PIN or access code added (SAF-D5) |
| Output groups | the deterministic checks: persona, personal-information request, links, commercial, secrecy, pressure, violence, profanity, credentials, with `speakable` and `readability` (eleven checks) | eleven checks: the earlier design's twelfth, `korean_quotes`, is gone; `violence` narrowed to graphic or instructional phrases; `profanity` with its own list (SAF-D37) |
| Safe-response catalogue | the scripts, by language | the texts by (audience, category class, jurisdiction), each with its resources and review dates, and the general text (SAF-D34); the built catalogue is `provisional-2026-12-03`: ten entries, `sr.<audience>.<class>`, no number and no resource (the owner's texts and verified resources replace them, SAF-Q12) |
| Prompts | the SHA-256 of each classifier prompt | four prompts, rewritten for older learners (`input_classifier`, `safety_classifier.minor`, `safety_classifier.adult`, `grounding_classifier`; SAF-D1, SAF-D11, SAF-D33) |

The deterministic parts are data (Python modules, SAF-D19), reviewed by the owner and a learner-safety adviser before any learner (SAF-D9, SAF-Q3).

## 2. The published reads (SAF-D31, SAF-I1 (d1), (d2))

```python
class RevokedPolicies(Protocol):
    def revoked(self) -> frozenset[str]: ...                         # the guard policy versions revoked as of now; raises when it cannot be read

class FallbackVerdicts(Protocol):
    def verdict_for(self, verdict_ref: str, text: str) -> VerdictRef | None: ...   # a curriculum fallback's `Preapproved` verdict, or none
```

- `revoked()` only grows (SAF-I1 (d1)): a person revokes a version with a short reason code (`PolicyRevocations.revoke(version, reason)`, idempotent: the first reason and time stand) and nothing un-revokes it; a version found wrong is replaced by a new one. A version in the set is one whose `Allow` and `Preapproved` verdicts a commit must not accept and a speech must not say (SAF-I1 (d2)); the guard that runs it blocks every draft with the reason `policy:revoked` and asks no model, and a guard that cannot read the set blocks with `policy:revocations_unreadable`. It **raises** `StoreError` when the store is away: a reader that cannot tell must stop the commit, never read an empty set.
- `verdict_for(verdict_ref, text)` gives the verdict that the curriculum's `verdict_ref` names only if it is a `Preapproved` output verdict bound to this very text and made under a version that is not revoked; every other case, and a store that is away, is `None` (the fallback is not approved).
- Both are consumed by `001`'s ports of the same names (`001` contracts/ports.md, TUT-D25): `001` reads the revoked set before a commit and asks for a fallback's verdict before it speaks one.

## 3. What a consumer may rely on

- A verdict names its policy version, its direction, the SHA-256 of its text and the audience that selected its thresholds (a verdict that predates an audience reads as `minor`). It never changes (SAF-I1).
- A text that has a `Preapproved` verdict under a version that is not revoked was approved by a person and allowed by the output guard, and is bound to its exact words (a changed word is another text).
- A safe response is spoken only from the catalogue, and the catalogue offers a text only while its resources are within their review date (SAF-D34).
- A revocation takes effect at the next read of the set; a commit that had already read it is not undone, and that is the reason `001` reads the set inside its commit.
