# Reconcile the v79 SDK tracking observation

Under the shared lock, run `python -IB -m ozagia.core.sdk_tracking_ci STATE CAPTURE`
using the supervised checkout interpreter. Supply the active rounds directory
and an authenticated private JSON capture of the four reviewed main push runs
at `ac108f5ca5359378c2ae8ce89e7fafb1b0f5de02` or
`f314f0926f0150aeaf2ea7ad0910d1ff6b3cf18c`. The active tracking record selects
the revision. An older successful capture cannot stand in for a newer one.
Capture each with `gh run view`
using the fields `attempt,conclusion,status,name,headBranch,headSha,event,url,databaseId,workflowDatabaseId,jobs`.
Keep the original job and step order. The module sorts only the run list by ID.

The reader checks the confirmed publication, paired handover reports, generated
tracking record and actual loose tracking ref before and after reconciliation.
The capture digest binds the complete reviewed response, including step names
and results. New commits and new attempts need independent review. The report
is separate from the watcher journal. It gives no comparison, acceptance,
deployment or dispatch credit and leaves the source queue unchanged.
