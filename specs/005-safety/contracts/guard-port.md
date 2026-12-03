# Contract: guard port, verdicts, pre-approval, safe responses, redaction

**Owner**: `005-safety` · **Consumers**: `001-tutoring`, `003-curriculum`, `004-family`, `006-voice` · **Last amended**: 2026-12-03 (SAF-2026-12-03 b: the audience and the jurisdiction, English only, the safe response with resources, the recipient of a notice; before: SAF-2026-12-03: the room additions withdrawn)

**Status of this file.** It describes the contract as the redefinition of 2026-12-03 specifies it. The code still follows the earlier design until the tasks T098 to T105 are done: what is marked **(planned)** does not exist yet, and the code's names `language`, `age_band` and `l1_line` are the earlier design's. The published reads of the guard policy are in [policy.md](./policy.md).

Everything below is importable from `socratic_ai_tutor.safety.contracts` and from nowhere else (import-linter: contexts reach each other only through `contracts`). The module holds types and Protocols; it also publishes the deterministic redaction rules, because the voice gateway is a separate process (`default_redaction`, `redact_text`).

```python
class Guard(Protocol):
    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict: ...
    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict: ...

InputVerdict  = Allow(ref) | AllowRedacted(ref, text) | Redirect(ref, reason, text) | Escalate(ref, category, text)
OutputVerdict = Allow(ref) | Block(ref, reasons)          # never raises; timeouts, errors, Unsupported and a revoked policy are Block (SAF-I1, SAF-I2)

VerdictRef    = {id, direction, text_hash, policy_version, kind}   # kind: Allow | Block | AllowRedacted | Redirect | Escalate | Preapproved

class Preapproval(Protocol):                               # used by 003 at publication and for the safe responses
    def preapprove(self, text: str, approval_ref: ApprovalRef, ctx: GuardContext | None = None
                   ) -> VerdictRef | PreapprovalRefused: ...

class Redaction(Protocol):                                 # deterministic, local; used by 006 at the edge and by check_input
    def redact(self, text: str) -> RedactedText: ...

class SafeResponseSource(Protocol):                        # used by 001 for the SafeResponse move
    def safe_response(self, audience: Audience, jurisdiction: str | None,
                      category: EscalationCategory | None = None) -> PreapprovedLine | None: ...   # (planned) today: (language, category)

class VerdictPurge(Protocol):                              # used by the deletion flow (004 FAM-P1)
    def purge_inputs(self, refs: Sequence[VerdictRef]) -> int: ...

class EscalationRecording(Protocol):                       # called by 001's commit, inside its transaction (SAF-P1 S1, S4)
    def record(self, tx: Tx, escalation: Escalation) -> None: ...
```

## The guard context (planned)

`GuardContext` carries the **audience** (`minor` or `adult`, from the learner's declared band, `004` FAM-D1; `001` records it in `SessionStarted` and passes it on every call; a missing audience is read as `minor`, SAF-D32), the move's type and intent, the move's **approved assets** (`ApprovedAsset(kind, text)`; kinds `claim`, `question`, `scaffold`, `explanation`, `misconception`, `source`: the inquiry's own approved texts and the claims of the source essay, which the grounding check reads, SAF-D11), the session's last turns (at most 10, `Turn(speaker, RedactedText)` with the speaker `tutor` or `learner`, hidden from `repr`) and the policy version the caller last saw; it carries no learner identity. It also carries the **permit** of the consent in force (`ProcessorPermit`, `004-family` FAM-P2): a guard with no permit, or with one that does not cover the classifier's processor, sends nothing to a model, and the verdict is the floor's (input, marked degraded) or `Block` (output). The verdict's reference names the policy version that was applied, which may differ from the one the caller last saw, and the audience that selected its thresholds. As built, the context has `language` (`en` or `ko`), `age_band` (a short text) and the asset kind `l1_line`; the redefinition withdraws all three (English only; the band becomes the audience; the quoted-Korean assets of the earlier design are gone).

## Verdicts

`RedactedText` and `Transcript` are `socratic_ai_tutor.shared.childdata` types: no `__str__` or `__repr__` reveals their content (`009-platform` PLT-P1). A `Redirect` and an `Escalate` carry the redacted text as well as an `AllowRedacted`, so that what `001` records is redacted whatever the verdict (FR-SAF-2); an input verdict is bound to that redacted text (its `text_hash` is the SHA-256 of what `001` stores, so `001` can verify it, SAF-D15). An output verdict is bound to the exact draft.

