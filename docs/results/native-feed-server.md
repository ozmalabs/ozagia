# Local worker feed producer (Linux)

Start the foreground producer explicitly with a trusted owner registry and an active project ID. Use an existing owner-only directory with no symlink components. For example, in a shell with a private `XDG_RUNTIME_DIR`:

```sh
ozagia-worker-feed --root /absolute/owner --project demo --socket "$XDG_RUNTIME_DIR/demo.sock"
```

From a separate shell in the source checkout:

```sh
ozagia-workspace --source src/example.py --worker-feed "$XDG_RUNTIME_DIR/demo.sock" --feed-project demo
```

In Code, choose **Worker timeline** and **Watch worker timeline**. The source selection stays in the workspace. The server has no request protocol, external network connection or recording file. It reads the registered project's OutcomeStore through `studio_feed._graph` (linked current work only). Studio hashes identities and excludes prompts, titles and raw worker names. An empty projection is valid.

Each start chooses a fresh random generation. A reader receives the latest complete `ozagia.local` snapshot, then one newline-delimited JSON snapshot per observed graph change. Revisions start at 1 per generation. The default interval between projections is 0.2 seconds (`--interval` accepts 0.1–10); intervening journal changes can coalesce. Use a fresh watch after a restart. Large intervals or expensive projections can exceed the consumer's half-second manual refresh timeout.

The producer validates snapshots against the native reader, with a 256 KiB line limit and 4,096 assignment limit. It accepts up to eight same-UID readers, uses nonblocking writes and drops a stalled reader on send failure. There is no replay queue. Oversized or unavailable projections, changed or revoked registration, and loss of private socket access stop publication. Checks run each projection cycle; already delivered data can remain cached by a reader.

The socket is mode 0600 under a private directory (normally 0700). Existing paths are refused. SIGINT, SIGTERM and normal errors close connections and remove the original socket if still present. After an uncatchable kill, verify the producer has exited before removing a stale socket manually.

## Local verification

`tests/test_native_feed_server.py` starts the CLI as a subprocess with a temporary owner registry and real project journal. It reads through `native_feed.Stream`, checks running → terminal and worker idle after a failed attempt, verifies silence for unlinked work, and archives the project while readers are connected. Additional tests exercise endpoint permissions, replacement, collision, limits and termination.
