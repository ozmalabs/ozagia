# Local notification delivery

Run `ozagia-notify` independently of the native workspace. It reads one active
project from the trusted owner registry. Use the same absolute, existing,
owner-only directory (mode `0700`, no symlinks) as the workspace's
`--notification-preferences`. Keep it outside registered projects and their
state directories. Use local filesystems with POSIX locking.

```sh
ozagia-notify --root /srv/owner --project launch \
  --notification-preferences "$HOME/.local/share/ozagia-notifications" \
  --polls 60 --interval 30 --limit 20 &
```

The shell backgrounds this example. The command installs no service, makes no
network connections and sends no desktop alerts. A normal run writes only
JSON lines to stdout, in journal order. An idle poll prints nothing.

```json
{"category": "blockers", "label": "Blockers", "sequence": 4}
```

Only the fixed category key, category label and journal sequence are exposed.
The sequence can reveal gaps and activity volume. Keep the output private.
Exit codes: `0` finished, `1` unavailable source, unsafe settings, cursor or
I/O failure, `2` invalid arguments, `130` interrupted. Errors omit diagnostics
to avoid disclosing local data.

- Defaults: one immediate poll, 30 seconds between polls, 50 lines per poll.
  Integer ranges: 1–1440 polls, 1–3600 seconds, 1–50 lines. Each poll validates
  the journal using the inbox controller; the line limit bounds delivery, not
  the size of the journal replay.
- The first run includes existing eligible history, oldest first. Later runs
  resume the backlog. Each poll reloads subscriptions (all enabled initially).
  Muted events passed by the cursor stay skipped. Inbox read receipts have no
  effect on delivery and are never changed.
- A separate `delivery-*.json` file (mode `0600`) binds the owner and project
  to the repository and state directory. It records both delivery progress and
  the last observed journal head, including pending records. A torn journal,
  rollback, divergent history, remap or invalid cursor stops delivery.
  The private directory is trusted: deleting the cursor between runs starts
  over, and restoring an older valid cursor can replay events.
- Output is flushed before atomic checkpoint replacement. A crash or failed
  write can repeat a batch. Use one consumer per project and directory; a
  running poller stops if another consumer changes its checkpoint.
