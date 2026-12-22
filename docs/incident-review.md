# Review a known regression

Run `python -IB -m ozagia.incident_review_cli --root /path/to/sdk --project ozma-sdk --calibrate`
from the installed Ozagia environment. Replace `--calibrate` with `--range BASE..HEAD`
for a candidate. Use `--project ozagia` against the Ozagia repository. Run alongside
`ozagia-review`; this narrow check cannot clear a whole diff. It checks the named invariant
on both commits even if a different file changed. It never imports the target.

The command emits `ozma.incident-review/1` JSON. Exit 0 means the recognized repair pattern
is present, 1 a known defect, 2 insufficient evidence or command failure. A hold can carry
a diagnostic location. Unknown, deleted, oversized and unparseable source cannot pass.
The blob digest is SHA-256 of the source bytes; line numbers are one-based. Structural
checks cannot prove runtime behavior. In particular, still run minimum and signing-enabled
Python, and deferred-import tests. No packet grants approval or changes dispatch.

## Design decisions and comparison

* [The New Stack's incident rubric](https://thenewstack.io/ai-code-review-rubric-2/)
  scores review evidence independently of defects. Score 2 requires a source witness,
  1 is assertion only, 0 unchecked. The CLI emits 0 or 2; both 0 and 1 require a hold.
* [Google SRE postmortems](https://sre.google/sre-book/postmortem-culture/) preserve
  incidents and action items. Here a preventive action becomes a versioned question,
  explicit condition and pinned failing and repaired commits. Add a rule and detector
  in `core/incident_review.py` through normal review; never execute code from incident text.
* [Semgrep's rule tests](https://semgrep.dev/docs/writing-rules/testing-rules) distinguish
  missed defects from false alarms. Calibration requires both historical outcomes;
  a detector that always blocks fails. Add near misses and incomplete inputs too.
* [GitHub SARIF](https://docs.github.com/en/code-security/code-scanning/integrating-with-code-scanning/sarif-support-for-code-scanning)
  uses fingerprints to track recurring findings. Our project/rule/path fingerprint
  groups observations across edits. It is never an evidence or authorization key.
* [Gerrit labels](https://gerrit-review.googlesource.com/Documentation/config-labels.html)
  allow conditional vote copying. Here every changed range or criterion needs fresh
  replay. OzmaDelta records evidence separately from any vote.

## Integration boundary

The trusted host selects the repository, authenticated identities, expected commit IDs,
review policy and reviewed criterion. `IncidentReviews` in `ozma_sdk.ozma_delta` takes
`Changes`, policy ID, project and a host `replay(project, base, head)` callback. The
callback must independently reconstruct the packet from the pinned repository, never
echo submitted JSON. Call `record(reviewer, author, packet, base=..., head=..., criterion=...)`.
It rechecks policy and access inside the write transaction. Identical retries return
the same point. A changed observation for the same subject is refused. The returned
ID and point locate the original evidence through `Changes.read(..., point=...)`.
Trust the pinned observation only, never a later proposed edit. Restrict generic resource
creation through host admission. The host must establish authorship and prevent aliases.

Coverage is deliberately limited to two historical defects. Authorization, concurrency,
architecture and aggregate resource budgets need their own incident-specific detectors.
## Local events

Pipe trusted local test-runner notifications to `python -IB -m ozagia.incident_review_cli
--root /path/to/sdk --project ozma-sdk --events`. One JSON object per line, for example:

```json
{"id":"build:1","project":"ozma-sdk","exit":1,"head":"b8502b415cd5081ec548b8209c84f60227849dab","signal":"test_delta_evolution.Evolution.test_delegation:missing-cryptography"}
```

The process blocks on stdin. Each result is flushed immediately. Exit 0 means the
stream was processed; inspect each `status`. The other supported signal is
`sdk_range:deferred-import-failed` for project `ozagia`. Only use a trusted local
producer with exclusive workspace access. Never pipe network input to repair mode.
For automatic recognition, use `--results` instead of `--events` and send JSON lines
with `id`, `head` and `result` (the `delta_order.run_tests` dictionary containing
`count`, `passed`, `skips`, `errors`, `failures`). Only the exact minimum Python
delegation error with the companion test passing selects the SDK repair. Other
failures produce holds. Successful suites emit `no_failure`. No test output is stored.
Default is preview. `--repair` permits one transaction restoring a reviewed file on
its exact broken commit, with both Git objects available and matching source hashes.
No commands are accepted from events. Unrelated signals, edits or absent evidence
cannot authorize restoration. No staging, commit, dispatch or test rerun is implied.
Verify `restored_pending_tests` independently. On `reconcile_required` inspect the
backup and current bytes before further action. Never retry with a different ID to
work around an ambiguous result. SQLite stores event identities and prior responses
under `.ozagia`; repeated responses describe the original event, not current health.
Root and state STOP/PAUSE markers block handling. This local adapter requires local
state and is separate from the portfolio coordinator.

For the pinned SDK incident, `--repair --verify-restoration` also runs the restored
test in two isolated processes using the reviewed SDK archive. This requires Linux
bubblewrap and the pinned Python 3.11.17 and 3.12.3 installations. The minimum
run must skip only optional signing; both tests must pass with signing available.
The host must provide an exclusive checkout and enforce its resource limits.
The listener checks HEAD, the index, original backup, product bytes and markers
before and after testing. A verifier error leaves the restoration pending. Resend
the same event with both flags to finish the checks without repeating the edit.
`verified_restoration` records the original test results. Every retry checks HEAD.
Cached previews require unchanged source and index. Pending and verified repairs
also require the expected backup and product, even if the retry omits
`--verify-restoration`. Drift stops the retry without replacing later work or
rerunning tests. No result grants authority to integrate.

Generated work checkpoints also emit `failure-reviews.json` from the worklist. Its
digest binds the worklist; discard a mismatched report. A known media tree failure
suggests a comparison against reloaded arguments. Unknown failures remain held.
Neither path changes OutcomeStore or approves, repeats or publishes an effect.

### Signed local subscriptions

Use `--signed-events --subscription POLICY --sdk SDK_REPO` instead of `--events`
to consume one signed OzmaDelta envelope per line. The SDK repository must
contain the pinned `e0c3c40b` verifier. Ozagia checks the archive digest before
running `failure_notification` in an isolated process. A rejected envelope stops
the stream with exit 2. The producer should retain unacknowledged input.

Supply a trusted, host-controlled regular JSON file outside the checkout. Its
exact keys are `root` (absolute resolved checkout), `project`, `scope`, `signer`,
`key` (lowercase hex Ed25519 public key), `valid_from` and `expires_at` (Unix
seconds) and `points` (explicit list of permitted failure ledger points).
The host must authenticate this file, maintain trusted time, and prevent
replacement or rollback. Do not accept policy from the event producer. Removal,
expiry or a changed file during review stops processing. A write interrupted
after reservation still requires reconciliation. Keep the local producer trusted
and give it no control over the command line or checkout.

Preview remains the default. The host can add `--repair --verify-restoration`
for the exact SDK incident above. This does not install a service, register a
writer, or authorize any other failure class.
