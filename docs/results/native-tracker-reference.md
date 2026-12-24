# N8 · Local issue tracking comparison · 2026-12-24

**Passed the scripted comparison.** Both systems retained the assignee and
`Launch` milestone when the deadline moved from January 8 to January 15, 2027.
Both returned four changes. At comparison time the Projects demo limited task creation to a
dependent follow-up, showed a milestone name without a milestone summary and
left creation details out of the card's human history.

**Follow-up:** added reviewed free-title task creation, visible milestone totals,
creation actor and time, UTC history timestamps and previous → new due dates.
Reran the native portion with the stronger assertions. The Gitea run below
predates those changes. Milestone grouping still lacks Gitea's independent
milestone lifecycle.

## What the run showed

The test used the Projects `demo_controller` and a real, private Gitea
repository. The demo editor and Ada created **Check delivery after review**
and assigned it to the demo reviewer and Bea, respectively. Bea had write
access and performed the final Gitea reads. The demo stayed in one session.

| Step | Projects demo | Gitea Issues REST v1 |
| --- | --- | --- |
| Create | `review` → Add dependent task → Create. The preview supplied a fixed title. The new task was queued, unassigned and waiting for `review`. Human change history said “No human changes”. | `POST /issues` with the title → 201, #1 open and unassigned. The issue returned Ada and `created_at`. No dependency was supplied. |
| Assign | Preview and approve `assign:reviewer`; the card showed `oidc:reviewer@https://example.invalid`. | `PATCH /issues/1` with `assignees: ["bea"]` → 201. Bea read back her login as the sole assignee. |
| Schedule | Preview and approve `milestone:Launch` and each due date. The final Timeline row read `2027-01-15 · Launch · Check delivery after review`. | `POST /milestones` → 201, then `PATCH /issues/1` with milestone ID 1 → 201. `GET /milestones/1` → 200, open, one open issue. Both `POST /issues/1/deadline` calls returned 201; local noon became `23:59:59+11:00` on each requested day. |
| Inspect history | Newest first: #13 and #12 `due_date_set` (Jan 15, Jan 8), #11 `milestone_set`, #10 `person_assigned`. All showed the editor and new value. | `GET /issues/1/timeline` → 200. Oldest first: `assignees`, `milestone`, `added_deadline` (`2027-01-08`), `modified_deadline` (`2027-01-15\|2027-01-08`). All showed Ada and timestamps. |

Routes are relative to `/api/v1/repos/ada/launch`. Projects **Timeline** is a
schedule; **Human change history** is the counterpart to the Gitea issue
timeline. Neither change list included creation. The demo history rows showed
sequence numbers without timestamps, and reconstructing a reschedule required
reading two rows. Gitea included the new and previous dates together. The demo
exposed a milestone field on the task; Gitea exposed a separate record with
identity, state and counts. These observations concern the displayed fields
and API responses only. The run did not test dependency support in Gitea,
cross-zone behavior, restart, notifications, GUI usability or accessibility.
N8 human review and release sign-off remain open.

## Reproduce from the ozagia checkout

Tested on Linux amd64 with Python 3.14.8, editable ozagia 0.1.5.dev0,
Git 2.43.0 and official Gitea 1.25.4 (Go 1.25.6, SQLite). The binary matched
the [vendor SHA-256](https://dl.gitea.com/gitea/1.25.4/gitea-1.25.4-linux-amd64.sha256)
over HTTPS; no separate signature verification was performed.

```sh
set -eu
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
curl -fsSL https://dl.gitea.com/gitea/1.25.4/gitea-1.25.4-linux-amd64 -o "$d/gitea"
echo "a3031853e67c53714728ef705642c9046a11fb0ea356aff592e23efe6114607d  $d/gitea" | sha256sum -c -
chmod 700 "$d/gitea"
TMPDIR="$d" .venv/bin/python scripts/native_tracker_reference.py "$d/gitea"
TMPDIR="$d" .venv/bin/python -m pytest -q tests/test_native_projects*.py
```

The comparison assertions and 37 Projects tests passed. Only binary acquisition
and checksum lookup require external access. The runner reuses the
[forge helper](../../scripts/native_forge_reference.py), which checks the
pinned digest before execution, binds to `127.0.0.1` on an ephemeral port and
disables SSH, registration, Actions and external avatars. Temporary accounts
use random throwaway passwords. No existing credentials or project data are
needed. Both fixtures clean up on exit; the shell trap removes the binary.
