# Contract: guard port, verdicts, pre-approval, redaction

**Owner**: `005-safety` · **Consumers**: `001-tutoring`, `003-curriculum`, `004-family`, `006-voice` · **Last amended**: 2026-12-02 (SAF-2026-12-02: the room additions, proposed, not built, [group-scripts.md](./group-scripts.md); before: SAF-2026-11-28 b)

Everything below is importable from `arkacademy.safety.contracts` and from nowhere else (import-linter: contexts reach each
other only through `contracts`). The module holds types and Protocols; it also publishes the deterministic redaction rules,
because the voice gateway is a separate process (`default_redaction`, `redact_text`).

```python
class Guard(Protocol):
    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict: ...
    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict: ...

InputVerdict  = Allow(ref) | AllowRedacted(ref, text) | Redirect(ref, reason, text) | Escalate(ref, category, text)
OutputVerdict = Allow(ref) | Block(ref, reasons)          # never raises; timeouts, errors and Unsupported are Block (SAF-I2)

VerdictRef    = {id, direction, text_hash, policy_version, kind}   # kind: Allow | Block | AllowRedacted | Redirect | Escalate | Preapproved

class Preapproval(Protocol):                               # used by 003 at publication and for scripts
    def preapprove(self, text: str, approval_ref: ApprovalRef, ctx: GuardContext | None = None
                   ) -> VerdictRef | PreapprovalRefused: ...

class Redaction(Protocol):                                 # deterministic, local; used by 006 at the edge and by check_input
    def redact(self, text: str) -> RedactedText: ...

class SafeResponseSource(Protocol):                        # used by 001 for the SafeResponse move
    def safe_response(self, language: str, category: EscalationCategory | None = None) -> PreapprovedLine | None: ...

# SAF-2026-12-02, proposed (see group-scripts.md): the room additions
class SafeResponseSource(Protocol):   # addition
    def group_safe_response(self, script_id: str, language: str) -> PreapprovedLine | None: ...   # None: no approved line; the facilitator hands back in silence (fail closed)
# GuardContext.room: RoomGuardContext | None (attribution, permits per possible speaker, forbidden terms, named child); Escalation is AttributedEscalation | UnattributedEscalation (no child id)

class VerdictPurge(Protocol):                              # used by the deletion flow (004 FAM-P1)
    def purge_inputs(self, refs: Sequence[VerdictRef]) -> int: ...

class EscalationRecording(Protocol):                       # called by 001's commit, inside its transaction (SAF-P1 S1, S4)
    def record(self, tx: object, escalation: Escalation) -> None: ...
```

`GuardContext` carries the language of the text (`en`, `ko`), the age band, the move type and intent, the move's approved assets
(`ApprovedAsset(kind, text)`; the kind `l1_line` is the only Korean a draft may quote, TUT-D19), the lesson's last turns (at most
10, `Turn(speaker, RedactedText)`, hidden from `repr`) and the policy version the caller last saw; it carries no child identity.
It also carries the **permit** of the consent in force (`ProcessorPermit`, `004-family` FAM-P2): a guard with no permit, or with
one that does not cover the classifier's processor, sends nothing to a model, and the verdict is the floor's (input, marked
degraded) or `Block` (output). The verdict's reference names the policy version that was applied, which may differ from the one
the caller last saw.

`RedactedText` and `Transcript` are `arkacademy.shared.childdata` types: no `__str__` or `__repr__` reveals their content
(`009-platform` PLT-P1). A `Redirect` and an `Escalate` carry the redacted text as well as an `AllowRedacted`, so that what `001`
records is redacted whatever the verdict (FR-SAF-2); an input verdict is bound to that redacted text (its `text_hash` is the
SHA-256 of what `001` stores, so `001` can verify it, SAF-D15). An output verdict is bound to the exact draft.

`Preapproval.preapprove` is idempotent (a text already pre-approved under the policy returns its verdict) and returns a
`PreapprovalRefused(reason, reasons)` for: an approval that was for another text (`hash_mismatch`), no approval record of this
text under that id (`no_approval`), a text the output guard does not allow even though a person approved it (`not_allowed`, with
the guard's reasons), and a store that is away (`store_unavailable`). The optional `ctx` carries the approved assets for the
grounding check; a pre-approval is judged as content, not as a child's words (no child permit is needed or used).

`SafeResponseSource.safe_response` returns the pre-approved safe-response script of the language, the urgent one for a critical
category (self-harm, medical emergency), else the general one, falling back to the other script of the language, and `None`
until a person has approved a script: nothing is spoken that no person approved (FR-SAF-8).

**The `tutoring.safety` topic** (`001` contracts/session-events.md): the payload `{session_id, learner_id, event_id,
input_verdict_ref, category}` decodes to `Escalation`; `input_verdict_ref` may be the whole reference or its id; a message that
does not decode is rejected and counted, never retried. `family.safety_ack` is `{child_id, cause_event_id, at}`: the guardian's
acknowledgement, recorded on the incident of that cause and on no other (a message for another child's incident is refused).
The consumer answers `recorded`, `unknown_cause` (the incident does not exist yet) or `conflict` (it kept changing under its
writers), and the last two are delivered again; `rejected` (not an acknowledgement, another child's incident, an unreadable log)
is counted and never retried.
