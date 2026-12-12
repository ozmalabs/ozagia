# Process advisor accuracy and interoperability

Scope: improve the read-only process adviser. No scaffolding, CI execution,
remote retrieval, host policy changes, publishing, or deployment.

| Phase | Deliverable | Acceptance |
| --- | --- | --- |
| 1. Discovery | Bounded committed CI job/trigger relationships, conservative draft markers, exact local hotfix ref and ancestry observations | Tag-triggered build chain retained; quoted draft prose is not evidence; maintenance branch resolved without checkout |
| 2. Planning | Separate observed workflows and proposed stages; scope authority to components and explicit destinations/channels; consume local ref evidence | No false cross-package publisher conflict; unknown destinations and support remain explicit |
| 3. Organisation integration | Read-only Backstage entity mapping, independently pinned profile comparison, separate declared policy and observed enforcement | Stable owner and component references, reviewable profile delta, missing host evidence never treated as enforced |
| 4. Delivery | CLI integration, end-to-end fixtures, docs and targeted regression checks | Personal update remains lightweight and existing tooling retains authority |

## Integration

- `process discover` reports static workflow evidence with source pins.
  `process plan` keeps that evidence separate from suggested stages and
  can narrow release authority to one component. Exact local maintenance
  refs are resolved without changing the checkout.
- `process import-backstage` and `plan --backstage` preview local catalogue
  relationships. `process profile-diff` compares two explicitly selected
  revisions. Host evidence is a separate report attached to `profile` or
  `plan`; it cannot satisfy any declared requirement.
- The CLI regression fixtures exercise tag triggers, native job dependencies,
  a quoted draft false positive, a non-checked-out maintenance branch,
  sibling packages, local catalogue input, and declared versus observed
  policy. See [Development and release planning](../processes.md) for usage.

## Test false authority and missed workflows

Build a labeled fixture set with a disabled job, a quoted release example, a
reusable workflow, an opaque external include and two packages publishing to
different destinations. Compare discovery with hand-reviewed job edges, triggers
and consumers.

Report precision and recall for workflow discovery separately from incorrect
authority assignments and explicit unknowns. Track cold and warm discovery time.
Reject any regression that turns missing host evidence into an enforced control.
Keep remote includes inert.
