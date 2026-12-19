# Comparing SDK obligation evidence

Use `scripts/compare_obligations.py` with two independently captured outputs
of `python3 -B tools/sdk_obligations.py` from trusted, clean SDK checkouts.
Capture to files outside each checkout. Supply SHA-256 digests from the
trusted capture record and full commit IDs from the reviewed assignments.

```sh
python3 -B scripts/compare_obligations.py \
  --baseline "$OLD_FILE" "$OLD_SHA256" "$OLD_REVISION" \
  --candidate "$NEW_FILE" "$NEW_SHA256" "$NEW_REVISION"
```

`bounded_match` means the declared domains, observations and covered inputs
agree and both runs report no mismatch. Changed assumptions, removed laws,
changed implementations or different vectors require independent review.
`counterexample` identifies failed laws; look in the candidate report for the
first witness. Missing or invalid captures give `unknown`. Only bounded matches
exit zero. The comparator never imports the SDK or executes captured code.

SHA-256 checks identity against supplied pins, not origin or freshness. A
submitter-provided report and digest cannot substitute for a trusted re-run.
These are comparisons, not proofs, CI receipts, live observations or grants.
Keep solver claims separate and record assumptions, solver version and exact
formula. Compare model routes on identical independently fixed obligations;
charge failed attempts, verification, correction and escalation as well as
successful requests. Do not reduce a domain to make a candidate pass.
