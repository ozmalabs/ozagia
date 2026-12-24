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
sync. Provisioning exclusively creates and syncs `remote-key-v1` in the private
workspace, outside both repositories. It holds 32 random bytes. The record and
key must be single-link regular files owned by the current user with mode 0600;
the workspace, forge and receiver directories must be owned and mode 0700.
The HMAC covers the workspace path, directory identities, key identity and change
time, and record identity and contents. Replacing the key with an identical copy
invalidates the record. No HTTPS token, TLS key or endpoint is saved there.

After the workspace process dies, a fresh interpreter can call
`ozagia.native_delivery.recover_remote(root)` with just the surviving Atlas
delivery directory. This returns the existing remote page controller. It never
seeds a repository or regenerates missing files. It authenticates the saved
base, reconstructs the publication from the forge under lock, checks both
repositories and current fixture grants, and reads main over a new mutual TLS session.
Only a successful readback can complete reconciliation. Missing or altered state,
replaced repositories, changed evidence or revoked grants block recovery. A saved
verification is checked again on every inspection.

The subprocess tests kill the creating host with SIGKILL after saving pending,
both before sending and after the receiver advances with a lost reply. A new
process receives only the path and must reconcile with pushes disabled.

This single-round fixture recovers remote delivery only. It does not restore
unrelated UI sessions or enable production remotes. Normal workspace close
removes the temporary files. Recovery requires the same trusted local account
and surviving filesystem; power loss, whole-workspace rollback and a hostile
account able to rewrite both key and record are outside the guarantee. It
requires POSIX descriptor passing, Git with HTTPS support and OpenSSL `req -addext`.

Run `.venv/bin/python -m pytest -q tests/test_native_delivery.py tests/test_native_delivery_remote.py`.
