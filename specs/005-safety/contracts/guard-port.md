# Contract: guard port, verdicts, pre-approval, redaction

**Owner**: `005-safety` · **Consumers**: `001-tutoring`, `003-curriculum`, `006-voice` · **Last amended**: 2026-11-27 (SAF-2026-11-27 b)

```python
class Guard(Protocol):
    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict: ...
    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict: ...

InputVerdict  = Allow(ref) | AllowRedacted(ref, text) | Redirect(ref, reason) | Escalate(ref, category)
OutputVerdict = Allow(ref) | Block(ref, reasons)          # never raises; timeouts, errors and Unsupported are Block (SAF-I2)

VerdictRef    = {id, direction, text_hash, policy_version, kind}   # kind: Allow | Block | AllowRedacted | Redirect | Escalate | Preapproved

class Preapproval(Protocol):                               # used by 003 at publication and for scripts
    def preapprove(self, text: str, approval_ref: ApprovalRef) -> VerdictRef | PreapprovalRefused: ...

class Redaction(Protocol):                                 # deterministic, local; used by 006 at the edge and by check_input
    def redact(self, text: str) -> RedactedText: ...
```

`GuardContext` carries the age band, the move type and the move's approved assets and the lesson's last turns (for output
and its grounding check), the language of the text (`en`, `ko`) and the policy version in force; it carries no child
identity. `RedactedText` and `Transcript` have no `__str__` or `__repr__` that reveals their content (`009-platform`
PLT-P1). The safe-response scripts are published with `Preapproved` verdicts and fetched by `001` as fallbacks of the
`SafeResponse` move.
