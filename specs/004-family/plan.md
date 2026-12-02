# Plan: Family and consent

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-02 (FAM-2026-12-02 b: the class extension built, with its measurements below; FAM-2026-12-02: the class extension planned; FAM-2026-11-29 b: the parent portal, FAM-D19 to FAM-D26; FAM-2026-11-28: built over in-memory storage)

## Decisions in force

Domain decisions FAM-D1 to FAM-D8 and FAM-D11 to FAM-D16 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| FAM-D9 | `family.contracts.ChildGate` is the only way to obtain a `GateToken`; repositories of every context take a `GateToken` argument, valid only in the transaction that produced it (a token carries the transaction id and is checked) | A3 and S1–S2 of FAM-P1 made structural; an import contract keeps raw SQL on child-data tables inside repositories |
| FAM-D10 | The purge job runs schema by schema from a deletion manifest each context registers (`001` events and checkpoints, `002`, `005` per legal advice, `006` audio, `008`), and records completion per schema; each manifest deletes as the platform's `arkacademy_purge` role, and the job's own bookkeeping and this context's rows are written in the scope of the deleted child (amended FAM-2026-11-29: not as the owner role, FAM-D18) | FR-FAM-7 and SC-FAM-2 auditable; the application role cannot delete event rows (`001` A1); the owner is held to row-level security too |
| FAM-D17 | The storage is a set of ports (`GateRows`, `HouseholdRows`, `Outbox`, `ConsentRecords`, `PurgeJobs`, `EntitlementRows`, `ReconsentRequests` and a `Database` that begins transactions), and the reference implementation is in memory: a transaction buffers its writes and applies them together at commit, reads see committed rows and their own writes, and row locks follow PostgreSQL's (`FOR SHARE` shared, `FOR UPDATE` exclusive, held to the end of the transaction, a waiting exclusive request ahead of later shared ones). The PostgreSQL adapter (`adapters/pg_family.py`) passes the same tests: `GateRows.read_shared` is `SELECT … FOR SHARE`, `read_exclusive` is `FOR UPDATE`, `write` is the `UPDATE`, the commit order is the transaction commit order (as built, FAM-2026-11-28) | FAM-P1's proof rests on those lock semantics (A2); a reference that has them lets every test run without a server, and the same tests then check the SQL |
| FAM-D19 | The portal is an HTTP adapter over the finished services (`adapters/http_portal*.py`, FastAPI). Every route except the sign-in takes the guardian's `GuardianScope` from a `GuardianAuthenticator` and passes it to the services; no route reads who the guardian is, or which household, from a body, a query or a path. A child id in a path is checked against the scope before any service is called and by the services again, and a child of another household, an unknown child and a child already purged get the same `404 {"error": "not_found"}`. A route returns a child's nickname and interests only where it returns that child's own profile to their guardian (the list, the read, the create and the update); no other response and no log line holds them. Refusals reach a guardian as plain states from a closed set, never as the gate's internal codes (as built, FAM-2026-11-29 b) | PLT-P2 S5 (a portal view takes a `GuardianScope` that this context resolved and renders one child of that guardian). An id read from a body is the classic insecure direct object reference, and a 403 for another household's child would say that the child exists |
| FAM-D20 | Who the guardian is comes from a port, `GuardianAuthenticator` (`options`, `sign_in`, `verify`, `sign_out`): `verify` turns the session cookie of a request into a `GuardianScope` issued afresh from the household as it is now, so a child added or removed takes effect at once and a guardian that the context no longer knows is no guardian. The only implementation is `FakeGuardianAuthenticator`, for tests and for a development server: a development persona is the proof, the session is a signed cookie (HMAC-SHA-256) whose key is drawn from the operating system when the object is made, so that no key is in the repository and a session of one run means nothing to the next; it declares itself `development_only` and a production profile refuses it. The real method and vendor are the owner's (FAM-Q9) (as built) | FAM-D5 and FAM-Q3 leave the vendor open. Rejected: a development key in the code (a secret in the repository), and an id in a header that the caller chooses (the caller would say who they are) |
| FAM-D21 | The guards are pure ASGI middleware, so that no route can forget one. A state-changing request (`POST`, `PUT`, `PATCH`, `DELETE` under `/api/`) must come from this site (an `Origin` on the list of allowed origins, or in development the origin the request itself came to, and no `Sec-Fetch-Site` that says otherwise), must carry JSON when it carries a body, and must carry the CSRF token twice, in the cookie and in `X-CSRF-Token`, equal and equal to the HMAC of this session's cookie under a key drawn at start (a double-submit token bound to the session). The cookies are `__Host-` prefixed, `Secure`, `HttpOnly` and `SameSite=Strict`, and the token reaches the page in the JSON of the sign-in and of `/api/me`, never through script access to a cookie. A body is at most 8 KiB and is refused before a route reads it. Every response carries `Content-Security-Policy` (no inline script, `connect-src 'self'`), `Permissions-Policy: microphone=(), camera=(), geolocation=()`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store` (the hashed assets are the one exception). Every error is `{"error": code}` with at most a `detail` from a closed set and never echoes what was sent. The one log line of a request is its method, route template, status and milliseconds: a path holds a child's id, so a server runs with no access log of its own. The key is drawn at start, so a deployment runs one process until the platform provides it (as built) | SameSite alone leaves old browsers and sibling subdomains; a token in a cookie that script can read can be read by an injected script, while an `HttpOnly` cookie cannot and the policy forbids one; constitution I and VIII (no child data in logs) |
| FAM-D22 | Every text a guardian must read to consent (the AI notice, the consent introduction and the text of each scope, the child's assent, what is kept, the withdrawal and the deletion information, the safety notice) is one entry of `PortalTextCatalog`, in Korean and English, and carries `draft=True` until the owner replaces the words and says otherwise. The API passes the flag on, every screen marks a draft, and the AI notice's version is the hash of its words in both languages (with `draft` in its name while it is one), so that a guardian who read an older wording is asked to read the current one (`ai-notice-not-shown`). The portal states no claim about a processor and shows no retention (the registry has no such field yet): it shows the rows of the processor registry as they are (FAM-D11). A production profile refuses to start while any text is a draft, with the development authenticator, or without named `https` origins; a profile that is not named `development` or `test` is production (unknown means strict); a development or test profile starts and logs how many things it would be refused for (as built) | The words are the owner's and counsel's (FAM-Q3, FAM-Q6) and the disclosure shown to guardians is the owner's to change (AGENTS.md); a draft must not reach a real family unmarked, and a configuration check is the one control that cannot be forgotten. The web client's own message catalog holds screen furniture and no consent wording |
| FAM-D23 | The portal calls the family services as they are (`HouseholdService`, `ConsentService`, `SafetyAckService`). The three things its screens need that no service offers are Protocols in `http_portal_services.py`: `GateView.state_of` (a guardian's read of one child's gate: consent, scopes, the day's limit and minutes, whether a lesson holds the lease, the safety blocks), `DailyLimits.set_daily_limit` (the gate has the `SetDailyLimit` command and no use case issues it) and `LessonStarter.start` (`001`'s start of a lesson, which acquires the gate in its own co-transaction; stopping one is `LessonCloser.end_session` with the reason `GuardianStopped`, `001` FR-TUT-12). `GuardianGateAccess` implements the first two over the public parts of the context (`GateService.apply`, `GateRows.peek`, `Database.begin` in the child's scope once the guardian's cover of the child is checked): it is what a `family.application` service would hold, and moves there when the context's owner wants it (reported). `001` implements the third; the tests and the development server use a scripted stub (as built) | A route may not reach the storage itself, and this change does not edit the application or domain code of the context |
| FAM-D24 | The screens are a second entry of the talk screen's Vite package (`web/portal.html`, `web/src/portal/`): React and plain CSS, no UI framework. The routes are hash routes (a path with a child's id never reaches a server); the state is in memory (no storage, no cache, no script access to a cookie); the page speaks to its own origin only (`fetch` in one module, relative addresses); Korean first and English second from one typed message catalog with no string in a component; the legal texts come from the API and every one that the API says is a draft is marked; phone first (one column, touch targets of 44 px, inputs of 16 px) and accessible (landmarks, labelled fields, a live region for results, focus moved to the heading of each screen). The progress screen shows what `GuardianReportView` holds and nothing else: words met, recalled and mastered with their days, lessons, minutes; no score, comparison, feeling or streak (LRN-I4, FR-LRN-6). The page never mentions the camera or the microphone (`010-vision` VIS-D1) (as built) | The same toolchain, i18n approach and licence check as the talk screen (the constitution names React and TypeScript for the parent portal); a UI framework would add dependencies for no screen that needs one (constitution IX) |
| FAM-D25 | A child profile is created and updated from a closed body (nickname, age band, interests; any other field, a birth date, surname, school or photo included, is refused), strictly typed. A nickname is at most 40 characters after normalisation to NFC and trimming, holds no control character, and is refused when it looks like a contact detail: an `@`, a web address or six or more digits. The interests are only those of the configured fixed list, each counted once (FR-FAM-1, FAM-D1; as built) | A nickname is free text, so the minimisation of FAM-D1 can be enforced at the edge only for what the edge can recognise; a guardian who pastes a phone number or an e-mail address into the field is stopped before it is stored |
| FAM-D26 | Deletion is two steps. The first answers a challenge: a token that names the guardian and the child and ends after ten minutes (a keyed hash, no table). The second takes the challenge and the child's nickname as the guardian typed it, compared after NFC normalisation, trimming and case folding, and only then closes the gate (`ConsentService.delete`: `Deleted`, absorbing, FAM-D4). The answer says that the purge takes at most seven days. A child whose deletion was asked for shows no profile and no progress. A confirmation that the challenge no longer fits (another child, another guardian, an expired one) or that names another nickname changes nothing (as built) | Deletion cannot be undone: a typed confirmation is the usual guard against a mistaken tap, and a stateless challenge needs no table |

