# Contract: the teacher console's routes

**Owner**: `009-platform` (transport, guards, scope) with `011-facilitation` (what the commands mean) · **Added**: 2026-12-02 (PLT-2026-12-02; PLT-D27) · **Built 2026-12-02**: the hosting, the guards, the scopes, the authenticator port and the route classification, against a fake backend; `011` supplies the real backend

The teacher console is a web screen for a class operator (`004` FAM-D31): the roster, who has the floor, Lumi's state, pause, take over, release and end, alerts. Its routes sit on the platform's HTTP
conventions of the parent portal (`004` FAM-D21: pure ASGI guards, JSON only, closed bodies of at most 8 KiB, `__Host-` cookies, double-submit CSRF token, `Content-Security-Policy`, `Cache-Control: no-store`,
every error `{"error": code}`, one log line of method, route template, status and milliseconds, no child data in any log line or error).

The **commands and their meaning** (open, start, pause, resume, skip, take over, release, invite, remove a child, cue, breakouts and their acknowledgement, end) and the routes that carry them are `011`'s:
[../../011-facilitation/contracts/teacher-console-api.md](../../011-facilitation/contracts/teacher-console-api.md). This context hosts them: it mounts them under `/api/` and gives them the properties below.

| Property | What the platform guarantees |
|---|---|
| Mounting | every route of the console API sits under `/api/`, every state-changing route takes the CSRF token twice and an `Idempotency-Key`; `/healthz` is shared with the portal |
| The live stream | one server-sent-events stream per console (`GET /api/classes/{id}/view`, the name `011`'s contract gives it) carries roster rows (nickname, present, eligible, floor), Lumi's state, the plan's phase and time left, and alerts; a lost stream is a lost acknowledgement for a breakout after the bound `011` sets (SAF-D28) |
| The acknowledgement | the console's periodic `ack` is a command like the others; the platform routes it to `011`'s `AcknowledgeBreakout` and to the alert's delivery state (SAF-D24) |
| Scope | `OperatorScope` for `/api/me`-style reads and `ClassScope(class_id, operator_id)` for everything under a class |
| Errors | `{"error": code}` from `011`'s closed list, never a stack trace and never a child's data |

- **Scope.** `OperatorScope(operator_id)` and `ClassScope(class_id, operator_id)` join the shared kernel's scopes (`shared.scope`, `009`'s module, semantics with `004` FAM-D31): a class scope reaches the
  class-level tables of that class (`app.class_id`, row-level security forced, PLT-P2 S8) and nothing keyed by a child's record; the console's roster row is a view of nickname, present, eligible and floor, with no
  household, contact, consent evidence, ledger or progress (FR-FAM-15). A route not classified fails the scope test, as the portal's isolation test does (`004`).
- **The stream** is one connection per console; a lost stream is a lost acknowledgement for a breakout (SAF-D28) after the bound that `011` sets; the commands are idempotent, so a reconnect that resends is safe.
- **Authentication** of the operator is a port with a fake (`OperatorAuthenticator`, `004` FAM-Q14): a production profile refuses the fake, as the portal does (FAM-D20).
- The screen itself is `web/` and `011`'s; Korean first and English second like the portal (FAM-D24); no strings in components.

**As built** (`platform.domain.console`, `platform.application.console`, `platform.adapters.{http_console, http_console_security, fake_console}`, `platform.contracts.console`):

- **The route table** (`ROUTES`) is the one `011` names, under `/api/`, plus `/healthz` and `GET /api/me`; **every route is classified** (`ScopeKind`: `OPERATOR`, `CLASS`, `PUBLIC`) and a route that is not in the table is not mounted
  (there is no other way to add one), which the route-classification test checks against the ASGI application and against `011`'s contract text.
- **`ConsoleHost.handle`** is the framework-free core: route, authenticate (`OperatorAuthenticator.authenticate(session token) -> OperatorScope | None`), narrow to `ClassScope(class_id, operator_id)` after `owns(operator, class_id)`
  (a class that is not theirs is answered **404 `not_found`, as an unknown class is**), ask for the `Idempotency-Key` and a closed JSON body, hand a `ConsoleCommand(name, scope, params, body, key)` to `ConsoleBackend.handle` and turn the
  `ConsoleReply` into a status and a code. A code outside the closed lists (`PLATFORM_CODES`, `FACILITATION_CODES`) and an exception are both `500 internal`: no stack trace and no child's data leave, and the exception's type, never its
  message, is logged. The stream is `ConsoleBackend.view(scope)`, one `data:` line of compact JSON per event, a keepalive comment while quiet, the backend's iterator closed however it ends.
- **The guards** are the portal's (`004` FAM-D21), re-made for the console because contexts reach each other only through `contracts`: security headers on every response (no inline script, no microphone, camera or location:
  the console is audio-free), bodies of at most 8 KiB refused before a route reads them, origin on the list and JSON when there is a body and the CSRF token twice (`__Host-ark_console_csrf` cookie and `X-CSRF-Token`, bound to the
  `__Host-ark_console_session` cookie by an HMAC; `GET /api/me` issues it), one counts-only access line (method, route template, status, milliseconds). The portal's guards and these are two copies of one idea: hoisting them to
  one module is a refactor for the coordinator (it touches `004`'s adapters).
- **Production**: `require_authenticator` refuses the development fake in staging and the pilot, `configuration_problems` also refuses origins that are not named and secure, and a production application needs a CSRF key.
- **Not built**: how an operator signs in (the session token's issue; `004` FAM-Q14), the screen (`web/src/console/`, `011`), and the real backend.

## Amendment requested by `011` (2026-12-02, spec only; no platform code was changed)

The console screen (`web/console.html`, a Vite page beside the portal) needs `create_console_app` to serve it: it takes a `static_dir` as the portal's application does, serves `console.html` and its assets from it with the same security headers, and routes under `/api/` are unchanged. `ROUTES` also gains `POST /api/classes/{id}/rooms/{room}/ack` carrying an optional `{"alert_id"}` (acknowledges an alert; without it, `AcknowledgeBreakout`), and `invite`/`remove_child` pass `participant_id` from the body to the command's params. `CONTEXT_ORDER` (`platform/domain/migrations.py`) must list `facilitation` after `family` so the migrator accepts `0001_facilitation.sql`.
