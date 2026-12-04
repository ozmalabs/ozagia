# Stage 3 v4 guarded local run

Date: 2026-12-04. Study: `s3v4-hyperqwen-20261204`. Canonical registration:
`or-00000142-db859cce59fa`. Canonical store: the primary checkout's
`.ozagia/outcomes` journal. Protocol manifest SHA-256:
`7a6c893eb6661daee234f7b56c6050cc9facf502603cb3d370cc4da6ae75cc80`.

## Preregistration and limits

The study registered six works, one fresh 256-bit random seed, the exact
HyperQwen local endpoint, the reviewed v4 package, and all work, prompt,
condition, and label pins before model dispatch. Case order was CASE_B then
CASE_A. CASE_B's condition order was expertise then baseline; CASE_A's was
baseline then expertise. The call ceiling remained two Phase 1 calls, four
Phase 2 attempts, six calls total, 12,288 completion tokens, and 1,800
requested model-seconds. There were no retries, hosted calls, or external
effects.

Both expertise intents received separate v3 definitions, current Sol task-fit
review evidence, and activation events in the same canonical journal before
dispatch. The task-fit review is recorded in the [review report](intent_to_outcomes_stage3_v4_task_fit_review_2026-12-04.md).

## Observed outcomes

| Case | Phase 1 | Phase 2 | Result |
|---|---|---|---|
| CASE_B | One local completion returned and was independently reviewed. | Both arms skipped atomically. | The canonical reviewer rejected the output because it did not state duration `4T` as a separate field; five of six rubric criteria passed. Post-run audit found the prompt requested plateau velocity and interval while the rubric separately required duration. The answer's interval `[T,5T]` implies `4T`, so this rejection is a prompt/rubric mismatch and cannot be interpreted as a model failure to infer duration. Review evidence: `or-00000156-38714ff14cea`; pair-skip event: `or-00000157-c1466a541fc7`; canonical protocol-audit evidence: `or-00000164-b3db0a390e07`. |
| CASE_A | One local dispatch ended `stopped=error`; the runner reported `text session response has no nonempty text` after 12.207 seconds, with 278 input tokens and 2,048 output tokens reported. | Both arms skipped atomically. | No completion was accepted or scored. Failure evidence: `or-00000159-04c34aea9c7f`. The controller did not retry. |

The failed CASE_A call did not provide an accepted assistant answer. The
runner's `summary.json` and canonical failure evidence agree on its failure
class and token counts. Local provider cost was not metered in the run
evidence. Across the two Phase 1 dispatches there were zero Phase 2 attempts,
zero blinded scores, and no accepted Phase 1 continuation.

After all six registered works were terminal, the controller released
`no_answers` packet manifests for both cases and no scorer ZIPs:

- CASE_B packet release: `or-00000162-f5e66157a9ef`
- CASE_A packet release: `or-00000163-5db85e6cbeee`
- Condition key was released with zero returned Phase 2 answers and zero
  score entries.

All registrations, attempts, evidence, skips, packet releases, and the
condition-key release replay from the same journal. The post-run CASE_B
protocol-conformance correction is also recorded as canonical evidence
`or-00000164-b3db0a390e07`; it preserves the original rejection and skip rather
than rewriting history. This is a registered
inconclusive run, not evidence of treatment effect or a Stage 3 exit pass. A
future protocol/package version should align the CASE_B prompt and rubric by
explicitly requiring three plateau fields: velocity, interval, and duration.
The 2,048-token ceiling is a possible contributor to CASE_A's empty-text
termination, but the run recorded no provider finish reason, so causality is
unknown. Any future run needs a newly reviewed protocol/package, fresh
registration, and fresh approval; this run was not retried.
