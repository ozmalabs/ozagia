# Optional systemd user timer for local calendar imports

These example units periodically import a user-maintained `.ics` export into
the selected canonical Ozagia outcomes journal. The unit hard-codes
`--policy=inspect`: it only records schedule facts and never dispatches work,
notifies anyone, or approves a gate. The timer is not installed or enabled by
the repository or its tests.

The service invokes `calendar-import`, which uses the bounded
`ICSFileSource` snapshot reader: it rejects symlinks, non-regular files,
unexpected owners, oversized files, and a source changed during the read. Only
hashed source/event provenance is retained in the journal.

To try the units manually, install them under
`~/.config/systemd/user/` and create one environment file at
`~/.config/ozagia/calendar-import/<instance>.env`:

```sh
OZAGIA_BIN=/home/you/.local/bin/ozagia
OZAGIA_INTENT=intent-id
OZAGIA_ICS_FILE=/home/you/calendar/export.ics
OZAGIA_SOURCE_ID=calendar-label
OZAGIA_ROOT=/home/you/project
OZAGIA_STATE_DIR=/home/you/project/.ozagia/outcomes
```

Use an absolute executable path. Quote environment-file values that contain
spaces according to systemd's `EnvironmentFile` syntax. The instance name is a
local timer label and does not need to equal the intent ID. `OZAGIA_STATE_DIR`
must point at the same canonical journal used by the rest of that workflow;
do not configure a replica.

Then explicitly reload and enable the timer for the selected label:

```sh
systemctl --user daemon-reload
systemctl --user enable --now ozagia-calendar-import@calendar-inbox.timer
```

To poll once without enabling a timer, start the service instance manually.
The timer schedules imports only. An independently configured supervisor must
still apply policy, evaluate due occurrences, enforce approval, and dispatch
any work. This unit does not establish the Stage 4 exit, a provider connection,
an installed production service, or a named-approver route.

## Optional advisory-timeout catch-up timer

`ozagia-advisory-timeout-scan@.service` and its persistent five-minute timer
scan one bounded page of due occurrences in the same canonical journal. The
operator supplies an occurrence-to-work JSON object and one timeout duration.
Only mapped `notify` occurrences whose timeout elapsed receive a durable
`hold`; `inspect` and `proceed` items are left alone. It does not send or retry
notifications, start work, resolve gates, or authorize effects. A machine
restart resumes on the next persistent timer activation, and an already
reevaluated occurrence is omitted on later scans.

Install the units as for calendar imports and create an environment file under
`~/.config/ozagia/advisory-timeout/<instance>.env`:

```sh
OZAGIA_BIN=/home/you/.local/bin/ozagia
OZAGIA_INTENT=intent-id
OZAGIA_WORK_MAP_FILE=/home/you/.config/ozagia/advisory-timeout/work-map.json
OZAGIA_TIMEOUT_MS=3600000
OZAGIA_ROOT=/home/you/project
OZAGIA_STATE_DIR=/home/you/project/.ozagia/outcomes
```

`work-map.json` is a JSON object such as `{"review-2026-12-10":"review-work"}`.
Protect it as local operator configuration. The service uses `PrivateNetwork`
and only appends timeout holds to the configured journal. Enable it explicitly:

```sh
systemctl --user daemon-reload
systemctl --user enable --now ozagia-advisory-timeout-scan@review.timer
```

This supplies a local persistent catch-up path for conservative advisory
holds. It does not satisfy the complete Stage 4 exit: named-human delivery,
provider-backed calendar rescheduling, gate verification, and reconstruction
of all unattended actions still need end-to-end evidence.

## Optional ICS-to-loopback notification timer

`ozagia-calendar-notify-supervise@.service` and its persistent five-minute
timer import one bounded user-owned ICS snapshot, scan up to the configured
number of due `notify` occurrences from the canonical journal, and send only
the occurrences with an explicit route. Each route maps an occurrence ID to
one existing work ID, one local ntfy topic, a title, and a message. The
supervisor journals a `hold` and one notification intent/result per schedule
revision. It never starts work, creates attempts/effects, or resolves gates.
Each activation omits schedule revisions with a durable notice or a conflicting
reevaluation from the pending page, and reports counts for `already_handled`
and `uncertain` items. Their detailed receipts and timeline remain in the
canonical journal. Unrouted occurrences are counted as `unmapped` without
occupying a page or being marked handled, so adding a route later can make them
eligible. Uncertain delivery is never retried. Rescheduling creates a new
schedule revision with a distinct notification identity.

