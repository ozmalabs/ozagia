# Stage 3 v4 controller implementation checklist

Date: 2026-12-04. Preparation only; this note does not register or authorize a study.

## Current repository state

The current [v4 package](intent_to_outcomes_stage3_v4/README.md) is approved for controller implementation by the hash-bound [r4 Sol review](intent_to_outcomes_stage3_v4_package_sol_review_r4_2026-12-04.md), manifest SHA `32e1b9917f466c9ca2649620048162f4fea461a9659c3165e40d3e7b533046fc`. This does not authorize live dispatch. The initial [controller audit](intent_to_outcomes_stage3_v4_controller_independent_audit_2026-12-04.md), [stable-checkpoint audit](intent_to_outcomes_stage3_v4_stable_checkpoint_audit_2026-12-04.md), and [fresh stable-audit review](intent_to_outcomes_stage3_v4_controller_stable_audit_review_2026-12-04.md) establish the current boundary: the dedicated registration event, six-work claim checks, predecessor-binding skip checks, and an end-to-end expertise replay fixture are in place; the fresh review approves this foundation for CLI dispatch implementation only. Preserve v3 bytes and defaults. Focused `test_eval_resumption.py` plus `test_eval_agent.py` pass 138 tests with scoped Ruff and diff checks. No operational registration or model request has occurred.

**Implementation update (2026-12-04).** The v4 CLI lifecycle is now wired for
registration preparation/commit, gated Phase 1 dispatch, review, runtime
binding, ordered gated Phase 2 dispatch, packet release, score commit and
condition-key export. Dedicated replay-validated journal events bind
registration, global six-work packet release (including exact controller
outcomes and answer/label/output pins), and score/report bytes to the release.
The packet writer enforces the frozen ZIP names/order, ZIP_STORED, timestamp,
0644 permissions and empty metadata. The score store API reopens the released
answer and rubric and runs shared score validation under lock. The offline
two-case fixture covers a successful CASE_A pair, a CASE_B Phase 1 technical
failure with atomic pair skips, two-answer and no-answer packet outcomes, two
score events and delayed condition-key release. `test_eval_resumption.py`
passes 32 tests; scoped Ruff and `py_compile` pass. No v4 registration, live
dispatch or model call has been made. A fresh independent review is still
required before any dispatch, followed by root confirmation of the exact run.

## Required transport and byte preservation

- Extend `NativeDriver.run_text` in `src/ozagia/eval/agent.py` and `_text_session` in `src/ozagia/harness/native.py` to accept the pinned system message. The transport currently hardcodes generic system text. V4 must send exactly two ordered messages: the package system bytes and the assembled user bytes. Preserve v3 defaults.
- Preserve the assistant content as strict UTF-8 bytes for canonical output and continuation artifacts. `_text_session` currently assigns `final_text = scrub(_text_answer(response))`, replacing any configured API-key substring. Keep raw canonical assistant content separate from redacted logs; do not derive the accepted continuation from the scrubbed result. Hash and store those exact content bytes without trimming, newline conversion or Unicode normalization.
- Build Phase 1 user bytes from its prompt alone. Build the Phase 2 baseline as `card + b"\n" + prompt + b"\n" + raw_continuation`; append `b"\n" + procedure` only for expertise. Retain adjacent newlines and exclude rubrics, reviews, provenance, other-case content and randomization data from worker messages.
- Serialize and hash the canonical request envelope using sorted keys, compact separators, UTF-8 and `ensure_ascii=False`. Bind ordered messages, provider, model, exact endpoint, temperature 0, cap 2,048, timeout 300 seconds, empty tools and nonstreaming policy. Verify the actual transport implements those semantics; headers, credentials and mutable request metadata stay outside the envelope.
- Apply exact loopback endpoint/model validation, local preflight, disabled proxies/redirects, stateless sessions and one HTTP attempt to both phases. The current source path lacks the arm path's endpoint/preflight protections. Retain the live flag, environment gate and person's approval requirement.

## Required controller CLI and journal changes

- Add v4-specific static-package validation and preregistration preparation without inventing generated output hashes. Freeze manifest, settings, reviewed treatment, planned IDs, seed and case/condition order before Phase 1. Implement the exact domain-separated randomization and balanced order. Keep v4 unavailable until its configuration and required reviews are complete.
- Make every v4 lifecycle entry point select and validate the same registration/spec. Add CLI support for preparation, Phase 1 review, runtime binding, dispatch/outcomes and scoring artifacts. Reject cap overrides, wrong IDs, stale revisions, changed digests and duplicates. V4 Phase 1 must not inherit `_intent_work` retry behavior or accept a second attempt.
- Replace the generic source-review acceptance check with the v4 schema and semantic checks: exact case/prompt/rubric/output/revision bindings, complete unique criterion IDs, consistent verdicts and Phase 1-only reviewer input. Record rejection; reject leaked Phase 2 solutions. Rejected or unaccepted Phase 1 gates skip both planned Phase 2 works.
- After accepted Phase 1, durably record a runtime binding before either arm: raw continuation, review record, substituted card, system/settings/procedure, both user-message digests and both full-envelope digests. Reverify it at each dispatch. Replace v3's preknown source-output/acceptance-reference assumptions for v4.
- Record technical terminal dispositions independently of correctness, including preflight, changed-digest, pin and transport failures. Catch exceptions so started attempts cannot remain running. Successful predecessor permits its successor; failed predecessor creates durable `study_arm_skipped` evidence referencing case, frozen order, predecessor, successor work and reason, with no successor attempt. No retries, repairs or substitutions. Enforce the case order and six-call ceiling across separate CLI invocations.
- Before allowing an atomic Phase 1 failure/rejection closure to skip both arms, validate artifact-backed causal evidence: technical failure detail must name the exact registered Phase 1 attempt and failure class; rejected review must bind the exact successful attempt, raw output, Phase 1 rubric, report, current revision and rejected verdict. Same-intent/revision evidence labels or unattached claims are insufficient. Validate every reference before mutating either arm; no partial pair skip.
- Use fresh task-fit review and activation evidence for the reused v3 procedure bytes; its existing review covers different tasks. Keep definition, review, activation, attempt pins and delivered worker bytes digest-bound on current revisions.
- Open scoring material only after all planned arms across both cases are terminal/skipped. Produce zero/one/two-answer packets; zero answers produce no scorer ZIP. Use independent seeded X/Y labels, exact sanitized ZIP metadata and the package allowlist. Keep failures, skips and condition key outside scorer input until score/report digests are frozen. Validate score semantics, completeness gates and continuation-use findings separately from numeric correctness.

## Required offline tests

The stable-audit registration-label and predecessor-binding findings retain
their public-store tests; the complete Phase 1→review→binding→expertise-start→
full-replay path is covered. The new offline test exercises accepted and
terminal-failed case paths, pair skip, global packet embargo, zero/two answer
release, score commit and key release. Remaining review coverage includes
baseline-success→expertise-success in the opposite randomized condition order,
full CLI/preflight/transport failure orchestration and explicit no-successor-
attempt assertion. Existing byte, randomization, retry-fence and packet
metadata tests remain. Assert rejected paths make no model request. Keep the
v3 frozen-digest tests. Live dispatch remains disabled pending a fresh
independent review and root confirmation of the exact run.

## Optional cleanup

Deep-freeze spec mappings, consolidate duplicated top-level/case settings, and split byte assembly, registration and scoring into focused modules if useful. These are implementation choices; exact enforcement and standard-library-only core behavior are required. Independently review the implemented controller and its tests before freezing or dispatching v4.
