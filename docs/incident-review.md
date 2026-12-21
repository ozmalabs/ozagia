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
This is an explicit CLI and SDK API. No watcher hook, automatic enrollment, production
ledger or change to OutcomeStore is installed.
