# Selected Code: local worker feed

On Linux, select an existing trusted producer and its expected project ID:

```sh
ozagia-workspace --source src/example.py --section code \
  --worker-feed "$XDG_RUNTIME_DIR/studio/workers.sock" --feed-project demo
```

Open **Worker timeline → Watch worker timeline** for Qt updates, or **Refresh worker timeline** for one bounded read. In the terminal press `r` to start and collect checks. Opening Code or printing `--json` does not connect. `--recording` remains a separate, mutually exclusive option. With a registry, the active `--project` must match `--feed-project` and the workspace rechecks registration before ticks. Without a registry the operator supplies the trusted association between selected files and project. Samples describe project activity; they do not establish symbol attribution.

## Producer contract

The operator supplies an AF_UNIX/SOCK_STREAM listener. Use an absolute path without symlinks or `..`, a private directory (0700), and a private socket (0600), both owned by the effective user. The client checks the peer UID with `SO_PEERCRED`, connects via a pinned `/proc/self/fd` inode, and checks ownership, permissions and socket identity during reads. A same-user producer must still be trusted. The observer sends no request, acknowledgment, source, or credentials. It creates no files and uses no network service.

Send one UTF-8 full Studio snapshot per LF-terminated line, starting immediately on accept. The existing scoped `ozagia.local` and `ozagia.projects` snapshot checks apply. For example, an empty initial snapshot is:

```json
{"source":"ozagia.local","revision":7,"aperture":{"id":"project:demo","scope":"linked-current-work","generation":1,"stale":false,"omittedNodes":0,"omittedEdges":0},"graph":{"nodes":[],"edges":[]}}
```

Send subsequent full revisions in order. No delta stream or recording envelope is accepted. After the first snapshot, the source and generation are pinned. An identical latest revision is harmless. Rollback, conflicting history, missing revisions, stale or incomplete graphs, malformed records and disconnects leave the last published window intact. A rejected batch closes the stream; watch retries after at least one second. Reconnects must resume at the last accepted revision or its successor. The client cannot request replay. **Reload selected files** explicitly resets the cursor and source selection. A quiet socket supplies no proof of freshness; there is no heartbeat.

## Limits and checks

One background read at a time, no job queue. Watch receives at most 64 KiB per check and parses at most 16 lines per batch. Lines are limited to 256 KiB plus LF; partial lines expire after five seconds on a subsequent check. Manual refresh waits up to 500 ms for input. Recent history retains at most 128 revisions and 4,096 assignments, evicting whole revisions. Stop, navigation, replacement and close discard pending work. Only the workspace thread publishes a matching result. Raw labels and details stay out of the view.

```sh
OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python -m pytest -q -rs \
  tests/test_native_feed.py tests/test_native_timeline_worker.py tests/test_native_selection.py \
  tests/test_native_code_refresh.py tests/test_native_workspace.py
```

The feed tests launch a separate Python producer on a private Unix socket for manual refresh and Qt timer/render checks. The producer verifies EOF without client data. Other cases exercise fragmentation, bursts, revocation, changed socket permissions and identity, bounded history, gap recovery, stale actions and discarded results. This tests the socket protocol with synthetic Studio records; no deployed Studio daemon is required.
