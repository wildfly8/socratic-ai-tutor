# Contract: the teacher console API

**Owner**: `011-facilitation` (the hosting and the scopes are `009-platform`'s, the operator role is `004-family`'s FAM-D31) · **Last amended**: 2026-12-02 (FAC-2026-12-02, proposed, not built; FAC-D20)

What the teacher's console (`web/src/console/`) can read and do. It is a class operator's surface: it shows the room, never a family's
records. This contract owns the commands and the routes; `009-platform`'s `contracts/teacher-console.md` only mounts and guards them (scopes, hosting). Calls are authenticated under `009`'s `ClassScope` (a class, never a child or a household); a teacher reaches only their own
classes.

## Commands (REST, JSON; each carries `Idempotency-Key`, which is the command's cause, FAC-D15)

| Route | Command | Effect (data-model.md §5) | Reply |
|---|---|---|---|
| `POST /classes` | open a class: `plan_ref`, roster, teachers | `OpenClass`; `WF(plan)` or refusal | `class_id` |
| `POST /classes/{id}/start` | `StartClass` | needs every teacher's console connected | 204 |
| `POST /classes/{id}/pause` · `/resume` | `Pause`, `Resume` | all rooms `Paused`, or `Paused` / `HandedBack` / `SafetyHold` rooms `Live` again; Lumi yields at once (VOX-I5) | 204 |
| `POST /classes/{id}/skip` | `Skip` | one `PhaseAdvanced` | 204 |
| `POST /classes/{id}/rooms/{room}/takeover` · `/release` | `TakeOver`, `Release` | floor `Teacher`, or back to `Free` with a `ResumeCue` | 204 |
| `POST /classes/{id}/rooms/{room}/invite` | `InviteChild(p)` | a teacher-directed invitation (the second-in-a-row exemption) when the room is `Live` and the child invitable | 204 or `409 not-invitable` |
| `POST /classes/{id}/children/{p}/remove` | `RemoveChild(p)` | `RemoveParticipant(TeacherRemoved)`; the class goes on | 204 |
| `POST /classes/{id}/cue` | `Cue(kind)` | raises `TeacherCue` drift | 204 |
| `POST /classes/{id}/breakouts` · `/rooms/{room}/ack` | open a breakout (`members`), `AcknowledgeBreakout` | needs a current acknowledgement; the console sends `ack` every 10 s while a breakout is open (`ackTimeoutS = 30`, FAC-D12) | 204 or `409 no-acknowledgement` |
| `POST /classes/{id}/end` | `End` | `EndClass(TeacherEnded)` | 204 |

A command with a known key returns the first reply (idempotent). A command refused by `decide` returns `409` with a code (`not-invitable`,
`no-acknowledgement`, `class-ended`, `stale`), never a stack trace and never a child's data. A command applies **before any move decided
earlier** (FAC-I3) and sets `tseq`.

## The view (a server-sent event stream, `GET /classes/{id}/view`)

Each message is the console's whole view or its change, derived from the events and nothing else:

```json
{ "class": {"status": "Running", "phase": {"index": 2, "kind": "Activity", "elapsed_s": 410, "budget_s": 600}, "remaining_s": 1480},
  "teachers": [{"id": "T-1", "console_connected": true}],
  "rooms": [{"id": "main", "mode": "Live", "floor": {"holder": "Child", "nickname": "Ji-woo", "since_s": 3},
             "lumi": {"state": "listening"}, "members": [{"nickname": "Ji-woo", "present": true, "eligible": true, "released": false}],
             "ladder": null, "drift": []}],
  "alerts": [{"id": "a-7", "kind": "handed_back", "room": "b1", "at": "2026-12-02T10:41:00-08:00", "acknowledged": false}],
  "facilitator": {"alive": true, "heartbeat_age_s": 2} }
```

- Roster rows show **nickname, present, eligible for Lumi** and whether the child is released from this activity; nothing about progress,
  hesitation, mistakes, the ledger's counts, the consent evidence, a guardian, a household or a minute count (FAM-D31).
- The floor shows who holds it and for how long; Lumi's state is `idle`, `speaking`, `listening`, `held`, `handed_back` or `lost`.
- An alert is shown until the teacher acknowledges it. An acknowledgement of an alert is not a guardian's acknowledgement of a safety
  block (FAM-D7) and clears nothing in the child's gate.
