# Stage 3 v4 stable checkpoint boundary audit

Date: 2026-12-04. Verdict: **revise before dispatch authorization**. The prior code defects are substantially corrected, but the canonical boundary retains one registration-provenance bypass and one failure-skip binding gap. The missing complete lifecycle regression is a separate coverage issue, not a demonstrated failure of the valid expertise-start path.

This review covers the exact working-tree hashes below and package manifest `32e1b9917f466c9ca2649620048162f4fea461a9659c3165e40d3e7b533046fc`. It follows the [initial audit](intent_to_outcomes_stage3_v4_controller_independent_audit_2026-12-04.md) and [addendum](intent_to_outcomes_stage3_v4_controller_audit_addendum_2026-12-04.md). It makes no claim about later edits or operational approval.

## Remaining findings

### P1 Generic evidence can impersonate the completed registration gate

[`commit_study_registration`](../../src/ozagia/core/outcomes/store.py:1887) strictly validates the package, registration, six current queued works, absence of attempts and uniqueness of the study ID. However, [`_validate_v4_study_claim`](../../src/ozagia/core/outcomes/store.py:370) accepts any evidence with source `study_registration_committed`, loads the artifact named in its detail and checks selected identities. It does not require matching evidence `artifact_digest`/refs, compact committed status/planned-work pins, or proof that this evidence passed the dedicated commit operation. The public `record_evidence` primitive can create that source label.

A read-only, pure-memory reproduction supplied a valid complete registration artifact and summary-only registration evidence containing just its artifact digest and manifest in detail. The evidence had no payload artifact digest, refs, committed status or compact planned-work pins. Only the first Phase 1 work existed in materialized state; the other five planned works were absent. The atomic claim validator nevertheless accepted the first source claim. Thus full schema validation of the artifact does not establish completion of the preregistration transaction.

Minimum fix: reserve committed study evidence sources for their dedicated canonical operations, or use replay-validated commit events, and require exact evidence/artifact/detail pins at claim. Ensure the durable commit proves all six works existed, no study attempt preceded it, and a competing registration cannot redefine the same study. Add a direct canonical-API negative test that creates summary-only/falsely labelled registration evidence and attempts the first source claim. The outside `load_v4_registration` wrapper is stricter, but cannot substitute for the store boundary's gate.

### P2 Failed-successor skip does not bind the predecessor's exact runtime record

The Phase 2 `predecessor_terminal_failed` branch in [`skip_study_works`](../../src/ozagia/core/outcomes/store.py:2248) and [`_apply_study_work_skipped`](../../src/ozagia/core/outcomes/state.py:999) now validates the failed predecessor, attached evidence, same intent/revision, own attempt ID and technical failure class. It still accepts the target's supplied runtime-binding evidence based on source label, same-case summary and planned work pins. It never requires that reference to equal `predecessor.study_claim["runtime_binding_evidence_ref"]`, and does not hash-check that binding artifact and its evidence refs on this closure path.

Scenario: start and fail the first arm against valid binding A; supply a second same-case summary record B as the successor skip's runtime-binding reference, or corrupt/remove A's artifact before closure. The skip checks do not establish that the recorded cause uses the predecessor's bound request. No model is dispatched by this operation, but the resulting canonical failure/skip provenance violates the exact-binding contract.

Minimum fix: require the predecessor's durable registration/binding references, resolve and verify the exact binding artifact/evidence pins, then validate the shared causal fields before the atomic skip. Test substituted binding references and missing/corrupt artifacts alongside the valid failure/skip path. Any malformed technical evidence should also use an explicitly supported failure source; current Phase 2 checks require attempt/class metadata but do not restrict its source as the Phase 1 path does.

## Prior findings verified as corrected

