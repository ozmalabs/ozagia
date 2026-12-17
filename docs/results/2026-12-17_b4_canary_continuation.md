# B4 preserved offline canary continuation

2026-12-17 · `ozagia-bootstrap-01` · verification of the preserved B4 handoff without source changes.

The B4 worktree remains `/tmp/opencode/ozagia-bootstrap-b4` on `feat/ozma-bootstrap-b4`; no files were copied from or edited in that checkout. The canaries run with its own venv, the current bootstrap MR1 manifest, a test-suite loopback scripted provider, disposable test repositories, and local cargo compilation. No external provider or live driver is called.

Exact command:

```sh
cd /tmp/opencode/ozagia-bootstrap-b4
out=$(mktemp -d /tmp/ozagia-b4-continuation.XXXXXX)
TMPDIR=/tmp \
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml \
PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply \
  tests/test_harness_native.py::test_bootstrap_b4_mr1_cli \
  --basetemp "$out/cases"
```

Result: 2 passed in 17.19 seconds. Lost-edit-reply recovery confirms the existing canary reconciles a committed edit and does not replay it; MR1 CLI confirms B4's replay projection/request bridge evaluates against the current Rust route-policy CLI. This is fixture-level integration evidence; route candidate and evidence data remain synthetic/scripted.

## Handoff state and limits

The B4 canary interface is available and runnable, but remains a sibling branch artifact rather than a bootstrap-owned test file. B4's report explicitly says this does not establish native transcript resume, durable admission, shared ownership, coordinator restart, two-worker serialization, or producer/consumer completion. B2/B3 gates remain: the separate disposable join validates adapter-to-`FileJournal` behavior but neither the B2 prototype nor caller approvals are production authority; the SDK host lease remains the path-lock authority. No B4 source was migrated into this branch, no active agent/session was transferred, no production journal or graph was written, and no push/merge/release occurred.
