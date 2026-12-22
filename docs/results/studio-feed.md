# Local Studio feed publisher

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
