# Independent Sol review: Stage 3 v4 artifact package, revision 2

Review date: 2026-12-04. Reviewer: independent Sol agent. **Verdict: study design is ready for controller implementation; package needs corrections before freeze.**

Reviewed package manifest SHA-256: `9a4470e43efe75ccb1fb65e4ed4ddde5f3769c2e93fcb89c8074c96773011646` (26 entries).

This immutable review applies only to the manifest above. The earlier review tied to `cb966b263b81421e5ad804814db1e86286de3fbf5a1d1007767cb5ed10ef2adf` remains unchanged and is superseded for package-design questions only by a later hash-bound review.

## Findings

- **High:** The Phase 1 review JSON Schema accepted a `passed` review with no criterion findings and could accept invalid or duplicated criteria. The controller must validate the complete case criterion set exactly once and ensure pass/reject matches the findings; tighten structural constraints where possible.
- **High:** The controller-outcomes schema accepted duplicate baseline arms and a failed arm with an answer digest but no reason/evidence. The controller must reject these records; tighten structural constraints where possible.
- **Medium:** The worker card's source revision placeholder could disclose a canonical revision digest. Render the worker-facing field as `source_revision=current` and bind the actual revision identifier/digest controller-side.
- **Medium:** Define the bytes covered by the full-request hash. Specify how endpoint and settings are bound, and exclude mutable headers/metadata from worker content.
- **Medium:** The Case B underdetermination note should hold height and ramp duration fixed while varying acceleration. The proposal already has this corrected; the package derivation note did not.
- **Low:** Align scoring timing between README and proposal and use exact uppercase `CASE_A` / `CASE_B` tokens in label-domain derivation.

Checks passed: all 26 manifest entries covered, prompt and derivation hashes matched, candidate v3 procedure SHA matched, and all six JSON Schemas were valid. Both Phase 2 prompts remained underdetermined from their own bytes; source facts, arithmetic, caps and license interpretation checked out. The report recommends proceeding to controller implementation after these corrections, but not freezing the package until they are resolved.