- No transcript, no audio, no frame appears in the view; times are shown in Pacific time.

## The facilitator-lost path (FAC-P4 S-P4.5)

The console computes `facilitator.alive` from a heartbeat that does not pass through the runner or the event store: the voice gateway
publishes the room connection's state and the runner's heartbeat age. When the heartbeat is older than `R` the console shows "Lumi is not
in the room", sends `FacilitatorLost` to the alert topic (written by the console's own service, not the runner) and keeps every
teacher command available (the commands are accepted when the class resumes, and until then they are queued by the API for the
runner, bounded by their keys). The class goes on with the teacher.

## As built: the screen (2026-12-02, `web/src/console/`; built against a scripted fake, not against `011`'s runner)

`web/console.html` is a third Vite page beside the talk screen and the portal. It reads the view with `fetch` and a reader (not `EventSource`: a refusal is a typed error and the reconnection, 1 s doubling to 15 s, is the console's own), takes each message as the whole view or some of its five parts (a part present replaces what was held), keeps the last good view when a message cannot be read and says so, and closes a stream that is quiet for 45 s. It sends `ack` at once and every 10 s to each open breakout, or to `main` when none is open. Korean first, English second, no string in a component, drafts marked, every control at least 44 px, a persistent polite and assertive live region, a safety hold, a lost breakout and a lost facilitator announced assertively, shown large and kept until acknowledged, times in Pacific time, no storage. The facilitator is shown as lost when the server says so or when `heartbeat_age_s` plus the time since the message passes `R = 15 s` (proposed, FAC-Q11).

What the screen needed and the contract above does not say (assumptions, to be settled with `009` and the runner pass; each is one line in `routeOf` and in the fake):
1. **A child in a command**: `invite` names the room only (`009`'s `ROUTES`), so the child is sent in the body as `{"participant_id"}`; the roster rows of the view carry the class's own pseudonymous `id` of each child (the contract's example has only the nickname), because `invite` and `remove` need it.
2. **Acknowledging an alert** has no route: the screen sends `POST /rooms/{room}/ack` with `{"alert_id"}` (the alert's room, or `main` when that breakout has closed) and the view then says `acknowledged: true`.
3. **`FacilitatorLost`** is computed by the screen, but no route lets the console send it to the alert topic (the paragraph above): the screen only shows it.
4. The class's `status` may carry `ended_reason`, a room its `kind` (`main`, `breakout`; else read from its id) and a ladder `{rung, rungs}`; `Cue(kind)` is offered as one cue, `reanchor`.
5. `009`'s `create_console_app` does not serve `console.html` (the portal's has `static_dir`): the test server does, with the same headers.

## Settled (2026-12-02 c, built in `application/hosting.py`, tested in `tests/integration/facilitation/test_console_backend.py`)

The five assumptions above are decisions (FAC-D26):
1. **Child in a command**: `invite` and `remove_child` take the child as `participant_id`, from the path when `009`'s route has one, else from the body. The view's roster rows carry `id` (the class's pseudonymous id, never a household or consent datum).
2. **Acknowledging an alert**: `POST /classes/{id}/rooms/{room}/ack` with `{"alert_id"}` acknowledges that alert (204; `409 stale` for an unknown one); without `alert_id` it is `AcknowledgeBreakout`. An alert stays in the view with `acknowledged: true`; one open alert of a kind per room. It clears nothing in any child's gate (FAM-D7).
3. **FacilitatorLost** is raised by the console service itself, not the runner: when the view finds the runner's heartbeat older than `R` (the plan's `deadman_s`, 15 s, FAC-Q11) on a Running or Closing class it raises one `facilitator_lost` alert (room `main`); `ClassOps.hand_back_and_end` raises it too and ends the class `Abandoned`. It needs no route.
4. The view's `class` has `ended_reason`; a room has `kind` (`main`, `breakout`) and `ladder: {rung, rungs}` or null; `Cue(kind)` accepts `reanchor` only (else `409 stale`).
5. **Static page**: `009`'s `create_console_app`/`ROUTES` must serve `console.html` from a `static_dir` as the portal's app does (amendment requested of `009`; no platform code was changed here).