| Boundary | Inspection result |
| --- | --- |
| Reviewed package and registration | Core standard-library validators check exact manifest, settings, endpoint, prompt pins, seed/draws and six roles inside the dedicated commit and claim lock. Duplicate study registration is rejected by the dedicated API. The remaining source-label bypass is described above. |
| Source revision race | Phase 2 claim compares both source work and source intent current revision with the registered source revision under lock. |
| Runtime binding | Commit and claim recompute raw continuation equality, full Phase 1 review/report semantics, card, both user messages, settings and canonical envelopes; claim reloads output/review/report artifacts and exact source attempt refs. The impossible requirement to attach a later review to the already terminal source attempt is removed. |
| Endpoint and rubric pins | Binding endpoint must equal registered endpoint. Phase 1 rubrics are included in execution-safe manifest verification; core review/runtime validators invoke that verification themselves. |
| Treatment and replay | Final pins require the exact version 3 procedure digest and current definition/scope/activation. A current v4 task-fit review binds both case prompts and precedes activation; the store verifies its report artifact. Replay compares actual pin IDs, not a nonexistent payload ID field, and validates exact task-fit journal facts. |
| Phase 1 pair skips | Rejection validates report/review/output artifacts and criterion semantics. Technical failure requires the exact failed source attempt and attached own-attempt/class evidence. Both works are validated before one skip record changes either state. |
| Phase 2 failure evidence | The prior unrelated-evidence issue is narrowed by same intent/revision, exact attempt ID and allowed technical class checks. The runtime-binding/source gaps above remain. |
| Idempotency | Normalized study claim is included in start fingerprint/payload; same-work additional attempts and generic v4 queue/retry paths are refused. Dispatch must continue to reject duplicate starts. |
| Scoring embargo | Inspected execution loaders do not open Phase 2 rubric/derivation files. Full package review is separate. Complete global scorer release, blind packets and live CLI orchestration remain outside this scaffold. |

## Test evidence and lifecycle result

The code agent reports 136 focused tests and Ruff passing. This audit did not independently rerun that suite, because it remained read-only with respect to journals. The inspected focused tests exercise registration rejection/uniqueness, package/rubric/endpoint pin checks, raw assembly, task-fit helper validation, failure/rejection pair closure and v3 preservation.

An in-memory lifecycle probe used actual store builders and canonical replay with an in-memory append adapter. It reached successful source start/finish, independent review creation, binding assembly and expertise setup. It did not complete expertise start: the audit harness first omitted required predecessor expertise versions, then incorrectly expected `define_expertise` to return `definition_ref`. Those are harness setup errors, not observed product defects. No successful full-lifecycle result is claimed.

The missing committed Phase 1 → accepted review → runtime binding → expertise start → full replay fixture therefore remains a coverage gap. Add it with separate source/arm intents and both possible condition orders; include changed-claim idempotency, source revision change, artifact tampering and exact treatment negatives. Its absence alone does not prove the valid path is broken. The registration impersonation reproduction above is an actual accepted invalid claim, independently of that gap.

No model/network calls, canonical-journal reads/writes or implementation edits occurred. V4 remains absent from `PROTOCOL_SPECS`, and direct v4 run-source/run-arm CLI paths continue to fail before I/O. Keep this restriction until the remaining boundary findings and the complete dispatch/scoring controller are reviewed.

## Inspected file hashes

- `src/ozagia/core/outcomes/store.py`: `a806886168b76858dd6f2e19ac87983ae7f087712ce30dfb48a6b0d40450a731`
- `src/ozagia/core/outcomes/state.py`: `01f034e14f2f74127fdca03811d0ca2c9b028c7efa85f419a181f30c1f641ca0`
- `src/ozagia/core/outcomes/study_protocol_v4.py`: `89d748b6276fa094a0e3e64144573c3eb78be64591a9e1ed0c524e4068c6a0ff`
- `src/ozagia/eval/resumption.py`: `c976cba585cdbaac827aa97d65eccf9b29e3fd5276dfcb32e1bc6833e39c71bb`
- `tests/test_eval_resumption.py`: `4e9f1edfd37af96bfdba50f831eb8a256dae779193a6aa6e041930021da50d96`
