# Project management backup and restore rehearsal

Date: 2026-12-04. This is a disposable-data rehearsal of the manual procedure
in [`console.md`](../console.md#backup-and-recovery-for-local-use). It is
evidence for restoring the owner project registry and a separate canonical
outcomes state directory together; it is not a backup utility or a disaster
recovery guarantee.

## Setup and procedure

The rehearsal created a temporary owner root, a temporary Ozma project
repository and a separate project state directory. It registered the project,
then wrote an intent, project link and queued work item to the canonical
outcomes journal (cursor 3). With no server or other writer running, it copied
the owner `projects/` directory and project outcomes directory to a temporary
backup location.

To exercise restoration, it archived the project in the live registry and
appended an incomplete final byte sequence to the live journal. It then
replaced both live directories from the saved copies. The restored registry
loaded with the project active. `OutcomeStore.recover()` reported a clean
`current` journal at cursor 3, and `project_workspace()` showed the linked
intent and its queued work item.

## Result and limits

The pair of stores restored consistently in the same temporary filesystem.
The rehearsal demonstrates the file-copy and application-level validation
steps for the documented local procedure. It did not test power loss, a
different host or filesystem, permissions under another account, backup
retention, or recovery while another writer is active. Operators must still
stop writers and preserve the damaged copy before restoring.
