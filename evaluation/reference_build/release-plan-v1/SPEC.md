# Release Plan v1

`python -m releaseplan MANIFEST [--target ID ...] [--jobs N]` prints one
JSON object: `{"batches": [["task-id", ...], ...]}`. It computes the plan
without executing tasks or modifying the manifest. With no targets, plan
all unfinished tasks. With targets, plan only those tasks and their
transitive prerequisites. A completed task is never queued, but traversing
its prerequisites still includes any unfinished prerequisites.

The manifest is a JSON object with a `tasks` array. Every task has a unique
nonempty string `id` and a `requires` array of distinct task IDs. Optional
`priority` is an integer (not a boolean), defaults to 0, and sorts smaller
values first; use ascending ID to break ties. Optional `done` is a boolean
and defaults to false. Reject unknown dependencies and cycles anywhere in
the manifest, even outside the requested targets. Unknown targets are errors.

Each batch selects up to `--jobs` tasks whose prerequisites are completed or
in earlier batches. Recompute readiness between batches: a task cannot be
in the same batch as an unfinished prerequisite. `--jobs` defaults to 2
and must be positive. An empty plan has no batches.

An invalid manifest or unknown target exits with status 2 and writes an
error to stderr, with no stdout. An unreadable manifest exits with status
2 as well. Keep developer tests discoverable with `python -m unittest
discover -s tests`.