The service unit fixes the ntfy origin to IPv4 loopback and reads only its
port from `OZAGIA_NTFY_PORT` (normally `8123`). The notifier rejects
non-loopback origins, ignores proxy settings, and refuses redirects. The unit
also requests an IPv4/IPv6 loopback-only `IPAddressDeny/Allow` filter.
Unprivileged `systemd --user` managers can warn that they cannot apply this
filter; in that case the adapter's fixed loopback URL is the active guard, not
an OS-enforced network boundary. Use a manager/runtime that supports these
directives or another enforced network boundary when OS-level egress
restriction is required.

Message caching is disabled by default (`Cache: no`). After a publish response
is lost, reconciliation is possible only when the exact ntfy message remains
in the local server's JSON cache. To opt in, set
`OZAGIA_NTFY_CACHE_MODE=server-default` in the protected instance environment
file and configure the loopback ntfy server with a short cache duration (for
example, five minutes). This stores message bodies in that local server for
its configured retention window. `calendar-notification-reconcile` performs a
read-only exact-ID lookup and verifies topic, timestamp, and the journaled
content digest before recording a TTY-confirmed server observation. If caching
is disabled, the message has expired, or any field differs, reconciliation
fails closed and leaves the notification uncertain. The observation proves
that ntfy retained the exact message; it does not prove subscriber receipt or
human response.

Prepare user-only configuration and copy the example units:

```sh
install -d -m 700 ~/.config/ozagia/calendar-notify ~/.config/systemd/user
cp examples/systemd/user/ozagia-calendar-notify-supervise@.service \
   examples/systemd/user/ozagia-calendar-notify-supervise@.timer \
   ~/.config/systemd/user/
```

Create `~/.config/ozagia/calendar-notify/review.env` with absolute paths:

```sh
OZAGIA_BIN=/home/you/.local/bin/ozagia
OZAGIA_INTENT=intent-id
OZAGIA_ICS_FILE=/home/you/.config/ozagia/calendar-notify/team.ics
OZAGIA_SOURCE_ID=team-calendar
OZAGIA_ROUTES_FILE=/home/you/.config/ozagia/calendar-notify/routes.json
OZAGIA_DEFAULT_TIMEZONE=Australia/Melbourne
OZAGIA_LIMIT=100
OZAGIA_NTFY_PORT=8123
# Optional: server-default enables local cache-based receipt reconciliation.
OZAGIA_NTFY_CACHE_MODE=disabled
OZAGIA_ROOT=/home/you/project
OZAGIA_STATE_DIR=/home/you/project/.ozagia/outcomes
```

Create `routes.json` as a JSON object. Obtain each `occurrence_id` from the
canonical `calendar-due` projection after importing the calendar with
`--policy notify`; configure routes before its due time:

```json
{
  "ics-0123456789abcdef0123456789abcdef0123456789abcdef": {
    "work_id": "review-work",
    "topic": "local-review",
    "title": "Review scheduled work",
    "message": "A review item is due."
  }
}
```

Keep the message free of secrets or sensitive task content. The journal stores
only its digest and local ntfy receipt metadata; the environment file, ICS
snapshot, and route file contain local configuration and message text. Protect
them and keep the service's route directory read-only:

```sh
chmod 600 ~/.config/ozagia/calendar-notify/review.env \
  ~/.config/ozagia/calendar-notify/routes.json \
  ~/.config/ozagia/calendar-notify/team.ics
```

`OZAGIA_ROOT` and `OZAGIA_STATE_DIR` must select the same project and canonical
outcomes journal used by the other Ozagia surfaces. Never configure a replica.
The service reads the ICS and route files from the protected directory and
cannot modify them. A page is deliberately bounded to 100 new notifications.
If it reports `has_more=true`, a timer's next activation starts at the
beginning and advances because durable notices and conflicting reevaluations
are omitted; no second continuation store is needed. For immediate continuation
of the same snapshot, pass `next_after_occurrence_id` and `snapshot_seq` to the
CLI. Unmapped occurrences remain eligible if an explicit route is added later.

Validate, reload and explicitly enable a selected timer only when ready:

```sh
systemd-analyze verify \
  examples/systemd/user/ozagia-calendar-notify-supervise@.service \
  examples/systemd/user/ozagia-calendar-notify-supervise@.timer
systemctl --user daemon-reload
systemctl --user enable --now ozagia-calendar-notify-supervise@review.timer
```

These are examples only; the repository does not install or enable them. A
temporary-root integration test stages, verifies and removes the units, then
runs the service's configured command against an ephemeral loopback ntfy
fixture. This is a local notification route, not named-human verification or
an authenticated approver flow. It does not by itself establish the Stage 4
exit.
