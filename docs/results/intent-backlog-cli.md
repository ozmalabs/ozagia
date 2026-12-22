# Local project backlog command

`python -m ozagia.project_backlog` is a read-only view of the canonical
`project_backlog` projection. It reads active projects from the owner-local
project registry at the selected root (`--root`, or the current repository
root), and does not infer membership from directories or create grants.

Use `--project ID` to limit scope and `--group-by state|kind|assignee|priority|blocked`
to choose grouping. Combine `--state`, `--kind`, `--query TEXT`, `--assignee`,
`--priority` and `--blocked` or `--no-blocked`. A recorded human blocker or an
unmet dependency counts as blocked. Absence of either does not imply approval.

```sh
python -m ozagia.project_backlog --blocked --group-by assignee
python -m ozagia.project_backlog --assignee person:ava --priority urgent --json
```

`--json` includes matching groups and coverage metadata, omitting the raw
unfiltered intent lists. An empty assignee group key means unassigned. A
journal change between reads withholds that project's rows until refresh.
Default text output includes current work,
descriptions, and existing human fields (assignee, priority, blocker, evidence
references). Missing fields remain missing/null as supplied by the projection.
Terminal control and format characters are escaped in both output formats.

The command does not mutate project registrations, outcome journals, or work.
It adds no scheduler status, assignment, priority, blocker, or authorization
semantics of its own.
