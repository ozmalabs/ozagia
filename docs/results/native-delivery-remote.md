# Atlas delivery: disposable Git remote

After both approvals, integration and local publication, return to Linked delivery.
**Inspect disposable remote** follows **Local releases**. Creating a release is optional.
The review shows `refs/heads/main`, the expected pre-review commit, the observed
receiver tip, the published commit, its tree and the integration point. Cancel leaves
the receiver unchanged.

The fixture seeds a second bare repository independently from the base Pack.
Confirmation reconstructs the authorized publication and checks the sender tip.
Each transfer session starts a separate Python process with a socket bound only
to `127.0.0.1` on an ephemeral port. The process serves Git smart HTTPS for
`/atlas.git` from the fixed receiver directory. A fresh random bearer goes over
a private pipe to the server and through process-local Git configuration to the
client. Both discovery and RPC requests require it. The client disables redirects
and credential helpers and runs without inherited proxy or global Git settings.
Each transfer uses a fresh pair of fixture certificates, with mutual TLS and
server IP verification. The process and listener close and the temporary key
directory is removed at session end, including on transfer failure.

Read sessions expose only `upload-pack`. A confirmed push enables `receive-pack`
with `--force-with-lease=refs/heads/main:<base>` on the client. The server checks
the Git v0 command list for exactly one update from that base to the authorized
commit on `refs/heads/main`. Git checks objects, rejects non-fast-forwards and
compares the old tip when updating the ref. Tags, deletes, other branches, other
commits and multi-ref pushes are refused. The fixture accepts small fixed-length
requests only (up to 1 MiB).

Verification fetches main over HTTPS into a fresh empty bare repository, checks
the commit, tree and object integrity, and compares a second `ls-remote` reading
with the fetched tip and the receiver on disk. A competing tip blocks the
operation, including a race after the initial check.

**Push and simulate lost reply** closes the HTTP connection after `receive-pack`
finishes and before sending its status. Git reports a transport failure. Confirm
**Reconcile remote main** to verify the result without
another push. A transport error also requires reconciliation. If main is still at
the base, a fresh reviewed attempt is available. **Verify remote again** checks
the published tip; a subsequent rollback fails verification.

This is a single-round rehearsal. Both repositories and the in-memory attempt
state last only for the disposable workspace. It requires POSIX descriptor passing
and Git with HTTPS support plus OpenSSL `req -addext`. The bearer and certificates
are disposable. This assumes a trusted local host. No external listener, real account,
persistent recovery across restarts or hosted branch protection is involved.

Run `.venv/bin/python -m pytest -q tests/test_native_delivery.py tests/test_native_delivery_remote.py`.
