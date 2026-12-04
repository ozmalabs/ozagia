# Stage 3 v4 amended package review r4

Date: 2026-12-04  
Review type: independent Sol package-only review  
Package manifest SHA-256: `32e1b9917f466c9ca2649620048162f4fea461a9659c3165e40d3e7b533046fc`

## Verdict

**Approve amended package for controller implementation.** This verdict applies only to the exact manifest above. Earlier review artifacts remain unchanged.

## Review performed

- Verified all 28 listed package checksums and all seven JSON Schema definitions.
- Exhaustively checked 108 combinations of case, condition order, and controller status, plus failure-reference null/empty cases, mixed or incorrect skip reasons, one-arm skips, duplicate conditions, answer digests on skipped arms, and extra review/runtime fields.
- Confirmed `phase1_status=terminal_failed` is distinct from independent review rejection, requires the Phase 1 source attempt and technical evidence references, and closes both Phase 2 arms as skipped.
- Confirmed accepted and rejected Phase 1 records require technical-failure references to be null; the independent review and runtime-binding schemas reject a technical-failure projection.

## Remaining implementation checks

The package schema cannot establish canonical journal provenance. Before preregistration or dispatch, controller tests must show that the failed Phase 1 attempt and evidence belong to the exact registered case/revision, both planned arms skip in one atomic journal event, replay is idempotent, neither arm can be claimed afterward, and generic retries cannot requeue Phase 1.

Editorial note for a later package touch: clarify in semantic-invariant item 4 that the skip causes include terminal Phase 1 failure; item 3 already defines that path.
