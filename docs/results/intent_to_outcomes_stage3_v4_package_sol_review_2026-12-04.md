# Independent Sol review: Stage 3 v4 exact artifact package

Review date: 2026-12-04. Reviewer: independent Sol agent. Verdict: **revise before preregistration**.

Reviewed package manifest SHA-256: `cb966b263b81421e5ad804814db1e86286de3fbf5a1d1007767cb5ed10ef2adf`.

This immutable review applies only to that manifest and the corresponding package revision. It is superseded for future decisions only by a separate review tied to a later package hash; this report is retained unchanged.

## Findings

- **High:** The v4 return card exposed a continuation digest, while the pinned v3 procedure says the card contains no content digests. Keep the digest controller-side or review a revised procedure.
- **High:** The Case A Phase 1 rubric could accept a symbolic stopping-time formula, leaking part of Phase 2. Reject symbolic and numeric endpoint solutions while allowing unknown `t2` as an interval boundary.
- **High:** Byte assembly rules disagreed about trailing newlines and might alter approved continuation bytes. Pin exact byte operations and bind exact continuation/card/composed message hashes. Split static pre-Phase-1 preregistration from post-Phase-1 runtime binding before Phase 2.
- **High:** The blind packet assumed both arms return answers and had no independent X/Y assignment. Support zero, one, or two returned answers, randomize labels independently of dispatch order, and keep failed/skipped dispositions controller-side.
- **Medium:** Align Case A's requested derivation and precision with scoring. Require the solved acceleration expression for Case B pass. Make record schemas enforceable and specify an independent case-order draw.
- **Low:** Add a direct CC BY-NC-SA 4.0 license link and prefer the assignment PDF URL.

The reviewer independently checked the source facts and arithmetic; both Phase 2 prompts are underdetermined from their own bytes. The six-call ceiling of 12,288 completion tokens and 1,800 requested seconds is correct. MIT's inference-use interpretation is appropriately narrow. The report recommends no preregistration of the reviewed revision.
