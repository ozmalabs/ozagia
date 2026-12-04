# Stage 3 v4 controller audit addendum

Date: 2026-12-04. Verdict: **revise; the reviewed snapshot is not approved for dispatch**. This is a separate follow-up to the [first audit](intent_to_outcomes_stage3_v4_controller_independent_audit_2026-12-04.md). The reviewed package remains manifest `32e1b9917f466c9ca2649620048162f4fea461a9659c3165e40d3e7b533046fc`.

Implementation changed concurrently during this review. The file hashes below identify the final inspected snapshot; later remediation is outside this addendum. No source/tests/package files were edited, and no canonical journals, model endpoints or live drivers were accessed.

## Remaining blockers

1. **P1 Valid Phase 2 claims require an independent review to be attached retroactively to the terminal Phase 1 attempt.** The new provenance block in [`_validate_v4_study_claim`](../../src/ozagia/core/outcomes/store.py) contains `review_ref not in source_attempt.evidence_refs`. The supported lifecycle finishes Phase 1 with output evidence, then [`record_v4_phase1_review`](../../src/ozagia/eval/resumption.py) requires that attempt already be terminal succeeded before creating the review. Terminal attempt evidence refs cannot be appended afterward. Consequently, a correctly ordered review can never satisfy this claim predicate. Minimum fix: require the review to reference the exact successful source attempt and its output; retain output membership in the attempt's finish refs, but do not require the later review to predate its creation. Add a complete successful Phase 1 → independent review → binding → first-arm claim test using separate intents.

2. **P1 Condition checking still does not bind exact treatment bytes or fresh v4 task-fit activation.** [`start_attempt`](../../src/ozagia/core/outcomes/store.py) now restricts requested expertise IDs, and replay now checks IDs from actual resolved pins. However, the generic resolver accepts any currently active definition named `resume-canonical-state`; no v4-specific check compares its version, content digest, scope/definition/activation refs or current v4 task-fit evidence with the pinned procedure. An old or different active version can satisfy the study condition. Generic activation proves activation, not task fit on these v4 tasks. Minimum fix: validate the final resolved pin set under the claim lock against the exact procedure digest and intended version/scope; require digest-bound fresh v4 task-fit review and activation on the current revision. Ensure baseline/source resolve no additional dependency pins. Replay must validate the same journal facts. Test wrong version/content, old-v3-only review, missing task-fit review, wrong scope and valid exact treatment.

3. **P1 Phase 2 predecessor-failure skip still accepts unrelated or nontechnical attached evidence.** The `predecessor_terminal_failed` branch in [`_apply_study_work_skipped`](../../src/ozagia/core/outcomes/state.py) checks that a reference appears in the predecessor's evidence list, but does not resolve and validate that record's same intent/revision, source, own attempt ID or technical failure class. The store's added artifact/failure checks in [`skip_study_works`](../../src/ozagia/core/outcomes/store.py) handle Phase 1 rejection and Phase 1 terminal failure only. A failed Phase 2 attempt can therefore attach a model-output or other same-intent record through generic `finish_attempt(..., "failed", evidence_refs=...)` and use it to authorize a successor skip. The branch also checks runtime-binding summary fields without revalidating its artifact/cause pins. Minimum fix: apply exact attempt-bound technical evidence checks to Phase 2 closure as well, and require the same committed binding referenced by the failed predecessor's durable claim. Add negative tests for another attempt's evidence, wrong source/revision/class, unrelated binding, and missing/corrupt binding artifact. No successor attempt may be created on any rejected closure.

## Prior findings and fixes inspected

| Prior finding | Follow-up status |
| --- | --- |
| Full registration validation at canonical commit/claim | Corrected: `study_protocol_v4` validates reviewed manifest/settings/prompts/randomization under the claim lock, and registration commit rejects a second registration for the same study ID. |
| Current source revision after binding | Corrected for the claim predicate: source work and source intent revision are compared with the frozen source row under lock. End-to-end recording of stale-source failure/skip still needs the eventual dispatch-path test. |
| Binding and review recomputation | Substantially corrected: canonical commit now recomputes exact continuation, review/report bindings, user messages and both envelopes. Claim now reloads source/output/review/report artifacts and calls the same validator. Blocker 1 prevents the valid lifecycle from passing its new provenance predicate. |
| Condition/pins | ID-level checking corrected; exact treatment and v4 task-fit authorization remain blocker 2. |
| Claim idempotency/persistence | Corrected: normalized study claim enters the request fingerprint and durable attempt payload, preserving nonstudy fingerprints. Dispatch callers must still refuse duplicate starts. |
| Hidden scoring-material access | Corrected on inspected execution paths: `validate_v4_execution_package` and core static verification avoid Phase 2 rubrics/derivations; full package verification is separate. Global scorer release/packet behavior remains a later controller slice. |

Phase 1 terminal-failure closure now checks the exact failed source attempt, attached same-intent/current-revision technical evidence, its own `attempt_id`, and an allowed `failure_class`. Both same-case arms are still skipped through one record after every target validates. Phase 1 rejection closure now checks raw output, review/report artifacts, complete criterion semantics and exact successful source provenance. Its rubric integrity issue was corrected during this review as described below.

## Issues corrected during this review

Three memory-only reproductions initially demonstrated a remote endpoint accepted in a binding, an altered Phase 1 rubric with an invented criterion set, and a three-field binding accepted by the claim validator. Subsequent edits added binding endpoint equality with registration, Phase 1 rubric files to core static checksum verification, and full claim provenance/recomputation. These initial reproductions are historical findings, not remaining endpoint/rubric/minimal-binding blockers in the final snapshot.

An additional transient replay regression compared a missing `expertise_ids` payload field with the expertise condition, rejecting every expertise start. Replay now compares IDs derived from actual `expertise_pins`, correcting that field mismatch. Blocker 2 concerns the remaining exact-byte/task-fit policy beyond ID equality.

## Test evidence and required follow-up

The inspected tests now reject changed registration settings/prompt hashes and duplicate study identities, prevent early Phase 2 scoring-material opens, and reject forged Phase 1 review/failure causes. They do not yet exercise the complete successful review/binding/Phase 2 claim lifecycle, an exact approved v4 treatment start, or wrong-cause Phase 2 failure/skip. Those omissions explain why the remaining blockers are not covered by existing helper/Phase 1 tests.

This review used source/test inspection and pure-memory substitutions over read-only package files. It did not execute tests that create journals. After fixes, run the focused controller/store tests and add the successful and negative lifecycle cases above; then independently review the final stable code and full CLI/scoring paths. V4 remains unregistered in `PROTOCOL_SPECS`, so the existing `run-source`/`run-arm --protocol-version 4` paths still fail closed; keep that gate until review is complete.

## Final inspected file hashes

- `src/ozagia/core/outcomes/store.py`: `90153f117b69bc64c1414b2b92ba6aebb0703424d3170c8556f742e9445729f7`
- `src/ozagia/core/outcomes/state.py`: `ed8153fcf98fa16156de4c0c7eeaa184929a4d8115dc1c01682d52d5c209d084`
- `src/ozagia/core/outcomes/study_protocol_v4.py`: `0e59a884567d0ea6c7e40e5f95e71c374213958510b3523b6dd0918f9dfe40a5`
- `src/ozagia/eval/resumption.py`: `c976cba585cdbaac827aa97d65eccf9b29e3fd5276dfcb32e1bc6833e39c71bb`
- `tests/test_eval_resumption.py`: `85783e0265188d81342f2609a9c7674398075574e5b2a40836957673d976f1e2`
