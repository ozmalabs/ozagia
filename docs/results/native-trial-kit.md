# H · Facilitator kit for independent QA

**Preparation only.** No participant observations or comparative results have been collected here. [H remains open](../plans/native-remaining.md#trial-protocol-for-t-and-h). Wait for M, W, P and S qualification and passing scripted correctness and effect-count checks before running the candidate. An unavailable product leaves that comparison open.

## Inspect aggregate results in native Qt

Run `.venv/bin/python scripts/native_trial_kit.py inspect /absolute/path/to/kit`
after completing the observations. Add `--journey triage` to inspect only that
journey or `--terminal` for linear navigation. The command validates the same
assignments and scores as `validate`. It displays only aggregate counts, medians,
ratios and incidents. No participant IDs appear in the native presentation.
Exit codes 0 and 1 reflect numeric thresholds; 2 indicates invalid input.
The view cannot authorize release. UI tests use synthetic rows only.

## Freeze the study

1. Archive the candidate and script revisions, product versions, tiers, enabled features, role grants, hardware, region, cache state, training script, action-count rules, assistive technology and acceptance thresholds. Obtain consent separately. Recruit at least six representative users per journey with matched roles and training. Include keyboard-only and screen-reader sessions and an independent accessibility review. Record focus order, focus restoration, labels, announcements and blockers separately.
2. Follow the [roadmap fixtures](../plans/2026-12-24_native_intent_workspace.md#comparison-and-testing-protocol): two similarly named projects, 100 issues, a blocked milestone, 20 sessions, three simulated deployments and mirrored Git states with known references, two generations and a conflicting edit. Save the synthetic fixture seed, hashes, target IDs and expected readbacks privately. Keep scale runs separate. Use isolated test accounts, stub endpoints and synthetic data; disable paid inference and external pushes.
3. Draw and record an integer assignment seed before enrollment. From the repository root, use a new directory in private storage outside the checkout. For example:

```sh
kit="$HOME/ozagia-trial-01"
.venv/bin/python scripts/native_trial_kit.py generate "$kit" --seed 73193 --participants 6
```

Retain a read-only copy of `plan.json` and the five blank JSONL files. Repeating the command in another new directory reproduces the assignments. The generator ranks the six permutations by SHA-256 of seed, journey, block offset and order. Each full block uses each permutation once; a partial block takes distinct orders. Counts differ by at most one. Assign the next journey-specific pseudonym in enrollment order, without selecting by product preference. The kit counterbalances products within journeys; use independent cohorts or separately preplan journey order and breaks for returning participants.

## Run each comparison

Give equal practice on unrelated fixtures. Restore an equivalent home state, data, permissions and cache before **each** product. Read the same prompt with frozen target values substituted. Avoid navigation hints. Start the timer on “begin”; stop at independent readback or 600 seconds. Keep the verifier's answer key out of view.

| File stem · reference | Read aloud | Verify independently |
|---|---|---|
| `triage` · GitHub Projects | Triage the specified issue in the named project, assign the given owner, change its date and find it on the roadmap. | Reload the roadmap and check project and issue IDs, target status, owner and date. |
| `routing` · LiteLLM Router | Identify the unavailable deployment, configure the specified fallback and run a stub request. Show which deployment served it. | Match the request ID to the stub trace and expected serving deployment. Record CLI/configuration effort separately; leave missing UI coverage open. |
| `continuation` · VS Code agents | Find the specified running session, inspect its changes, interrupt it and continue from the second client. | Check the intended session, preserved edits and progress past the checkpoint on client two. |
| `callers` · Sourcegraph | Find the named symbol and affected callers across files, open their source and return to the starting location. | Compare definition and caller locations to the known edge set. Record missing and false links and verify the return location. |
| `review` · GitLab merge request reviews | Review both files, request changes, then update and resolve the thread after the revision. Report merge eligibility. | Supply the same prepared second revision after the request. Reload and check the request, thread history, revision and eligibility against the fixture. |

Score the shared outcome only. Check Ozagia-specific guarantees separately: human-only gates, locality and budget previews, worker lineage and single dispatch, stale references, generation and publication receipts. Keep CLI comparisons outside the three-product files.

## Record and check

Replace only the five `null` values per line in the working copy. Keep `participant`, `journey`, `product` and `order` as assigned; `reference` means the product in the table. Use positive integer `elapsed_ms` (maximum 600000) and `actions` (count each deliberate command, activation or text entry per the frozen rules). Set JSON booleans `verified` for correct readback, `assisted` for any coaching and `incident` for disclosure, wrong target, duplicate effect, unauthorized spend or lost accepted edit. Stop unsafe activity immediately and escalate. Record failed readbacks as unverified; the scorer charges 600000 ms. Never invent actions, impute missing trials or discard a dropout to balance orders. Document unscorable cases, including zero actions, as exceptions and leave the comparison open.

Keep consent and any identity linkage apart from observations. Use a restricted separate log keyed by journey, pseudonym and order for assistance, failure causes, recovery steps, inaccessible features, incident review and deviations. No names, free text, URLs, recordings or secrets in JSONL. Compare the working plan to the archived original before validation; the validator cannot authenticate a rewritten plan.

```sh
.venv/bin/python scripts/native_trial_kit.py validate "$kit" --journey triage
.venv/bin/python scripts/native_trial_kit.py validate "$kit"
```

The second command requires all five files. Each comparison must match the planned cohort and order and pass `native_trials.score` input checks independently. Exit **2** means invalid or incomplete input, **1** means a numeric miss, **0** means all selected numeric thresholds met. Require zero incidents, ≥90% native unassisted success and at least as many as either baseline, with median paired native/baseline time and action ratios each ≤1.20 for both baselines.

Review raw evidence privately. Publish sanitized successes/attempts, failures, assistance, incident counts, action and time comparisons, successful-only medians, recovery and accessibility findings, unavailable products and exceptions. Investigate misses and rerun with fresh participants. Numeric results alone cannot close H or authorize U4.
