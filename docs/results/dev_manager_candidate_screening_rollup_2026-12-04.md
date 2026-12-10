# Dev Manager candidate screening rollup

Date: 2026-12-04  
Source: owner-local `pending_task_candidates_2026-12-04.json` and
`pending_task_context_review_2026-12-04.json`  
Candidate export SHA-256: `ce97816005c3999d76d65bf35cb05c1c4e1ccd656540003bcdd76779551a3e8a`

This rollup describes review coverage only. It is not a migration plan with
accepted mappings, and legacy task status remains reference-only. The
owner-local candidate register currently contains 57 rows; all 57 reviewer
decisions are unset and all 57 Ozagia intent mappings are unset. No candidate
row is importable from this rollup.

| Legacy group | Candidate rows | Current-source review coverage | Boundary / next step |
| --- | ---: | --- | --- |
| Ozma | 6 | Detailed static review in [`ozma_pending_candidate_source_audit_2026-12-04.md`](ozma_pending_candidate_source_audit_2026-12-04.md). | Review test execution, remaining source gaps and owner decisions; source presence is not acceptance. |
| Connect | 8 | Detailed static review in [`ozmaconnect_pending_candidate_source_audit_2026-12-04.md`](ozmaconnect_pending_candidate_source_audit_2026-12-04.md). | Reconcile old paths/contracts with current OzmaConnect architecture; Connect owner must decide scope. |
| Website | 5 | Detailed static review in [`website_pending_candidate_source_audit_2026-12-04.md`](website_pending_candidate_source_audit_2026-12-04.md). | Review publishing safety and release scope with the website owner before assigning work or publishing. |
| Ozagia | 27 | Five preliminary source signals exist for tasks 302, 306, 307, 308 and 309 in the pinned candidate artifact. The other 22 rows have no equivalent source review in this rollup. | Coordinate with the separate intent-to-outcomes stream. Do not duplicate its implementation or infer that a legacy item maps to an existing Ozagia intent. |
| Dev Manager | 11 | Candidate rows are present, but no current-source screening or Ozagia project candidate is recorded. | Make an explicit in-scope/out-of-scope decision for work on the defunct management system itself; do not import its implementation backlog by default. |
| **Total** | **57** | **19 rows have detailed current-source audits; five further Ozagia rows have preliminary signals.** | **Zero reviewer decisions and zero intent mappings.** |

The source export and context review are digest-pinned in the owner-local
cutover audit. The detailed current-source reports were read-only and do not
change those artifacts, reviewer decisions, or canonical project journals.

## Cutover sequence

1. Have the relevant project owner review each candidate source report and
   choose `continue`, `split`, `already covered`, `obsolete`, or `out of
   scope`, with date and evidence.
2. For every item that should continue, define a current outcome and reviewed
   success criteria, then create or identify its canonical Ozagia intent and
   record the active project-link ID.
3. Review the remaining 22 Ozagia rows only in coordination with Stream A so
   the management stream does not duplicate intent-to-outcomes work.
4. Decide separately whether any of the 11 Dev Manager implementation tasks
   are needed to preserve data, complete export, or support rollback. Keep
   source application feature work out of scope unless an owner explicitly
   chooses it.
5. Reconcile every imported project and continuing task against the reviewed
   worksheet, journal cursor and link IDs before any cutover claim.
