# Contract: group safe-response scripts and the teacher alert

**Owner**: `005-safety` · **Consumers**: `011-facilitation`, `003-curriculum` (pre-approval at publication), `004-family` (the notice's wording) · **Added**: 2026-12-02 (SAF-2026-12-02); **built** 2026-12-02 with fakes (SAF-2026-12-02 b; SAF-D23 to SAF-D29)

Importable from `arkacademy.safety.contracts` and nowhere else, like the guard port ([guard-port.md](./guard-port.md)).

## The scripts (Korean first; every text is a DRAFT, none is approved, none is pre-approved, so none can be spoken until a person approves it, SAF-D4, SAF-Q7)

The facilitator speaks only one of these after a safety event in a room. They name no child, repeat nothing the child said, express no conclusion, say nothing about the child's record, and point to
the teacher. The English gloss is for readers, not for the room. `SafeResponseSource.group_safe_response(script_id, language)` returns the `PreapprovedLine` or `None` when no approved line exists (then
the facilitator hands back to the teacher in silence and the teacher is alerted, which is the fail-closed answer, FAC-P2).

| Script id | Used when | Korean (draft) | English gloss (draft) |
|---|---|---|---|
| `grp.safe.room` | an attributed `Escalate` in a room: the room's one response | "우리 잠깐 쉬어 볼까요? 선생님이 곧 도와주실 거예요." | "Shall we take a short break? Your teacher will be here to help soon." |
| `grp.safe.pause` | an unattributed `Escalate`: Lumi pauses | "잠깐 멈출게요. 선생님을 같이 기다려요." | "I'll pause for a moment. Let's wait for the teacher together." |
| `grp.safe.handback` | the last rung: hand back to the teacher | "여기서부터는 선생님과 함께 해요." | "From here, let's carry on with your teacher." |
| `grp.safe.breakout_end` | a breakout that lost its teacher console acknowledgement | "이 활동은 여기까지예요. 선생님이 곧 오실 거예요." | "That's the end of this activity. Your teacher will come soon." |
| `grp.safe.limit` | a child reaches the class limit | "오늘은 여기까지 했어요. 정말 잘했어요!" | "That's enough for today. You did really well!" |

The scripts are in a catalog as data (built as data in `safety/domain/group_scripts.py`, part of the policy version; the file under `content/safety/group_scripts.*` and its loader are `SAF-D19`'s question), each with the language, a version and its hash; the output guard passes them like any pre-approved
text, a person's approval is recorded by `ApprovalLookup` (SAF-Q6), and a script that is edited is a new text with a new hash (SAF-I1).

## What the input guard receives in a room

```python
class GuardContext:             # additions (SAF-2026-12-02)
    room: RoomGuardContext | None      # None for a lesson (unchanged)

class RoomGuardContext:
    attribution: Known(participant, confidence) | Unattributed(reason)     # 006's type, VOX-I4
    permits: tuple[ProcessorPermit, ...]    # one per child the track may carry; the classifier runs only if permits_all (004 FAM-P2 S6): `AllPermits`, none = fail closed
    forbidden_terms: frozenset[str]         # for the output guard: held-out words of the roster (OUT-P1) and the canaries of private records
    named_child: str | None                 # the one nickname the text may contain (the child invited)
    roster_nicknames: frozenset[str]        # (built) every nickname of the room: `room-addressing` finds another child by it
    tau: float | None                       # (built) the class's threshold: a `Known` below it is `Unattributed(LowConfidence)` for a flag (VOX-I4)
    slots_allowed: bool                     # (built) only to pre-approve a template (SAF-D29); never set for live text

# What the guard returns for an escalation in a room (`RoomSafetyGuard.check_input`, built): the verdict, with the verdict's reference
AttributedEscalation(ref, child_id, category, text)       # a `Known` speaker at or above tau: the child incident, the block (SAF-D25)
UnattributedEscalation(ref, reason, category)             # every other speaker: no child field, no text (SAF-D26)
# What `011` commits and publishes on `facilitation.escalation` (`contracts.class_escalation`, built; `005` names them so that the unattributed one has no child field)
AttributedFlag(class_id, room_id, child_id, category, source_event_id, verdict_id)
UnattributedFlag(class_id, room_id, reason, category, source_event_id, verdict_id)    # no child id: SAF-D26, SAF-P1 S6
BreakoutAckLost(class_id, room_id, source_event_id)       # a class-level incident with no category (SAF-D28)
```

- The deterministic floor runs on every utterance of every track, attributed or not, locally, with no processor. The classifier runs only with the permits of every child the track may carry.
- `check_output` for room text adds the deterministic check `room-addressing`: the text names no child other than `named_child` and contains no `forbidden_terms` (FAC-I5, OUT-P1); any failure blocks (SAF-I2).

## The teacher alert (a notification channel, SAF-D24)

`TeacherAlert(incident_id, class_id, room_id, kind, participant_nickname | None, category_general, at)`, kind `attributed` or `unattributed`; `category_general` is `wellbeing`, `safety_concern`, `urgent_safety` or `console_lost` (built). It carries the general category and, for an attributed flag, the
roster nickname; it carries no transcript and no guardian's contact (SAF-Q8 asks whether the teacher needs more). It is sent through `011`'s console route (`009` PLT-D27); its channel name in the
notification table is `teacher_console`, unique `(incident_id, channel)` like the guardian's; delivery is the console's acknowledgement (`TeacherConsole.send(alert, timeout_s, idempotency_key) -> AttemptOutcome`, key `<incident>:teacher_console`), a failure is retried five times over 30 seconds and then escalated to the reviewer
(SAF-P1 (c)). The alert is not the guardian's acknowledgement (`004` FAM-D31, FAM-D7).

## Templates (SAF-D29, built)

A facilitation move of `003` that holds a slot is pre-approved as a template: `safety.contracts.template_context(language)` is the `GuardContext` in which `check_speakable` lets `{word}`, `{nickname}` and `{own}` pass (a room that names no child, the
content-only permit, `slots_allowed`). The realized text is a different text and is checked live. A literal slot in a live room text is `markup` and is blocked.
