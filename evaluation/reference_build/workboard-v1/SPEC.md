# Workboard v1

Build an offline Python 3.12+ project and work-item service using only the standard library. A single SQLite database is shared by a JSON CLI and a loopback HTTP service. Choose your own internal architecture. Ship source, usage instructions in `README.md`, and developer tests under `tests/`, runnable with `python -m unittest discover -s tests`. The benchmark starts with this spec only.

## Public interface

From the project root, run `python -m workboard --db PATH OPERATION`. Except for `serve`, supply one JSON object on stdin (an empty object suffices where no inputs are needed). Print one JSON value and a newline to stdout. Success exits 0. Invalid requests, missing resources, and conflicts exit nonzero with `{"error":{"code":"invalid|not_found|conflict"}}` on stdout; the error may include a message.

`serve --port PORT` binds `127.0.0.1`. `POST /v1/OPERATION` accepts the same JSON and returns the same value with status 200; `invalid`, `not_found`, and `conflict` map to 400, 404, and 409. Malformed JSON is invalid. Concurrent clients may use the same database. Do not require authentication, third-party dependencies, or network calls beyond the listener.

| Operation | Input | Successful output |
| --- | --- | --- |
| `project-add` | `id`, `name` | Project object `{id,name}` |
| `item-add` | `id`, `project`, `title`, `priority` | Item `{id,project,title,priority,state,dependencies,evidence}` |
| `depend` | `id`, `requires` (item ID) | Updated dependent item |
| `transition` | `id`, `state` | Updated item |
| `evidence-add` | `id`, `text` | Updated item |
| `list` | `project`; optional `state`, `ready` (boolean) | Array of items |
| `export` | `{}` | Snapshot `{version:1,projects:[...],items:[...]}` |
| `import` | Snapshot as above, or version 0 below | The resulting version 1 snapshot |

## Behavior and invariants

- IDs match `[a-z][a-z0-9-]{0,31}`. Project IDs are unique; item IDs are globally unique. Names, titles, and evidence are nonblank strings. Priority is an integer 1–5 inclusive, excluding booleans (1 is highest). A duplicate ID is a conflict. Referencing a missing project or item is `not_found`.
- New items are `todo`, with empty dependencies and evidence. States are `todo`, `doing`, `done`. Only `todo → doing → done` is legal. Starting or finishing requires every prerequisite to be done; finishing additionally requires at least one evidence entry. Illegal transitions are conflicts. Evidence may be appended in any state and preserves insertion order.
- Dependencies are same-project edges, with no self-links, duplicates, or cycles. A `todo` item is the only kind that can gain dependencies. Violations are conflicts. Item dependency IDs are sorted lexicographically.
- `list` sorts by priority ascending then ID ascending. `ready:true` selects `todo` items whose prerequisites are all done; `ready:false` applies no readiness filter. Combine it with the optional state filter. For a missing project return `not_found`.
- Export sorts projects and items by ID. Import replaces all data atomically, even into a nonempty database. Validate before replacing: malformed schema/values, dangling references, cycles, illegal active/completed states, and completed items without evidence are `invalid`. Version 0 has the same fields except items use a boolean `done` instead of `state`, and omit `evidence`. Restore done items as `done` with evidence `["Imported legacy completion"]`, and others as `todo` with empty evidence. Export always emits version 1.
- Successful writes persist across process restarts. Concurrent conflicting writes produce one valid outcome rather than duplicates or lost updates. Errors leave the database unchanged. JSON input fields are required as listed except where marked optional.

The acceptance verifier runs from outside the submitted checkout. It checks the CLI and HTTP behavior, cross-interface persistence, migration, error handling, and concurrent writes. Internal module names beyond the `workboard` entry point, storage layout, and implementation style are up to you.
