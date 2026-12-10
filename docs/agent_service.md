# Ozagia agent service

`ozagia agent-service` runs the same local request workflow as `ozagia agent`, without
depending on a terminal connection. The service owns active work and writes a
bounded session history under the repository's Ozagia state directory. There is
one active turn per service. A disconnected client does not cancel it. A service
crash does not replay the turn: the previous running session is shown as
interrupted so an operator can reconcile the outcomes journal before retrying.

## Start and reconnect

Run **`ozagia`** from an interactive terminal to start the repository's local
service if needed and open its TUI. The service stays up after the TUI exits.
If startup fails, the CLI points to `agent-service/startup.log` in the Ozagia
state directory. Redirected I/O and `TERM=dumb` do not auto-start the service.
If an older service is already running and fails the workspace compatibility
check, drain and stop it before restarting.

For manual control or supervision:

```sh
ozagia agent-service serve --root /absolute/path/to/repository
ozagia agent-service status --root /absolute/path/to/repository
ozagia agent-service submit 'Review the repo and build a project plan' --root /absolute/path/to/repository
ozagia agent-service session --session SESSION_ID --root /absolute/path/to/repository
ozagia agent-service tui --session SESSION_ID --root /absolute/path/to/repository
```

The socket is Unix-only and owner-only. Use one state directory per repository
when overriding `OZAGIA_STATE_DIR`. No HTTP listener or inbound mesh endpoint
is opened. `submit` returns a session ID immediately; reuse it with `--session`
for another request or with `cancel` to stop the active turn. Interactive
confirmations fail closed. `ozagia agent-service tui` opens the full-screen client
against the service, and regular `ozagia agent` uses the service when its socket
exists. In the service TUI, **Ctrl+D** detaches, whereas **Esc** asks the service
to cancel the active turn. Reopen with `--session` to see the same turn and
reports. The session ID is returned by `submit` and shown as `active_session`
in `status` while a turn is running.

To pause an active pilot at a checkpoint, drain first, cancel the active session
if it should not finish, and wait for the service to become idle. Inspect the
saved session, worker transcripts and Git diff before resuming. `resume` reopens
admission; submit a continuation with the same session ID and checkout to start
a new turn, not to replay the interrupted backend turn. The service retains
recent worker records and edit summaries across turns. An edit report records
agent activity; it is not proof that the change is correct or tests passed.
Use `submit --timeout-seconds N` for a service-owned time limit (1–3600 seconds)
that still applies after the client detaches. A time limit requests cancellation;
it does not roll back edits.

For persistence across logouts, run `serve` under a user service supervisor.
For example, with systemd, put a unit in `~/.config/systemd/user/` with these
settings (replace the absolute paths):

```ini
[Service]
ExecStart=/home/you/.ozagia/bin/ozagia agent-service serve --root /path/to/repository --opencode /path/to/opencode
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
```

Enable it with `systemctl --user enable --now NAME.service`. Starting after
logout or boot depends on the host's user-service/linger policy.

## Upgrade without dropping active turns

1. Run `ozagia agent-service drain` for the repository. New turns are refused;
   the active one can finish. Check `ozagia agent-service status` until
   `active_session` is `null`.
2. Run `ozagia agent-service stop`. Retain the prior installed release and back up
   the stopped repository state directory (including the outcomes journal).
3. Run the existing `ozagia self upgrade` command, or use the package manager
   that installed Ozagia. Restart the service with the same root and state
   directory and verify `status` and a saved `session`.
4. If the new release is unhealthy, stop it and restart the previous release.
   If the new release wrote incompatible state, restore the stopped backup
   before restarting the old release. This procedure does not perform automatic
   state migration or rollback.

The response advertises protocol and package versions. Incompatible protocol
requests are refused rather than silently interpreted differently.

## Ozma mesh boundary

`ozagia agent-service mesh` reads the existing Ozma flight view on every request.
It reflects current local identity mappings and mesh state, not remote-host
discovery or permission to run on another system. The production Ozma bridge
still lacks an approved network shim. Until that exists, the service neither
advertises a remote endpoint nor sends work, source, or session state to peers.
Multi-host routing needs verified peer identities and capabilities, an
authenticated transport, and revision/lease fencing against the canonical
journal. See [Ozma mesh](ozma_mesh.md).
