# Media test delivery · 20 December 2026

The v75 proposal reconciliation now unlocks a private Git index for the five
verified media test files. Ozagia checks every input in the test projection
against Ozma `74ecd54ca63182e8124352dd22a2689365e53ea3` (SDK gitlink
`549db9beb5949d2d99e502ddca838de88d7c43fd`). This avoids including twelve
unrelated commits from the plan checkout. The index has its own Git directory,
no remote, and borrows base objects from local storage. Preserve the source
object store. The worker never commits, pushes or changes a project checkout.

Each edit goes through `edit.txn` with the original digest. A separate job
compares the unchanged and staged suites in network-isolated read-only
projections, including the two test fixture modules. The reviewed tree is
`264ec3bc1c919f4b3ecfd9bf9fd4a23134768ab8`. All 139 previous tests and nine
new cases passed. They exercise audio/subtitle stream indices, minimum request
rate, activation and observation limits, artifact size, single-byte ranges
and each 20-digit endpoint. This checks current software behavior only.

The queue links both jobs under `media_change`. Inspect the staged diff with
`git diff --cached` in `media-review-<index job ID>`. Keep this directory
unchanged and review a separate copy for publication. A new base or source
requires a new comparison. Task acceptance, main integration and live
operation remain outside this worker. The review is scoped to v75.
