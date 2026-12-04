# Stage 3 v4 amended preclaim package review

Date: 2026-12-04. Verdict: **approve the exact amended design for controller implementation**.

Reviewed manifest SHA-256: `12f9a8c4d91de5fc0e59aa67851ed5b1512f3d5a18dd26f98b17a878c28b51d7`. This approval applies only to that package and does not approve controller code, operational registration, protocol freeze or live dispatch.

## Exact package verification

All 28 manifest entries match their files, with no missing or unlisted files. Removing the two comment lines from the [archived r4 entry list](intent_to_outcomes_stage3_v4_package_r4_manifest_archive_2026-12-04.txt) reconstructs exactly the old manifest digest `32e1b9917f466c9ca2649620048162f4fea461a9659c3165e40d3e7b533046fc`.

Only `README.md`, `controller-semantic-invariants.md` and `phase2-controller-outcomes.schema.json` differ from r4. The other 25 artifacts preserve their r4 SHA-256 values, including every task prompt, rubric, worker/system/settings/allowlist, source/license record, treatment reference, derivation, byte-assembly template and runtime/request schema. The amendment changes failure representation without changing the cases or worker inputs.

## Design and schema result

The amended [invariants](intent_to_outcomes_stage3_v4/controller-semantic-invariants.md) distinguish independent rejection, attempted technical failure and registered preclaim refusal. Phase 1 `preclaim_failed` has no attempt or review and closes both dependent arms atomically. Phase 2 `preclaim_failed_no_attempt` has no attempt or answer; a first-arm refusal skips the successor, while a second-arm refusal preserves the successful predecessor. Typed reasons and exact registered/current revision and work bindings belong to the dedicated event. Invalid caller arguments and missing authority remain nonmutating.

All JSON Schemas pass Draft 2020-12 schema validation. Tests against the controller-outcomes schema accepted all three new refusal sequences in both condition orders: Phase 1 refusal/pair skip; accepted Phase 1 with first-arm refusal/successor skip; and successful first arm/second-arm refusal. The schema rejected invented Phase 1 attempt IDs and both mismatched predecessor skip causes.

The Python `validate_v4_controller_outcomes` validator now also rejects `terminal_failed` followed by `predecessor_preclaim_failed`, and `preclaim_failed_no_attempt` followed by `predecessor_terminal_failed`. The earlier schema/Python cause mismatch is corrected at inspected `resumption.py` hash `f22423c192eb2ccccb91ff9d1404338492c90915519c4491e6d94fe8f32a268a`.

## Required implementation review

The dedicated event must verify canonical registration, eligible frozen order, exact refusal cause/revision/work pins and absence of attempts under lock, then change the refusal work and dependent skips atomically. It must not turn duplicate invocation, missing review/readiness, wrong caller inputs or missing approval into a new protocol outcome. Replay, global terminality, packet controller outcomes and no-answer behavior must recognize the new states consistently.

Verify preclaim stale-source/binding/pin failure, duplicate/rejected-review closure, post-transport persistence failure and recovery using failure-injection tests before considering controller approval. Existing attempts and uncertain transport cannot be relabelled as no-attempt refusals or redispatched. Scoring remains globally embargoed until the registered works have valid terminal/no-attempt closure records.

This review used read-only package/schema validation and pure validator calls. No model, network or canonical-journal operations occurred. No remaining package-design blocker was found.
