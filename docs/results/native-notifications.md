# Native project notifications

`ozagia.native_notifications.controller(root, project_id, *, preferences=None)` takes the trusted local
registry root and an active project ID. Keep the instance while navigating the
inbox. `view()` and `open(row_id)` return native `title` and `rows` dictionaries.
Pass row IDs through unchanged. `back()` returns the inbox from detail and
`None` at the inbox boundary, where the Projects wrapper resumes control. Back
also returns from **Subscriptions** to the inbox.

The inbox shows the latest 50 matching records, newest first, and reports when
older records were omitted. The unread filter and count cover that window.
Opening detail leaves a notice unread. **Mark read** returns to the list.
By default a new controller starts with all notices unread and all categories
subscribed. Every view rechecks the
source, including **Refresh**. The inbox never writes the project journal.

**Subscriptions** follows Refresh and the unread filter. Mute or subscribe to
assignments, blockers, comments, planning and organization, evidence and approvals,
task state, or gates and decisions. Muting applies before the 50-record limit.
Resubscribing can reveal earlier activity. The inbox retains read marks for the
latest 50 records per category, including muted categories. The unread-only
display filter always resets on reopening.

For persistence, pass `preferences=Path(...)` (workspace option
`--notification-preferences DIR`) pointing to an existing absolute
owner-only directory (0700) outside registered repositories and their state
directories. Symlink components are refused. Opening and browsing create no files.
Changing a subscription or marking read atomically saves a 0600 file scoped by a
digest of the owner root, project ID, repository and journal directory. It holds
the scope digest, version, revision counter, muted category keys and read record
hashes. Treat these as private metadata. The directory lock serializes writers;
unsafe files, invalid settings, a replaced directory or a competing update raise
`ValueError` without applying the attempted change in memory. Reopen the inbox
after a competing update. This local option requires POSIX directory locking.

Task notices require an active link, matching project and intent, and current
revision. They cover assignments, blockers and resolutions, comments, planning
changes, evidence references, artifact approvals and task transitions. Gate and
decision notices require a current revision and an intent linked exclusively to
this project throughout its history. Events before the active link are omitted.
Messages identify records, tasks and links by journal sequence. Titles, actor
identities, free text, gate targets, paths and evidence content stay hidden.
These are activity summaries; they grant no authority or verification.

**Projects → Project notifications** includes iteration and estimate changes.
Choose **Open task** on a task notice to inspect the current card when it is
visible in the board's project filters. This leaves the redacted inbox; the
ordinary card exposes details to the trusted operator. Back returns to the
notice and then to the list. Marking a notice read never modifies the task.

The controller pins the active registration and checks it before and after a
validated journal read. A torn tail, invalid journal, changed registration,
rollback or replacement of the observed prefix hides the list and clears detail.
Refresh can recover when the original prefix is available. The prefix check is
session-local and cannot detect changes predating the first view. A stale action
cannot mark a different notice read.

Focused checks: `.venv/bin/python -m pytest -q tests/test_native_notification*.py`
and `.venv/bin/ruff check src/ozagia/native_notifications*.py tests/test_native_notification*.py`.
