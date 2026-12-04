# Stage 5 Ozma graph-only inference contract v1 — 2026-12-04

## Delivered locally

- Added a transport-independent, versioned JSON request and result schema in
  `docs/contracts/ozagia-ozma-inference-v1/`.
- Added a stdlib-only Python validator for exact fields, request/view digests,
  principal-reference and project/intent/revision fields, read-only
  capability, snapshot freshness, absolute deadline, output bound, zero model
  calls/spend, result correlation, and unique evidence references.
- When validating at the point of use, the validator rejects an expired
  deadline independently of the snapshot freshness check.
- Added shared JSON conformance vectors for complete, partial, denied and
  unavailable results; identical replay versus changed-content ID reuse; and
  forbidden model/write capabilities.
- The request and result are proposals/data only. They cannot authorize a
  workflow transition, project effect, model call or spend. Ozagia's canonical
  outcomes journal remains the workflow authority and sole writer.

## Verification

`tests/test_ozma_inference_contract.py`, together with the existing inference
record and runner suites, passed **28 tests**. Scoped Ruff passed, generated
documentation reports 47 pages up to date, and `git diff --check` passed.

## Remaining boundary

This is Ozagia's proposed v1 contract and local conformance harness, not an
upstream-agreed Ozma protocol. No Ozma implementation has run the shared
vectors; identity authentication, durable peer replay receipts and current
scope revalidation at a transport boundary remain the responsibility of a
future reviewed adapter. `UnavailableShim` remains fail-closed. No network
transport or production bridge was added or activated. Do not mark Ozma wire
conformance complete until the Ozma side reviews and passes these vectors.
