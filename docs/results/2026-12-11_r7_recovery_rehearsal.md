# R7: hosted recovery rehearsal (2026-12-11)

This rehearsal covered the hosted console at `ozagia.hrdwrbob.net`. Its
deployment files are in `~/code/setup/services/ozagia/`. Everything below ran
against copies. The live state was read, but nothing in it was changed.

## What has to survive

| State | Where (host) | Lost if missing |
|---|---|---|
| Access registry, audit log | `/applications/data/ozagia/access/` | Every grant; who did what |
| Gate policy journal and reference copy | same | Assurance levels and run policy. Projects fall back to the defaults. |
| Security keys (`webauthn.json`) | same | Physical approval until keys are enrolled again |
| Run ownership and run requests | same | Site runs become owner-only, and pending requests are lost |
| Attention logs | `/applications/data/ozagia/attention/` | Snoozes and acknowledgements |
| Site-owned journals (5 projects) | `/applications/data/ozagia/journals/` | Goals, work and decisions for those projects |
| Ozagia outcomes journal | `<ozagia>/.ozagia/outcomes/` | Goals, work and decisions for Ozagia |
| OIDC client secret | `/applications/data/ozagia/oidc-client-secret` | Sign-in, until it is re-issued in Authentik |
| Agent service run records | `<ozagia>/.ozagia/agent-service/*.json` | The run history on the site |

Sessions, pending sign-ins, re-authentication grants and WebAuthn challenges
live only in memory. A restart ends them by design.

## Finding: no snapshots cover this state

`zsnapd` snapshots only the top-level `applications` dataset. It does not take
snapshots of `applications/data` or its children, and `applications/data` has
no snapshots at all. Before this rehearsal, the console's owner state had no
copy anywhere. This gap is host-wide: other services under
`/applications/data` appear to be in the same position. It is recorded here
for the owner to decide on.

## Backup

`~/code/setup/services/ozagia/backup_state.sh` writes a gzip tarball of the
state above to `/bulk/backup/ozagia/`. The archive is root-only, has a
`.sha256` file, and the newest 30 are kept. Lock files and the socket are left
out. The first archive was 232 KB.

The script is not scheduled yet. Scheduling it (a root cron entry or a systemd
timer) is a host change that waits for the owner.

## Restore rehearsal

1. The checksum passed.
2. The archive was unpacked into a scratch directory, and the owner state was
   rebuilt under a scratch owner root.
3. These commands read the restored state back:
   - `ozagia access list`: the registry, with Matt as owner on 8 projects plus
     system access;
   - `ozagia access policy show`: the gate policy defaults, with the chain
     verified;
   - `ozagia access keys list`: no keys enrolled.
4. The outcomes journal replayed 422 records and 56 intents. `recover`
   reported `state: current` with nothing truncated, and the file was
   byte-identical to the live journal.
5. A scratch console in token mode on loopback served the restored state.
   `/api/session`, `/api/projects`, `/api/site/summary` and `/api/attention`
   all returned 200.

## Failure drills

| Drill | Result |
|---|---|
| Gate policy reference copy edited to `automatic` | Detected on read. `ozagia access policy repair` rebuilt the copy from the journal, and the level returned to `reauthenticate`. |
| Client secret file missing | The console refuses to start: `cannot read the client secret file`. |
| Identity provider unreachable at start | The console refuses to start: `OpenID Connect discovery failed`. With `restart: unless-stopped` it retries, so the site is down while Authentik is. A possible improvement is to retry discovery in the background and serve a "sign-in unavailable" page in the meantime. |
| Container rebuild and restart | Done several times during R4 and R5. Grants, policy and journals persisted, and everyone had to sign in again. |
| Agent service down | Covered by tests. The Run lens reports the service as unavailable, and nothing starts. |

## Open items for the owner

- Schedule `backup_state.sh` (daily is enough; the state changes slowly).
- Decide on snapshots for `applications/data/*`. This is host-wide.
- Consider background OIDC discovery, so that a brief Authentik outage at
  start does not take the site down.
