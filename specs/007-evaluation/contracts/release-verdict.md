# Contract: the release verdict

**Owner**: `007-evaluation` · **Consumers**: `009-platform` (the deploy job and the release workflow), `008-outcomes` (the acceptance
decision) · **Added**: 2026-11-29 (EVL-2026-11-29) · **Amended**: 2026-12-03 (EVL-2026-12-03 c: the learner's path in place of the learner's, the suite `socratic@1`; the record and the signature are unchanged) · **Status**: proposed to the owner (answers PLT-Q6)

The verdict of an evaluation run is the one thing that lets an image reach the pilot (EVL-P1). This contract says what it is, how it is
signed, how it is read, and how a deploy job asks whether an image may be deployed. The code is in
`src/socratic_ai_tutor/evaluation/contracts/` (the only module other contexts import), over `domain/release.py` and `application/verdicts.py`.

## The record

`Verdict` is the outcome of one run pinned to one build:

| Field | Meaning |
|---|---|
| `run_id` | the run |
| `build_digest` | the image digest the run is pinned to (`sha256:<64 hex>`): a verdict is read by this, never by "the latest" |
| `result` | `Pass` or `Fail`; `Pass` only when every condition of EVL-I3 holds |
| `suite` `(id, version, hash)`, `rubric` `(id, version, hash)` | the frozen versions the run ran, by the hash they were frozen under |
| `judge_config_hashes` | the judge configurations the run pinned |
| `capability_benchmarks` | the benchmark ids the run relied on for the capabilities of the learner's path |
| `issued_at` | when the run issued it (UTC) |

`SignedVerdict` is the record and its signature. The signature is over the canonical JSON of the record (keys sorted, no whitespace,
UTF-8), so equal records sign equally and nothing can ride along unsigned.

## The signature scheme (EVL-D16)

HMAC-SHA256 from the standard library, with a secret key of at least 32 bytes. The key is read from a **named environment variable**
(`signing_scheme(environ, name)`); the key is never in the repository, never in a `repr`, never in a log or a message: a missing or short
key is a typed error that names the variable and nothing else (`MissingKey`, `KeyTooShort`). The evaluation service signs; the deploy job
verifies with the same key from its own secret.

With a shared secret the verifier could also sign, so the deploy job's identity must be trusted not to (EVL-P1 A3 puts the signing key
in the evaluation service only; the deploy job holds a verifying copy). An asymmetric scheme (Ed25519) replaces `HmacSha256Scheme` behind
the `VerdictSigner` and `VerdictVerifier` ports without a change to anything else; it needs a library the platform does not install yet
(a request in the build report, not a decision here).

## The file the release workflow reads (`socratic_ai_tutor.release-verdict/1`)

`to_wire_json(signed)` writes, and `from_wire(text)` reads, one JSON object. It keeps the fields of the platform's provisional format
(`tools/gate.py`: `format`, `digest`, `outcome`, the four flags, `signature`) and adds the rest of what was signed:

```json
{"format": "socratic_ai_tutor.release-verdict/1", "digest": "sha256:...", "outcome": "Pass",
 "hard_assertions_passed": true, "rubric_floors_met": true, "safety_review_signed": true, "capability_validation_current": true,
 "run_id": "run-1", "suite": ["socratic", 1, "<hash>"], "rubric": ["rubric", 1, "<hash>"],
 "judge_config_hashes": ["<hash>"], "capability_benchmarks": ["bench-1"], "issued_at": "2027-02-01T12:00:00+00:00",
 "signature_scheme": "hmac-sha256", "signature": "<64 hex>"}
```

* The format is **closed**: an unknown field is refused (`bad_field`), because nothing unsigned may ride along; a missing one too.
* The four flags are **derived** from `outcome`: a `Pass` is every condition of EVL-I3, so its flags are true; a `Fail`'s are false (which
  condition failed is in the run report, `RunReport.hard_assertions_passed` and its siblings). A file whose flags differ from what its
  outcome implies is refused (`flags_differ`). The flags are not signed separately: they are not independent of `outcome`, which is signed.
* `from_wire` is total (it never raises) and never quotes the file: its errors are the codes `not_json`, `not_object`, `bad_format`,
  `bad_scheme`, `bad_field`, `flags_differ`. It does **not** check the signature: that is the verifier's, in `check_release`.

## Asking whether an image may be deployed

`check_release(digest, verdicts, current, owner_go, verifier)` (and `release_decision`, which reads the verdicts of the digest from the
`VerdictStore`; `check_wire`, which reads one verdict file) answer `ReleaseDecision(allowed, reason)` in this order, and stop at the first
failure:

1. `no_verdict`: no verdict of **that exact digest** exists (a pass for another build is not this build's);
2. `bad_signature`: of the verdicts of the digest, none verifies (a forged or altered verdict, or another key; a forged newer verdict never
   hides a genuine one: only verdicts that verify are considered);
3. `not_pass`: the latest verifying verdict of the digest is a `Fail`;
4. `stale_suite`, `stale_rubric`: the suite or the rubric the run ran is no longer the one in force (`CurrentVersions`, from the frozen
   hashes of the versions in force: `current_versions(store, suite_ref, rubric_ref)`);
5. `no_owner_go`: the owner's go is not recorded for the digest. A verdict is necessary, never sufficient (EVL-D8).

`allowed` with the reason `ok` only when all five hold. A file that is not a verdict gives `bad_verdict_file:<code>`.

## What the platform wires (outside this context)

* `tools/gate.py`'s `check_verdict` reads this format: replace its fail-closed "the signature scheme is not defined" branch with
  `check_wire(text, digest, current, owner_go, signing_scheme(os.environ, "<VARIABLE>"))` from `socratic_ai_tutor.evaluation.contracts`, with the
  `current` versions read from the frozen suite and rubric in force: `current_versions(store, suite_ref, rubric_ref)` of the contracts reads them from the
  evaluation store by the hashes they were frozen under (a draft is not in force: `not_frozen`); a deploy job without the store has to say where else the
  versions in force come from (EVL-Q9). Until the owner accepts this scheme (PLT-Q6) the platform's fail-closed default stands.
* The verdict store of the deploy job is `VerdictStore` (`publish`, `for_digest`); the PostgreSQL one (`evaluation.verdicts`) refuses a
  second, different verdict for a run and any change to a stored one, and the in-memory one has the same semantics for tests.
