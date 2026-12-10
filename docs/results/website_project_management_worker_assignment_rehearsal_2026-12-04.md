# Project worker-assignment browser rehearsal

Date: 2026-12-04. Firefox 153 headless drove the loopback console against a
disposable repository and outcomes journal. An intent, active project link and
queued work item were prepared in that disposable store before opening the
browser.

## Workflow exercised

1. Opened Projects and reviewed the current-revision work item.
2. Queued a worker assignment with `worker-codex` and
   `assignment-browser-1` through the project UI.
3. Reopened the intent details and confirmed the assignment references were
   visible with the queued attempt.
4. Started the existing queued attempt through the project UI.
5. Replayed the canonical journal and confirmed the attempt was running with
   the same worker and assignment references.

The journal cursor advanced from 3 to 5 for the queue and start events. The
rehearsal did not launch a worker, call a model or perform an external effect.
The browser accepted its confirmation prompt; no terminal evidence or gate
confirmation was involved.

## Limits

This verifies the local project UI and canonical worker-assignment operations
on disposable data. It does not provide a human assignee, team identity,
automatic worker dispatch, assignment cancellation/replacement policy, or
production authorization. The worker and assignment references were supplied
by the operator and are opaque Ozagia references.
