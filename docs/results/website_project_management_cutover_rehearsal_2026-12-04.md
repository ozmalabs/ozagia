# Project metadata and intent-link cutover rehearsal

Date: 2026-12-04. Disposable-data rehearsal of the migration mechanics in the
[cutover worksheet](../plans/2026-12-04_dev_manager_cutover_runbook.md). It
does not use a Dev Manager export or prove a real project migration.

## Rehearsal

The exercise created separate source and destination owner registries, source
and destination repository roots, and a source project with a separate state
directory. It exported the source project's metadata, translated the
repository/state paths for the receiving host, and previewed import into an
empty destination. The preview left the destination registry absent. Explicit
apply retained the stable project ID and registered the translated paths.

It then created and linked one reviewed current intent in the destination
project's canonical outcomes journal. The project workspace showed that
intent under the imported project ID. The journal cursor was 2 (submission and
link); no work items or attempts were imported.

## Result and limits

Metadata preview/apply, destination path translation, project identity and
canonical intent linking passed. The exercise confirms that the existing
registry import and journal operations can support a manually reviewed
single-operator migration path without copying workflow history.

It used synthetic registries and an operator-authored mapping. It did not
consume a pinned Dev Manager export, migrate members or roles, validate a
real repository/state path, reconcile historical evidence references, or
perform user-approved production cutover. Those remain open B2 acceptance
checks. Team migration cannot proceed until the identity and membership
authority are selected and implemented. The previously audited local Dev
Manager checkout was absent at the recorded path when checked on 2026-12-04;
the rehearsal therefore did not read or alter legacy data.
