# U4 / N8 · Offline wheel rollback · 24 December 2026

**Local decision rehearsal passed. Release remains blocked.** A clean HEAD install,
replacement with the working tree wheel, and restoration of the exact HEAD wheel
shared one disposable project and ledger. Both artifacts identify as
`ozagia-0.1.5.dev0-py3-none-any.whl`, so `uv pip install --reinstall-package ozagia`
selected explicit wheel paths. Version ordering and published-release migrations
remain untested.

## Reproduce from ozagia

Requires a dev environment with pytest, a warm uv cache, Git and loopback sockets.
The checkout must include commit `addab0ec95635c08068ab6a13d0a12e8bb677101`.
The script pins this pre-workspace baseline so reruns still exercise a downgrade after merging.

```sh
OZAGIA_ROLLBACK_DRILL=1 .venv/bin/python -m pytest -qs tests/test_native_rollback.py --tb=short
.venv/bin/ruff check scripts/native_rollback*.py tests/test_native_rollback.py
```

Linux, CPython 3.14.8: **1 passed in 4.90s**, lint passed. `uv pip check` passed
at all three stages (14 packages including pytest for the copied OIDC fixture).
`scripts/native_rollback.py` resolves the original HEAD by commit ID and archives the wheel inputs
(`src`, `pyproject.toml`, `README.md`, `LICENSE`, `.gitignore`). This excludes
an unrelated absolute symlink under historical results that prevented safe
full-archive extraction. No checkout switch or reset. The candidate build reads
the live working tree, including untracked package files. SHA-256 for this run:

```text
HEAD      addab0ec95635c08068ab6a13d0a12e8bb677101
old       7d3e8705264237f33f7507006b6797cfe5483c38bf33dea5d842f7487f65dcb8
candidate 0159265ee496af715aaf1404cf9d6446aeabe77972d0207a7b9617ccabd23acc
```

Builds and installs used uv offline. Each stage ran `native_rollback_probe.py`
with `python -I` outside the checkout in the same fresh venv, with a temporary
HOME and no inherited project settings. The probe checked the import location
and verified that the native workspace module and executable appeared only on
upgrade. Each console stopped before replacement. A single fake loopback OIDC
issuer retained its identity across restarts. All project data, test credentials,
wheels and the venv were temporary.

```text
clean cursor 6 decisions 1 writes True POST 201 held 3, driver calls 1
upgrade cursor 7 decisions 2 writes True POST 201 held 3, driver calls 1
rollback cursor 7 decisions 2 writes False POST 403 held 3, driver calls 1
```

- HEAD created three gates and recorded one rejection. The candidate read the
  same journal bytes and its native queue showed only the two pending gates.
  Retrying the original authenticated request returned 201, `duplicate=true`
  and the original record ID with identical journal bytes. A distinct rejection
  advanced the cursor once. Both receipts retained their original actor, gate
  and idempotency binding. No work attempts appeared.
- Each restart rejected the previous session (401). The candidate revoked a
  second approver; their open session and fresh rollback login both received
  403 on the goal. The access registry survived both replacements. A fresh
  authorized legacy goal response matched the journal cursor and decision count.
- With `allow_remote_writes=False` on restored HEAD, the remaining approver saw
  both write flags off. A freshly previewed decision on the third gate and a
  retry of the candidate request both returned 403. The gate stayed pending;
  journal bytes and access registry remained unchanged.
- A synthetic driver timed out once on HEAD. Both replacements recovered the
  identical unknown assignment and full three-unit hold without another call.
  No receipt was available to settle it; the hold remains deliberately unresolved.

## Remaining boundaries

The writer was the installed console decision owner. Native queue inspection
was local and read-only. Process shutdown and explicit read-only restart do
not establish distributed writer retirement, automatic draining, or a production
rollback switch. This run covers one decision schema and a local assignment
ledger. It does not qualify other journals, a packaged native writer, external
identity infrastructure, cross-host parity, or accessibility. No release,
production connection, model call or cohort change occurred.
