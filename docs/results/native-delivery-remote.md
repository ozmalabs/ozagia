# Atlas delivery: disposable Git remote

After both approvals, integration and local publication, return to Linked delivery.
**Inspect disposable remote** follows **Local releases**. Creating a release is optional.
The review shows `refs/heads/main`, the expected pre-review commit, the observed
receiver tip, the published commit, its tree and the integration point. Cancel leaves
the receiver unchanged.

The fixture seeds a second bare repository independently from the base Pack.
Confirmation reconstructs the authorized publication and checks the sender tip.
Git pushes one commit to one ref with `--force-with-lease=refs/heads/main:<base>`.
Only file transport to the fixture's absolute temporary path is enabled. No remote
name, URL, credentials, checkout or tag transfer is needed. The receiver is checked
directly for the expected commit and tree, object integrity and a stable main tip.
A competing tip blocks the operation, including a race after the initial check.

**Push and simulate lost reply** performs the real local update and discards the
acknowledgement. Confirm **Reconcile remote main** to verify the result without
another push. A transport error also requires reconciliation. If main is still at
the base, a fresh reviewed attempt is available. **Verify remote again** checks
the published tip; a subsequent rollback fails verification.

This is a single-round rehearsal. Both repositories and the in-memory attempt
state last only for the disposable workspace. It does not exercise network
authentication, persistent recovery across process restarts or hosted branch rules.

Run `.venv/bin/python -m pytest -q tests/test_native_delivery.py tests/test_native_delivery_remote.py`.
