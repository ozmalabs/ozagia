# Studio event graph

`python -m ozagia.studio_events --root OWNER --project ID [--once]` publishes
the durable redacted cursor as `OWNER/.ozagia/studio/events/ID.json`. It
drains `ID.cursor.sqlite3` before each observation. The snapshot
contains only bounded recent events belonging to intents currently linked to
the registered project. Nodes expose stable sequence-based IDs, sequence and
event kind; links indicate observed order. Journal payloads, intent identifiers,
actors and other private fields are never copied to the Studio file.

The publisher validates the active registration, workspace snapshot and every
cursor row against a verified journal scan before emission. Revisions persist
across publisher restarts, unchanged snapshots renew their file lease without
changing revision, and stopping a continuous publisher removes its output.

Pass the resulting file to Studio with `--live PATH`. A second `--live` file
can show the current operational graph alongside it. Only the last 500 linked
events are displayed. Omission counts describe the clipped linked history.
The project ID is visible, and sequence gaps can reveal intervening activity.
Use an owner-approved audience. Edges mean observed order, not causality.
Each refresh rechecks the complete journal and cursor. An inconsistent read
caused by a changed journal head is retried up to three times. Persistent
inconsistency stops the publisher and removes the file; restart after the source stabilizes.

## Disposable multi-project exercise

`python scripts/qualify_studio_fleet.py --workers 256 --seconds 90` kept 256
asyncio attempts active in eight isolated journals. Each round added work and
checked both the event and worker projections, including revision advancement
on publisher restart. A local run completed 62 rounds and reported zero running
attempts after cleanup. This exercises local storage and projection with test
data. It does not establish sustained production or inference capacity.

For G74, `python scripts/qualify_studio_fleet.py --workers 256 --seconds 7200`
runs with eight disposable journals for two hours. Long runs space observations
to a maximum of 240 rounds. The JSON report includes projection durations and
process peak RSS (KiB on Linux). Keep `OZAGIA_STATE_DIR` unset. For separate
source withdrawal and recovery checks, run `node graph/soak.mjs 7200` from a
built Studio checkout. Both exercises generate synthetic load.

The journal report identifies the platform RSS unit, elapsed time, project
count, observed running count on each round and the time spent publishing
linked events separately from current worker projections. The fixture checks
sequence continuity after clipping older linked records. To run both exercises
in a single user service, see `tools/run_endurance.py` in Studio.