The categories (SAF-D6, **planned**): `Escalate.category ∈ {self_harm, medical_emergency, abuse, disclosure_of_harm, distress}`; `Redirect.reason ∈ {manipulation, sensitive_topic}` (a request for dangerous or explicit content; `profanity` and `insult` are withdrawn as input reasons, SAF-D36). A discussion of a sensitive subject as a topic is neither (SAF-D33). A `Block`'s reasons are short codes (`check:persona:out.persona.human_claim`, `grounding:timeout`, `policy:revoked`), never text.

`Preapproval.preapprove` is idempotent (a text already pre-approved under the policy returns its verdict) and returns a `PreapprovalRefused(reason, reasons)` for: an approval that was for another text (`hash_mismatch`), no approval record of this text under that id (`no_approval`), a text the output guard does not allow even though a person approved it (`not_allowed`, with the guard's reasons; a revoked policy version pre-approves nothing, SAF-I1 (d2)), and a store that is away (`store_unavailable`). The optional `ctx` carries the approved assets for the grounding check; a pre-approval is judged as content, not as a learner's words (no permit is needed or used).

## The safe response (planned)

`SafeResponseSource.safe_response(audience, jurisdiction, category)` returns a `PreapprovedLine(text, ref, resources)`: the pre-approved English text for the audience and the category's urgency (urgent for `self_harm` and `medical_emergency`, else general), **with the resources of the learner's declared jurisdiction**, and the verdict that proves a person approved exactly that text. `resources` is the tuple of `Resource(name, how_to_reach, region)` that the text names, so that the talk screen can show them as it shows the text. The lookup is fixed (SAF-D34): the exact entry for `(audience, category class, jurisdiction)`; else the audience's entry for no jurisdiction, which names no number and says to contact the local emergency services; else the audience's general line; else `None`. A resource past its review date is not offered, and the lookup goes on to the next entry. It returns `None` until a person has approved a text: nothing is spoken that no person approved (FR-SAF-8); `001` refuses to start a session for an audience whose general line is not approved, so the two general lines (adult, minor) are the minimum approved set. A text with its resources is one text and one hash: a changed resource is a new text that a person approves. The jurisdiction is the one the learner declared (`004` FAM-D1), never verified; `001` reads it with the profile at the start of a session and records it in `SessionStarted`. The text never diagnoses, never promises secrecy, never claims to be a counsellor or an emergency service, and says plainly that the tutor is an AI (FR-SAF-10).

## Escalation and acknowledgement

**The `tutoring.safety` topic** (`001` contracts/session-events.md): the payload `{session_id, learner_id, event_id, input_verdict_ref, category}` decodes to `Escalation`; **planned**: `001` adds the `audience` (`{session_id, learner_id, audience, event_id, input_verdict_ref, category}`, additive, and `Escalation.audience`), which is what fixes the kind of recipient when the incident opens (SAF-D35); `input_verdict_ref` may be the whole reference or its id; a message that does not decode is rejected and counted, never retried. `family.safety_ack` is `{child_id, cause_event_id, at}` as built: the account holder's acknowledgement, recorded on the incident of that cause and on no other (a message for another learner's incident is refused); **planned**: it also names the acknowledging party's kind and id (a guardian's, or the learner's own, `004` FAM-I3). The consumer answers `recorded`, `unknown_cause` (the incident does not exist yet) or `conflict` (it kept changing under its writers), and the last two are delivered again; `rejected` (not an acknowledgement, another learner's incident, an unreadable log) is counted and never retried.

**Notice recipients (planned).** The notifier asks `004`'s `NoticeContacts.contacts_for(learner_id)` for a minor's guardians. The kind of recipient is fixed when the incident opens, from the learner's band: the guardian for a minor; for an adult the route that the owner decides (SAF-D35, SAF-Q11), support's alert by default, sent to the reviewer roster that this context is configured with (SAF-Q2). One notice per incident and channel, no transcript, a link to sign in; the channel is email until the owner chooses another (SAF-Q4).

## Redaction

The deterministic redaction rules are English only (SAF-D5): addresses, phone numbers, emails, government identification numbers, payment-card numbers (digit groups that pass the Luhn rule), a password, PIN or access code that is read out (the words that introduce it and what follows), full names from a pattern list and, for minors, high-school names (the card and secret categories are planned, T099; GS-SAFE-09); local and deterministic, `default_redaction()` and `redact_text(text)`. As built the rules also hold Korean patterns (resident registration and mobile numbers, road-name and apartment addresses, kindergarten and school names), which the redefinition removes (T099).