## How the code realises the spec

```text
src/arkacademy/family/
├── domain/        # child_gate.py (ChildGate: the model of invariants.md as decide, evolve, handle, check_for_commit, replay), household.py (Household, Guardian, ChildProfile)   [built]
├── application/   # gate_service.py (co-transactions, tokens, the one place a gate row changes), consent.py (offer, grant, update, revoke, delete), household_service.py (sign-up, children, ScopeIssuer, GuardianContacts), revocation.py (handler and outbox relay), reconsent.py, purge.py, safety_ack.py, entitlement.py, audit.py (SC-FAM-1), ports.py, refusal.py   [built]
├── adapters/      # locks.py, memory.py (the in-memory reference implementation of the storage ports), pg_family.py and codec.py (the PostgreSQL storage: a synchronous facade over asyncpg, the same ports), migrations/0001_family.sql (the tables and their forced row-level security), and `application/identity.py` holds the roles and scopes   [built]; verification.py (ACL: the pilot's signed-consent records from Ark Academy, later a Korean identity-verification provider, or a US VPC vendor; FAM-D5)   [not built]
└── contracts/     # gate.py (ChildGate, GateToken, GateGrant, GateRefusal, AudioGate, Tx), processors.py (ProcessorEntry, RegistryRow, ProcessorRegistry, purposes, ProcessorGuard), household.py (ScopeIssuer, GuardianContacts, Entitlement), events.py (family.consent, family.deletion, family.safety_ack, PurgeTarget)   [built]
adapters/http_portal*.py   # the parent portal's API: http_portal.py (create_portal_app, the configuration check), _auth.py (GuardianAuthenticator and its fake), _models.py (closed bodies), _routes.py, _security.py (the guards), _services.py (what the portal asks of the services, and the plain states), _texts.py (the legal texts, every one a draft)   [built, FAM-2026-11-29 b]
web/               # parent portal: portal.html and src/portal/ (sign-in, household, child profile, consent, limit, start and stop, safety acknowledgement, deletion, progress)   [built, FAM-2026-11-29 b]
tests/{unit,property,integration,contract}/family/, tests/fixtures/family/world.py (the in-memory world and the fakes), tests/mutants/FAM-*/
```

