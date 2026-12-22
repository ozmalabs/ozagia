# Local project backlog command

`python -m ozagia.project_backlog` is a read-only view of the canonical
`project_backlog` projection. It reads active projects from the owner-local
project registry at the selected root (`--root`, or the current repository
root), and does not infer membership from directories or create grants.

Use `--project ID` to limit scope, `--group-by state|kind` to choose grouping,
and `--state`, `--kind`, or `--query TEXT` for presentation-only filters.
`--json` emits the full projection; default text output includes current work,
descriptions, and existing human fields (assignee, priority, blocker, evidence
references). Missing fields remain missing/null as supplied by the projection.
Terminal control and format characters are escaped in both output formats.

The command does not mutate project registrations, outcome journals, or work.
It adds no scheduler status, assignment, priority, blocker, or authorization
semantics of its own.
