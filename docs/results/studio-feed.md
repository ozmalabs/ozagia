# Local Studio feed publisher

Add `--watch` for Linux journal wakeups. The publisher watches the registered
OutcomeStore journal directory for changes, then rechecks registration and
projects the current view. The configured interval still bounds idle checks;
unsupported or missing watches use polling. Several appends can coalesce into
one observation. The Studio reader continues sampling the output file.

Worker metrics are counts of visible current-revision attempts assigned to the
worker: `running`, `queued` and `attempts` (including terminal attempts).
`--resources` emits projection wall time, publisher CPU time and Linux process
peak RSS as JSON on stderr. These describe the publisher process only. No
worker memory or CPU utilization is inferred from attempt counts.

`--once --workload` also prints a separate revision-bound workload envelope
on stdout for Studio's **Bind workload**. Use the snapshot created by the same
invocation. The [registered SDK draft](https://github.com/ozmalabs/ozma-sdk/blob/7ed3edf/docs/graph-workload-v1.md)
caps envelopes at 4,096 records; production lifecycle qualification remains open.

## Multi-source and fleet verification

Run one publisher per project and pass each file as a separate `--live PATH`
argument to Studio. All inputs must be fresh and share a permitted audience.
The [durable cursor](studio-cursor.md) and [runner measurements](provider-metrics.md)
are separately opt-in. Neither copies private payloads into graph files.

Run `python scripts/qualify_studio_fleet.py --workers 256` in an installed
Python 3.11+ environment with `OZAGIA_STATE_DIR` unset. In a disposable run,
256 asyncio tasks registered attempts across eight real OutcomeStore journals
and waited at a barrier. One-shot projections counted 256 running, then zero
after intentional test failures. Both reads had 776 nodes and 768 edges;
the eight projections took 0.103 and 0.118 seconds respectively. These are
local sample timings, excluding worker creation and journal mutation. No models
were invoked. Production load, network latency and long-duration resource use
require separate qualification.

Run in an installed Ozagia environment on a trusted, single-user POSIX host:

```sh
python -m ozagia.studio_feed --root /path/to/owner --project demo --interval 2
```

In another terminal from the Studio checkout, use the same registered ID and
the actual state directory if configured differently:

```sh
npm --prefix graph ci --ignore-scripts
npm --prefix graph run studio -- --live /path/to/owner/.ozagia/studio/demo.json
```

Open the private URL and press **Connect live**. Do not share the link or
forward the port. Choose **Compare** for two layouts. Select an entity in
either view to inspect it. Stop the publisher with Ctrl+C.

This is an explicitly local operator process; it does not add a public route or
listener. It writes an atomic Studio Snapshot (`source`, safe-integer
`revision`, `aperture`, and `graph`) to `OWNER/.ozagia/studio/ID.json` after
checking the owner's active project registration and obtaining a consistent
`project_workspace` view. A per-project `flock` prevents concurrent publishers.
The persistent revision counter is in a private sibling state file. The default
interval is two seconds (allowed: 0.1 to 10 seconds). Unchanged samples renew
the file timestamp without advancing revision. Normal shutdown removes the
snapshot; `--once` leaves it for offline import. Live readers clear after a
15-second freshness timeout if the publisher dies without cleanup.

Only linked intents, current work, current attempts, dependencies and worker
references are included. The project ID and state values are visible. Node
identities are pseudonymous, not anonymous. Descriptions, names, prompts,
evidence, journal paths and repository paths are not forwarded. Missing
registration or an unavailable/inconsistent workspace fails closed.

Run `python -m pytest -q tests/test_studio_feed.py` for disposable project,
contention, restart, stale-source and revocation checks. A Firefox check with
a disposable registration observed four records, three links, a running to
idle transition, then a cleared view after archive. This is a sampled local
projection. Omitted counts are unknown, and worker states describe visible
attempts rather than independent process health. It is not an OIDC service.

## Resuming sampled observations

The local Studio feed publisher writes its current admitted snapshot to
`.ozagia/studio/<project>.json`. Continuous publishers also maintain
`<project>.json.history`, a newline-delimited sequence of complete snapshots.
The history is updated atomically before the current snapshot, contains only
changed graphs, and is bounded to 32 snapshots and 10 MiB. Each snapshot keeps
the publisher generation, so clients can resume history without confusing
snapshots from different publisher runs. One-shot publication intentionally
does not create history. History and current output are removed when a
continuous publisher exits, fails, or loses the project registration.

The publisher checks registration identity on each poll so a rebind cannot
continue exposing data from the previously registered project.
