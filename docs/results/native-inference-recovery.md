# Recovering a lost loopback reply

Run `.venv/bin/python -m ozagia.native_workspace --demo --section inference --terminal`
or omit `--terminal` for the native window. In **Loopback inference read**, toggle
**Return reply** to **Drop reply**, review and confirm. Go back to **Budget and
recovery → Recover loopback read**. Inspect the 0.60 hold, then select **Check
endpoint receipt**. The answer is Atlas. Nine input tokens and one output token
cost 0.20 synthetic units; the remaining 0.40 is released.

The disposable directory must outlive the client. Closing the owning demo stack
deletes it. The replacement test keeps the directory in the parent and exits a
child process immediately on HTTP disconnect, before the ledger can change
`reserved` to `unknown`. A fresh controller can recover either state. The
endpoint flushes and syncs its receipt before disconnecting. Missing, truncated,
oversized, duplicate-key or mismatched evidence leaves the full hold in place.
Revoked work settles without exposing the answer.

The demo uses a POSIX file lock around the single-use check and dispatch. A
stale confirmation cannot create a second reservation even after settlement
restores budget capacity. Receipt checks use the SQLite owner's conditional
settlement and never start a listener. Once settled, the ledger alone supplies
the result. This rehearsal assumes a trusted temporary directory and covers
client loss, without claiming recovery from disk failure or directory deletion.

## Verification

* `.venv/bin/python -m pytest -q tests/test_native_inference*.py` — 28 passed,
  including process replacement, concurrent confirmation and concurrent lookup.
* `.venv/bin/ruff check src/ozagia/native_inference*.py tests/test_native_inference*.py` — passed.

The fixture used only loopback HTTP, synthetic usage and local state. No
external provider, credentials or paid inference were used.
