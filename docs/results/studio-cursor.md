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
New databases and detected replacement/rotation use full journal validation. Once
a durable cursor has a verified byte-offset anchor, later appends are validated
incrementally after rehashing the prior bytes in bounded chunks. Prefix I/O is
linear in journal length; only new records require JSON parsing and semantic
validation (canonical encoding, record envelope/hash, sequence and chain
continuity), in batches of up to 500 events per commit. The database transaction
atomically advances both the redacted rows and the byte offset. A malformed or
incomplete append, changed file identity, truncation, prefix edit, or revocation
fails closed; concurrent appends are picked up on the next bounded pass.
The cursor retains event metadata for the entire registered journal, including
unlinked intents, and survives archive. This owner-local history is separate
from Studio's filtered, sampled graph feed. Do not distribute the database.
No discarded source history is reconstructed.

Verification: `python -m pytest -q tests/test_studio_cursor.py`.