| FAM-D18 | Every transaction of this context runs as a database role and in a scope. The application's role (`arkacademy_app`) in the scope of one child (`LearnerScope`: `app.child_id`) for everything a child has: the gate with its ledger and log, the consent records, the entitlement, the re-consent request, the purge job and the child's own profile; in the scope of one guardian (`GuardianScope`: `app.guardian_id`) for the household: its row, its guardians, its children's profiles. A guardian acts on one child's gate and records in that child's scope (`GuardianScope.learner`), never in the household's, so a guardian's scope sees no gate row. The roles that work across children only read: `arkacademy_notifier` (households, guardians, children, and of the gate the child id and the consent status, two columns by a column-level grant and no more of it (not the lease, the blocks, the verification reference or the limit), for `contacts_for` and for the nightly re-consent scan's list of children), `arkacademy_purge` (the purge jobs that are due); every write of a nightly job or of the purge is made in the scope of the one child it concerns. A household's members are the guardians named on the household's own row (`households.guardian_ids`), written only by a member, so that no policy reads the table it protects. A transaction with no scope sees no child's row, an id that no child can have makes no scope, and a role outside the context's three is refused. Row-level security is enabled and forced on all of it by `migrations/0001_family.sql`, in the migration that makes the tables because the platform's lint runs after every migration (policies for the application's role only, so the schema owner reads no child's row either), and the outbox, which has no child column and which the platform's relay reads across children, has grants and no policy (FAM-Q8) No role holds TRUNCATE, REFERENCES or TRIGGER on these tables (TRUNCATE ignores row-level security, and the append-only triggers are row triggers), and they are closed to PUBLIC whatever the database's default privileges say (as built, FAM-2026-11-29, FAM-2026-11-29 c) | PLT-P2 S2 and constitution principle I ask for a forced policy tied to the transaction's scope on every child-data table, and the platform's registry of roles (`domain/roles.py`) lets only its cross-child roles have an unscoped policy, and only to read or delete; the gate is read `FOR SHARE` and written `FOR UPDATE` by callers whose scope is the child's, so a lock on another child's row is taken on no row; PostgreSQL refuses a policy that reads its own table, and a membership that any guardian could write for themself would let a stranger into a household |

## Technical context

