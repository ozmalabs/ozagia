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

The workspace provisions `receiver/publication-v1` with the two repository
identities and base. Under the forge lock, confirmation saves a pending record
with the full authorized publication **before** opening the write endpoint.
Each transition uses a private file, file sync, atomic replacement and directory
sync. The host retains an HMAC key separate from the record. The seal covers the
file identity and contents. No HTTPS token, TLS key or endpoint is saved there.

`Remote(delivery)` reopens the existing receiver without seeding it. A replacement
client process needs the surviving workspace host's root, expected base, seal key
and live forge authorization. Once pending, it needs no previous client object
or cached publication result. It reconstructs the publication, checks both
repositories and current grants, and reads main over a new authenticated session.
Only a successful readback can complete reconciliation. Missing or altered state,
replaced repositories, changed evidence or revoked grants block recovery. A saved
verification is checked again on every inspection.

This is a single-round rehearsal on a trusted local host. It covers publication
client crashes within a surviving disposable workspace. Closing the workspace
removes the repositories and recovery state. Whole-host recovery, rollback of
the entire filesystem, real accounts and hosted branch protection are outside
the fixture. It requires POSIX descriptor passing, Git with HTTPS support and
OpenSSL `req -addext`.

Run `.venv/bin/python -m pytest -q tests/test_native_delivery.py tests/test_native_delivery_remote.py`.
