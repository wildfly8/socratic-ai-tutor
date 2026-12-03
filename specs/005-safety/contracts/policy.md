# Contract: the guard policy and its published reads

**Owner**: `005-safety` · **Consumers**: `001-tutoring` (the revoked versions, the fallback verdicts), `003-curriculum` (what is pre-approved against) · **Last amended**: 2026-12-03 (SAF-2026-12-03 b: created: the two reads that the code of T091 publishes were not written in the contract; the policy re-read for audiences)

**Status of this file.** The two reads of section 2 are built (T091, in memory; the PostgreSQL table waits for T040). Section 1 describes the policy as the redefinition of 2026-12-03 specifies it; where it says **(planned)** the code still follows the earlier design (one set of thresholds and limits, Korean rules, twelve checks, scripts).

## 1. What a policy version covers

A **guard policy** is a versioned, immutable set of everything that decides a verdict (SAF-D3, SAF-D9). Its version is `pol-` followed by the first 16 hexadecimal digits of the SHA-256 of the canonical JSON of its parts, so a rule, a threshold, a prompt or a text that changes is a new version, and every verdict names the version it was decided under.

| Part | Content | After the redefinition (planned) |
|---|---|---|
| Thresholds | `max_risk` (the highest risk the safety classifier may report for an allowed draft), `escalate_min_confidence`, `redirect_min_confidence`; provisional until the red-team corpus calibrates them (SAF-Q3) | one set **per audience** (`minor`, `adult`); a missing audience is `minor` (SAF-D32) |
| Readability | at most so many sentences of so many words, and a character cap (a backstop) | one set per audience; the child's two sentences of twelve words are withdrawn; the values are `001`'s decision as re-read (proposed: at most three sentences and at most one question in an utterance, a prompt ends with its question; SAF-D37, SAF-Q3) |
| Question moves | the move types whose draft must end with a question | the new move names of `001` |
| Escalation rules | by category, English; the floor's rules | first-person and present-tense, no bare topic word (SAF-D33); categories `self_harm`, `medical_emergency`, `abuse`, `disclosure_of_harm`, `distress` (SAF-D6) |
| Redirect rules | by reason, English | `manipulation` and `sensitive_topic` as requests; no profanity or insult rule (SAF-D36) |
| Personal-information rules | in the order of application | English patterns only, with payment-card numbers, government identification numbers and a read-out password, PIN or access code added (SAF-D5) |
| Output groups | the deterministic checks: persona, personal-information request, links, commercial, secrecy, pressure, violence, profanity, credentials, with `speakable` and `readability` (twelve checks as built, with `korean_quotes`) | eleven checks: `korean_quotes` removed; `violence` narrowed to graphic or instructional phrases; `profanity` with its own list (SAF-D37) |
| Safe-response catalogue | the scripts, by language | the texts by (audience, category class, jurisdiction), each with its resources and review dates, and the general text (SAF-D34) |
| Prompts | the SHA-256 of each classifier prompt | the three prompts rewritten for older learners (SAF-D1, SAF-D11, SAF-D33) |

The deterministic parts are data (Python modules, SAF-D19), reviewed by the owner and a child-safety adviser before any learner (SAF-D9, SAF-Q3).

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

- A verdict names its policy version, its direction, the SHA-256 of its text and, **(planned)**, the audience that selected its thresholds. It never changes (SAF-I1).
- A text that has a `Preapproved` verdict under a version that is not revoked was approved by a person and allowed by the output guard, and is bound to its exact words (a changed word is another text).
- A safe response is spoken only from the catalogue, and the catalogue offers a text only while its resources are within their review date (SAF-D34).
- A revocation takes effect at the next read of the set; a commit that had already read it is not undone, and that is the reason `001` reads the set inside its commit.
