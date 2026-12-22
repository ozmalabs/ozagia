# G45 Studio cursor

`python -m ozagia.studio_cursor --root OWNER --project ID --once` drains complete
events from the explicitly registered project's OutcomeStore journal into the
owner-only SQLite database `OWNER/.ozagia/studio/ID.cursor.sqlite3` (subject to
the configured state directory). `--watch` runs continuously
and uses `JournalWatch` for append/replacement notifications with bounded polling.

The event table stores the registered project, sequence and event kind. The
cursor also records the binding and chain head. Payloads,
intent/attempt identifiers, and actor/private identifiers are not copied. Each
batch and its sequence cursor commit atomically. A restart verifies the active
registration binding and the full journal prefix through the saved cursor;
truncation, prefix edits, incomplete tails, or registration revocation fail closed.
The journal is verified in full on each scan, with up to 500 events per commit.
The cursor retains event metadata for the entire registered journal, including
unlinked intents, and survives archive. This owner-local history is separate
from Studio's filtered, sampled graph feed. Do not distribute the database.
No discarded source history is reconstructed.

Verification: `python -m pytest -q tests/test_studio_cursor.py`.