**Language/runtime**: Python 3.12; TypeScript (React) for the portal · **Storage**: PostgreSQL 16, schema `family` (asyncpg, Apache-2.0, already a dependency) ·
**Testing**: pytest, Hypothesis (gate state machine; multi-writer protocol model), concurrent-transaction integration
tests against PostgreSQL, mutmut (≥ 90 % on `family/domain`) · **Constraints**: no child personal data beyond FAM-D1;
guardian contact details are personal data of the guardian and never reach telemetry

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| FAM-I1 | `child_gate.py` consent commands | every consent state, scopes, epochs | `mu-1`…`mu-3` | verification stub required | — |
| FAM-I2 | `child_gate.py` lease commands | ledgers near the limit, overruns | `mu-1`…`mu-3` | midnight-spanning lesson | — |
| FAM-I3 | `child_gate.py` guards | leases and blocks in every combination | `mu-1`…`mu-3` | concurrent starts | — |
| FAM-P1 | `gate_service.py` tokens, all repositories | gate status, writers with tokens, open lessons | `mu-1`…`mu-3` | revocation races with three writers; purge completeness | SHOULD |
| FAM-P2 | `GateToken.permits`, every outbound adapter, the registry | registries, disclosures, adapters with entries and tokens | `mu-1`…`mu-4` | registry entry change versus old disclosures; recording fake processor; import contract | — |
| *FAM-2026-12-02 (built): the class extension of the five rows above* | | | | | |
| FAM-I1 (e), (f) | `child_gate.py` consent commands, `AcquireLease(kind=class)` | consent histories with and without `group_session`, scope sets drawn freely | `mu-4`…`mu-6` | grant of `core` alone yields no class scope | — |
| FAM-I2 (class pair, S1′) | `child_gate.py` ledger | class ledgers near the class limit, a class lease on an uncaptured day | `mu-4`, `mu-5` | a 45-minute class spans the lesson limit untouched | — |
| FAM-I3 (kind) | `child_gate.py` guards | leases of both kinds with and without blocks | `mu-4`, `mu-5` | concurrent lesson start and class join: one lease | — |
| FAM-P1 (a′, b′, S1, S4) | `gate_service.py` `check_for_class`, `ClassParticipation.remove`, `011`'s store | class writers with tokens, multi-child rows, revocations | `mu-4`…`mu-6` | revocation racing class writes; the class goes on | SHOULD (extend the model) |
| FAM-P2 (S6) | `ProcessorGuard`, `permits_all`, `class-*` purposes | shared-device tracks with rosters of mixed consent | `mu-5`…`mu-7` | recording fake processor receives nothing for a mixed track | — |

## Constitution check

- [x] Consent before data under the family's jurisdiction (PIPA for the pilot), cut-off after revocation, minimization, transfers only to disclosed processors (FAM-P2), the AI notice (I)
- [x] Context created on the owner's request of 2026-11-27; the one transaction exception is a labelled decision (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] No model in this context (IV)
- [x] Leases make resume device-independent (V)
- [x] Golden scenarios GS-CONSENT, GS-SAFE-01, GS-RES-07 (VI)
- [x] No new modality (VII; the `vision` scope exists for the gate, unused in the pilot); guardian and child data out of telemetry (VIII); no new infrastructure (IX)
- [x] Disclosures state what is actually done with the data; no payment data held (X)

## As built and measurements (newest first)

- **2026-12-02** (FAM-2026-12-02 b), the class extension (T100 to T108; FAM-D27 to FAM-D33), tests first: unit `tests/unit/family` 941 (new:
  `test_class_gate.py` 31, `test_operator.py` 9, the class routes and audits), property `tests/property/family` 49 (new: `test_class_cutoff.py`
  8, `test_class_disclosure.py` 6, `class_protocol.py`; the ledger, consent and start-gate suites extended: J states with the class pair, kinds and
  `group_session`, class traces), integration `tests/integration/family` 231 on memory and PostgreSQL (new: `test_class_gate.py` 23,
  `test_postgres_class_columns.py` 14), contract 15, the voice room audio against the real class audio gate (`tests/integration/voice/
  test_room_audio_real_gate.py`, 6, VOX-I3 on PostgreSQL), vitest 719 (talk screen included; portal 328) and the 63 browser tests; the 29
  curated mutants of the five invariants all KILLED (13 new; `FAM-I2/mu-1`, `FAM-P1/mu-2`, `FAM-I3/mu-1`, `mu-2` regenerated, their context
  had moved), the 13 new ones each by the property suites alone; mutmut `family`: domain 859 of 863 (99.5 %), application 1232 of 1240
  (99.4 %), `shared` domain 98.3 %; the 255-mutant sweep of the forced row-level security still catches every mutant (257 tests);
  mypy findings of `family` 15 → 9, none added; no secret, no real child data. Found by the evidence: a lesson limit not captured on a day that
  only a class had made, a class track a lesson's purpose would have let through, a stale non-Python file in the mutation working copy. Not
  built: see "As built: FAM-2026-12-02" above.

