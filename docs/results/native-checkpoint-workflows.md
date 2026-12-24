# Native session checkpoints: grammar and ledger

In the disposable Sessions rehearsal choose **Start session**, replace the
draft with `Total ledger`, submit the edit and confirm the reviewed request.
The composer and Start row advertise this phrase. Existing rows and their
order are unchanged. The whole request must match (case insensitive, after
trimming); additional arguments select the existing grammar rehearsal.

1. Check that the permission names `ledger.txt`. **Allow once** totals the
   whole file. **Allow once and checkpoint** instead sums `125`, `-40`,
   `+15` and stops with a balance of 100 after three of six entries.
2. **Restore checkpoint and continue** previews the source turn, file,
   cursor and balance. Back leaves the checkpoint intact. Confirmation starts
   a new turn in the same session and consumes the checkpoint.
3. Review the fresh read permission. **Allow once** reads the input again,
   verifies its identity and digest, then adds only `-30`, `90`, `-5` to the
   saved balance, yielding 155. Denial, cancellation or interrupted restore
   gives no result and cannot reuse the earlier checkpoint.

## Worker restart and compatibility

New checkpoints use version 2. Both workflows store the task key, source
turn, cursor, total units and integer accumulator (`letters` or `balance`).
The `input` object holds `identity` (regular file metadata) and `sha256`
of the bounded decoded input. `revision` pins the counting or summing rules
(`alphabetic-v1` or `signed-decimal-v1`). `migrated_from` is null for new saves.

On `reopen(restart=True)` the replacement fixture worker checks the owner
map and interrupted records in the same temporary directory. For a valid
v1 checkpoint it moves `file` and `content` into `input`, assigns the known
historical revision, sets `migrated_from` to 1 and atomically replaces the
record with a new checksum. This preserves the transcript, progress and
turn history. A client reconnect alone does no conversion. A second restart
leaves v2 bytes unchanged. Unknown versions or revisions, unexpected fields,
invalid progress, stale source turns, changed metadata and checksum failures
leave the record untouched and disable checkpoint restore.

The restore row and review show **Migrated v1 → v2** or **Checkpoint v2**.
Migration checks file metadata only. Confirmation consumes the checkpoint;
the new turn still waits for fresh consent before reading or checking the
content digest. Replaying an older session file cannot restore it once the
owner map has advanced to a new turn.

## Contract and limits

The entire session record has a separate checksum to detect changes.
It provides no authentication
against someone able to rewrite the sandbox and recompute the checksum.
Restore checks the current session, owner mapping, latest turn, archive state,
review binding and saved record before dispatch. The service checks the
review text and checksum again. Neither draft text nor a checkpoint supplies
a path, executable, expression or callable. Only the two built-in tasks exist.

Grammar retains its 400-byte read and alphabetic character count. Ledger
rejects files over 400 bytes and accepts UTF-8 lines of one to nine ASCII
digits with an optional sign. Each entry is validated when summed. A bad
suffix fails on restore. Both workflows pause once at the midpoint rounded
down, requiring at least two units. Only the arithmetic or counting resumes;
each allowed turn reads the bounded input from the beginning.

The saved JSON survives client replacement and a fixture service restart
within the same temporary directory. Closing the rehearsal deletes it.
There is no general process suspension, live agent execution, host workspace
access or change to read-only local session navigation.

## Checks

```sh
.venv/bin/python -m pytest -q -rs tests/test_native_checkpoint_workflows.py tests/test_native_session*.py tests/test_native_journeys.py
.venv/bin/ruff check src/ozagia/native_session*.py tests/test_native_checkpoint_workflows.py
# With the native SDK host installed:
OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python -m pytest -q tests/test_native_journeys.py
```

Coverage includes native workspace row bindings, independently reconstructed
v1 records for both tasks, repeat restart, incompatible records, replay, suffix-only
processing, expired consent, denial without a read, checkpoint mutation,
input replacement, malformed entries and existing grammar/session actions.
