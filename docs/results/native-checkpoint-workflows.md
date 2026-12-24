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

## Contract and limits

The two fixed workflows share a version 1 checkpoint: task key, source turn,
cursor, total units, integer accumulator (`letters` or `balance`), regular
file identity and SHA-256 of the bounded decoded input. The entire session
record has a separate checksum to detect changes. It provides no authentication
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
```

Coverage includes native workspace row bindings, worker restart, suffix-only
processing, expired consent, denial without a read, checkpoint mutation,
input replacement, malformed entries and existing grammar/session actions.