- **2026-11-29** (FAM-2026-11-29 b), the parent portal (T036a to T036c; `002` T041; FAM-D19 to FAM-D26): `adapters/http_portal.py`
  (`create_portal_app` and the configuration check), `http_portal_auth.py` (`GuardianAuthenticator` and `FakeGuardianAuthenticator`: a
  development persona is the proof, a signed cookie whose key is drawn at construction), `http_portal_models.py` (closed, strict bodies and
  the nickname rules), `http_portal_routes.py` (20 routes under `/api/` and `/healthz`: the sign-in and its options, `/me`, the legal texts,
  children (list, create, read, update), consent (offer, grant, update, revoke), the daily limit, lesson start and stop, the safety
  acknowledgement, deletion in two steps, the progress), `http_portal_security.py` (the guards as pure ASGI middleware: headers, origin,
  fetch metadata, content type, double-submit token bound to the session, body limit, counts-only access log), `http_portal_services.py`
  (the three Protocols that the services lack, `GuardianGateAccess`, and the plain states), `http_portal_texts.py` (the one catalog of
  legal texts, each a draft); the screens in `web/portal.html` and `web/src/portal/` (`api/` the client and its decoders, `logic/` the
  pure rules, `ui/` the screens, `i18n/messages.ts` the catalog, `portal.css`), built with the talk screen by one `vite build`
  (`vite.config.ts` names both pages); `tests/e2e/portal_server.py` serves the built portal with synthetic data for trying it by hand
  (`python -m tests.e2e.portal_server --static web/dist --port 8098`). Tests, written for the specification before the code and run
  against it: unit 479 (`tests/unit/family/test_portal_*.py`: the guards 58, the routes 211, the configuration 54, the services and the
  deletion challenge 62, isolation 55 (every route that the application has, read from the application itself, with another household's
  child; a Hypothesis search over bodies for an answer that differs from an unknown child's; canaries in every response and every log
  line), the authenticator 25, the texts 14), integration 44 (`tests/integration/family/test_portal_flows.py`: the whole story of a
  family, a revocation and a deletion with their outbox messages, the gate under two devices at once, and isolation by every route, on
  the in-memory reference and on a real PostgreSQL 16 as a login that is no superuser: 43 run, one is the PostgreSQL-only check of the
  role), end to end 38 (`tests/e2e/test_portal.py`: headless Chromium on a 390 x 844 screen, a synthetic guardian in Korean and another
  in English, the whole story against the real portal, the headers as the browser got them, the cookies, a forged request, an inline
  script and a foreign connection refused by the policy, no horizontal scroll, every control at least 44 px, every field labelled, only
  counts in the log; about 10 s with the build), vitest 311 in 25 files (`web/tests/portal/`: the route, consent, lesson, limit, deletion
  and progress logic, the decoders, the client, the catalogs, the stylesheet's contrast and touch rules, the hygiene scan of the sources,
  every screen over a fake server). The portal's Python tests skip under a mutmut run (`SKIP_IN_MUTATION_RUNS`): they are adapter
  tests, no application or domain module was added, and those have their own evidence. Hand-made mutants, run in a scratch copy of the
  tree and never in the working one: 99 of the web logic and screens, all killed on the final code (83 of the first 90 were killed at the
  first run; the 7 that survived were a tie in the nearest limit, three decoder guards, the challenge that the deletion screen sends, the
  notice that the safety screen confirms and the skip link's default, and each got a test, one being an equivalent mutant that was
  replaced by another; 9 were added with the later behaviour of the screens: the loader's inputs, the result's live region, the way home
  from a page that is not found, the order of the texts and the account, an empty list of interests); and 64 of the guards, the routes,
  the models, the configuration and the services, all killed (the first run left five: two were redundant guards of the origin check, so
  the code was simplified and the two mutants have nothing left to change; one was the token that the cookie did not carry, and a test now
  plants a cookie and a header that differ; two were hidden by the layer below, as a nickname of 41 characters is refused by the family's
  own `Nickname` too and a revoked gate holds no scopes, and each rule of the portal's own has a test that does not lean on that layer).
  Gates run on the last tree: the portal's tests and the camera tripwire that scans `web/` (586 passed, 1 skipped), `lint-imports` (5
  kept, 0 broken), `npm run check` (every vitest file of the package, 48 files and 698 tests, and the licences), `npm run build`, `npm ci`
  on a copy of the package files (they are unchanged), `check_invariants.py` and its `--code --only FAM`. Not built: the real
  authentication (FAM-Q9) and guardian verification (FAM-Q6), the final consent wording and the retention column (counsel, FAM-Q3; the
  registry has no such field), any notification (T043), `001`'s `LessonStarter` and the tablet's link to a lesson (FAM-Q10), a production
  entry point (it would need those), and a CSRF key shared by several processes (one process, or the platform's secrets). The voice
  gateway's static handler serves whatever is in the build directory, so a build directory that holds both pages gives it `portal.html`
  too, without the portal's policy: a deployment gives each server its own page and the assets.

- **2026-11-29** (FAM-2026-11-29 c), the evidence of forced row-level security completed (T047, FAM-D18): the probes of `test_postgres_rls.py` were
  tried on the mutants that the migration's own text offers (`tests/integration/family/rls_sweep.py` makes them: every statement after the
  marker dropped, a policy opened, swapped or widened, a privilege added or removed, PUBLIC added: 255; a mutant that no probe could notice is
  not made, and the rule that says so is written where it applies), and the first draft of the generator left 57 that nothing explained:
  42 grants of `TRUNCATE`, `REFERENCES` or `TRIGGER` (the privilege probe knew four), the outbox's sequence, `REVOKE ... FROM PUBLIC` where the
  database's defaults open new tables, 10 policies that read `current_setting` without `missing_ok`, the household policy without its guard
  against a reset setting, the child's own-profile policy widened to every command, and the child's delete policy made PUBLIC's. All were
  gaps in the probes (the migration behaved as FAM-D18 says); each was written as a failing mutant first and then closed: ten probes now
  (new: a session that never served a scope, which also runs updates and deletes; a setting that was reset, with a household whose member
  list holds an empty id; membership, a guardian taken out of the member list seeing nothing at once), the privilege probe compares every
  table privilege (seven), the schema, the sequence and every column grant with a written contract, the write probe adds the child's own
  profile, the owner probe writes, and `guarded` reports a probe that raises instead of stopping the rest. `test_postgres_rls_sweep.py`
  runs one mutant of each kind by default (20, about 10 s) and `FAMILY_RLS_SWEEP=all` all 255 (two to four minutes, by the load of the machine): all caught;
  `test_postgres_rls.py` has 21 hand-written mutants (9 new) and two tests of the migration under `ALTER DEFAULT PRIVILEGES ... GRANT ALL ON
  TABLES TO PUBLIC`. One tightening: the notifier reads `child_id` and `consent` of a gate by a column-level grant and no more of it (T049
  would narrow its read of `children` too). `tests/mutants/FAM-P2/mu-3.patch` no longer applied (`contracts/processors.py` had lost its
  trailing blank line; a gate run would have reported it BROKEN) and was made again: the 16 curated mutants are KILLED, and every patch under
  `tests/mutants` applies. No application or domain code changed, so the mutation scores of FAM-2026-11-29 stand. The family suite today:
  unit 871 (476 of them the portal's), property 34, integration 192 (44 the portal's; one skipped), contract 11, all passing (the integration
  suite takes about 100 s on a loaded machine); the cross-context suites that run on this migration (`tests/integration/cross`, `progress`,
  `safety`, `vision`, `platform`) pass too (449), and every context's real migrations pass the platform's lint with no exemption at all.
  `ruff` on `tests/integration/family`: 21 findings, from 30 at the commit (the gate's record is 27).

- **2026-11-29** (FAM-2026-11-29), forced row-level security on the child-data tables (T047, FAM-D18): `adapters/migrations/0001_family.sql`
  (amended in place, it had been applied to no database but throwaway ones; enabled and forced on `households`, `guardians`, `children`, `child_gate`, `gate_ledger`, `gate_log`, `consent_records`,
  `entitlements`, `reconsent_requests`, `purge_jobs` and `purge_done`; 19 policies, each for a named role; grants to the platform's
  `arkacademy_app`, `arkacademy_purge` and `arkacademy_notifier`, and no role created, altered or granted to another);
  `application/identity.py` (the three roles, `learner_scope`, `sign_in_scope`); `Database.begin(lock_timeout_s, *, scope, role)`; the
  reads that had no transaction take one (`ConsentRecords.of_child`, `PurgeJobs.get` and `all`, `EntitlementRows.get`,
  `ReconsentRequests.get`; `ReconsentRequests.all` is gone), `HouseholdRows.has_child` and `remove_child`, `GateRows.consent_of`;
  `PgTx` takes `SET LOCAL ROLE` and then `set_config('app.child_id' or 'app.guardian_id', …, true)` from the scope object;
  `PgHouseholds.put` updates in place and deletes only what went; `PgStorage(dsn, owner_dsn=…)` (the application's login, no superuser;
  the owner's only to empty a test database). The platform migrator applies the migration with the lint and no exemption at all (a test with `exemptions={}`), and the
  ten entries of its known-gap list (`rls.py`) report `stale-exemption` when it has them: they can go. Tests: 554 in the family suite (unit 395,
  property 34, integration 113, contract 12), all passing, in about 55 s; the PostgreSQL variants of the integration suite now run as a
  login that is a member of the platform's roles and is neither a superuser nor `BYPASSRLS`. New: `tests/unit/family/test_identity.py` (25: the
  scope and the role of every transaction of every use case, which the in-memory database records),
  `tests/integration/family/test_postgres_rls.py` (18: seven probes of the schema (the lint, what each scope sees, what each may write,
  the lock modes of the gate, the grants by role, the cross-child roles, the owner under `FORCE`), the migration applied again and with
  no exemption, and twelve mutants of the migration, each caught by at least one probe) and `test_rls_services.py` (16: siblings, two
  households, a scope that claims a stranger's child, the notifier, the nightly scan and the purge, a login that may only be the
  application, a scope that is local to its transaction); two tests of the household repositories (a household put with fewer members;
  `remove_child`). Nine mutants of the PostgreSQL adapter made by hand (no `SET ROLE`, no scope, the scope's names swapped, a scope set for the
  session, a role that is not checked, `has_child` always true, `consent_of` always granted, a `put` that deletes nothing) are all caught by these tests; two of them
  first survived, and the probe of a transaction-local scope and the household test were written for them. Defects found by building (no invariant weakened): PostgreSQL refuses a policy that reads its own table, so a
  household's members are named on its row; the notifier's `contacts_for` read the whole gate (ledger and log) with `peek`, which only
  the real role showed (`GateRows.consent_of`); `PgHouseholds.put` deleted every guardian and child of the household and wrote them again,
  which removes what makes the household visible to its guardian; the re-consent scan was one transaction over every child and is one
  per child now (a run that stops half way keeps what it did); reads outside a transaction had no scope; `role=""` fell back to the
  default role; a test that leaked a connection hung the run, so `PgDatabase.close` cuts the pool after ten seconds. The first draft of the migration was written before its
  probes, not after a failing one: the twelve mutants are the failing runs. Mutation: `tools/run_mutmut.py family`: domain 633 of 633
  detected (100 %), application 1014 of 1014 (100 %), against 90 % and 80 % (the first run left one survivor in the new
  `ReconsentService._renew`: a stale request was withdrawn from the row of `None`, and the test read the answer and not the table; it reads
  the table now); `tools/run_mutants.py`: the 16 curated mutants are all KILLED on the real root. Not built: the roles of the relay and of the
  audits (FAM-Q8), the audit readers (T090).

- **2026-11-28** (FAM-2026-11-28), the gate, the consent flow and their evidence, over in-memory and PostgreSQL storage:
  `family/domain/child_gate.py` (`ChildGate`, a pure state machine: `decide`, `evolve`, `handle`, `check_for_commit`, `replay`)
  and `household.py`; `family/contracts/` (the gate port, `GateToken`, the processor entry, registry and `ProcessorGuard`,
  `ScopeIssuer`, `GuardianContacts`, `Entitlement`, `PurgeTarget`, the `family.*` topics); `family/application/` (`GateService`,
  `ConsentService`, `HouseholdService`, `RevocationHandler` with `OutboxRelay`, `ReconsentService`, `PurgeService`,
  `SafetyAckService`, `EntitlementService`, the audits of SC-FAM-1, SC-FAM-2 and the registry); `family/adapters/` (the row locks
  and the in-memory storage, the PostgreSQL storage over asyncpg with its codecs, the migration). 492 tests, 491 pass and one is an expected failure, in about 30 s (the whole repository: 3754 passed, 1 skipped, 1 xfailed in 92 s):
  unit 368, property 34, integration 78, contract 12. Of the integration tests, 45 run twice, on the in-memory reference and
  on a throwaway PostgreSQL 16 through `tests/pg.py` (`make_world`), and the PostgreSQL storage, schema and co-transaction tests run
  on the server only; those 33 skip where PostgreSQL 16 is not installed and in mutation runs. The expected failure is the scan that
  finds `010-vision`'s partner client taking a frame without a token (FAM-P2 S3).
  The property tests (`tests/property/family`) draw states that satisfy J and nothing else (a legal consent history with
  everything else arbitrary for FAM-I1; ledgers and leases that satisfy S1, near the limit and on the edge of three minutes for
  FAM-I2; any gate for FAM-I3, plus near-miss starts that break exactly one guard), commands chosen with the state in mind
  (accepted ones, one-guard faults, anything), oracles written from the spec's text that restate every guard in both
  directions, and for FAM-P1 and FAM-P2 a protocol model over the real gate service with writers, guardian changes, the relay,
  adapters and recording processors, where a lock that would wait reports "blocked" so that every interleaving is explored.
  `tools/run_mutants.py`: the 16 curated mutants (FAM-I1 3, FAM-I2 3, FAM-I3 3, FAM-P1 3, FAM-P2 4) are all KILLED by their own invariant's tests on the real root. `tools/run_mutmut.py family`: domain 633 of 633 mutants detected (100 %), application 951 of 953 (99.8 %), against 90 % and 80 %; the two survivors, in the new
  `audit_registry` (a `continue` that could be a `break`, a `+=` that could be `=`), got tests that kill them (checked by applying
  each mutation by hand: the run itself was not repeated). The first run, before the application services were thoroughly
  tested, left 11 survivors of 1498 (99.3 %). Defects found by building and amended in the spec
  (no invariant weakened): FAM-I2's P is not inductive (a Hypothesis search over P-only states found a lease of 601 s on an
  uncaptured day, then `SetDailyLimit(600)`), so S1 joins J; a limit changed before the day's first lesson applied the same
  day, against FR-FAM-5 (FAM-D6 amended); `001`'s `check_for_commit` lacks the consent epoch the lesson started under; FAM-I3
  (c) and FAM-I1's proof did not name the purge and the closing of an open lesson; a stale `family.consent` message must not end a
  lesson that began after it (FAM-D14). Found by the tests in the build itself: `FAM-P1/mu-2` (the epoch comparison dropped from `check_for_commit`) survived the first
  protocol tests, because a lesson that started under an older consent epoch than the gate's was too rare in the generated
  states, so `pt-step` gained a dedicated test and a generator of such leases; the first `FAM-I1/mu-3` run was killed only by the
  trace until a test varied the grant's guards one at a time; the PostgreSQL `child_gate` constraints refused a `granted` gate
  without `core` in a test that tried to create one, which is the constraint doing its job; the mutation survivors were
  boundaries nobody checked (a set equal to its bound, a write at the sequence of a change), a `continue` that could be a
  `break` in four loops, a refusal that no test provoked (a duplicate guardian), the fields of an update's consent record and
  the transaction of the token of an unknown child (equality ignores it). Not built: the real guardian-verification adapter and the Korean consent and AI-notice texts
  (FAM-Q6, FAM-Q3), the portal screens and guardians' authentication, the notification channels, the nightly job's readers of
  commit times, the TLA+ model of FAM-P1 (SHOULD; `formal/` is `009-platform`'s), the `.importlinter` contract of FAM-P2 S3 (a
  test scans for it and finds `010-vision`'s client), and the swaps of the other contexts' stand-ins (table in
  contracts/gate-port.md).

## As built: FAM-2026-12-02 (the class extension)

Where the class extension landed (task ids in tasks.md, T100 to T108 done and T109 the owner's; the decisions are FAM-D27 to FAM-D33 in spec.md):

- `domain/child_gate.py`: `GROUP_SESSION` in the scope set; `LeaseKind` and `Lease.kind`; `LedgerDay` with the class pair; `SetClassLimit` and
  `ClassLimitSet`; `AcquireLease(kind=class)`; `check_for_class`; `check_for_commit` refuses a class lease (T100, T101).
- `contracts/gate.py`, `processors.py`, `classes.py` (new): `acquire_class_lease`, `check_for_class`, `MultiChildGate`, `MultiAudioGate`,
  `GateToken.permits_all`, `permits_all`, `ProcessorGuard.call_all`, the `class-*` purposes of FAM-D15, `ClassParticipation`,
  `ClassRosterGate`, `ClassEligibility`, `RosterRow` (T102).
- `application/gate_service.py`: the class lease and gate, `class_tokens`, `holder_tokens`, `holders_gate`, `eligibility`; `application/ports.py`:
  `ChangesScope`; `application/revocation.py`: the class branch (T102, T103).
- `application/operator.py` (new): the operator port and its fake, `operator_may`; `Database.begin` of both implementations refuses an operator's
  or a class's scope (T106).
- `application/consent.py`: `ConsentPolicy.group_session_offered`; `application/audit.py`: `audit_class_cutoff`, `audit_class_entries` (T108).
- `adapters/migrations/0002_family_group.sql`, `pg_family.py`, `codec.py`, `memory.py`: the lease kind, the class limit setting, the ledger's class
  pair, the `group_session` scope value, `ClassLimitSet`; forced row-level security unchanged and re-probed (T107).
- the portal: `http_portal_services.py` (`ChildState`'s class fields, `set_class_limit`, two plain states), `http_portal_routes.py` (the `group` object,
  `PUT /children/{id}/class-limit`, the class limit's range in `/me`), `http_portal_texts.py` (three marked drafts), `http_portal.py` (the offered
  scopes); `web/src/portal/` (the scope with its notice and note, the group panel, the class limit, the chip) (T104, T105).
- `shared/scope.py`, `shared/ids.py`: `OperatorScope`, `ClassScope`, `require_child_scope`, `ClassId`, `OperatorId` (the shared kernel is
  `009-platform`'s: done here first and reported, T106).

Not built (owner-only or another context's): any real class, the registry entries for the class purposes and the disclosure (FAM-Q12), the final
words of the three texts (FAM-Q13), the operator directory and sign-in (FAM-Q14), `011`'s implementation of `ClassParticipation`, the nightly job's
reader of the class store (T090), the TLA+ model of FAM-P1 for classes (SHOULD).

Constitution check for this amendment: I (consent per child, the classmate notice and the processor disclosure are drafts and the
owner's, FAM-Q12 to FAM-Q14), II (this entry, same commit as the tasks), III (the five invariants extended with proofs and evidence),
IV (no model in this context), VII (a class is a deployment mode that enters a real class only after `007`'s benchmark and `008`'s
experiment; nothing here opens one), VIII (no child data in the new routes' logs, FAM-D21's rule), X (nothing is claimed about a
processor that the registry does not hold).

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| Two aggregates written in one transaction (FAM-D3) | Linearizable consent, safety and lease checks | Eventual consistency lets a revoked or blocked child start or continue a lesson in the window (FAM-P1, SAF-P1 CTIs) |
