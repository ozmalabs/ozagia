# D1 residuals and implementation gates

D1 is complete as a **current-tree inventory baseline**, not as behavioral
parity evidence. The module and runtime asset path reconciliation is complete;
the unresolved behavior, security, packaging, platform and recovery evidence
below remains mandatory at the named implementation or cutover gate. Nothing
in this map authorizes Python retirement.

| Residual evidence | Current record | Required gate and closure evidence |
|---|---|---|
| CLI command and operation behavior | `command-contract-audit.md`, `cli-operation-inventory.tsv`, `cli-operation-effects-audit.md`, `cli-core-operations-audit.md`, `cli-host-operations-audit.md`, `cli-research-operations-audit.md`; several handler/helper contracts and dynamic dispatch paths remain source-only or incomplete. | Each CLI slice under I6: command/argument/output/exit parity, effects and role checks against Python fixtures and runtime probes; document every intentionally unsupported behavior. G4 requires release entrypoint and rollback evidence. |
| HTTP routes and outcomes | `http-route-outcome-matrix.md` includes source inference and selected existing assertions; exhaustive route × method × identity × status execution is open. | O3/I6 service slice: differential matrix for every route, method, role, status and effect, including auth ordering, streams, downloads, unknown routes, cancellation/revocation and recovery. G4 requires deployed package/renderer rollback evidence. |
| MCP effective surface | `mcp-effective-tool-manifest.md`, `mcp-effective-contract-audit.md` and `mcp-boundary-audit.md` record registration and source-derived contracts; effective behavior, authorization and runtime parity are not fully established. | I6 MCP slice: compare registered tools, schemas, results/errors, principal/scope enforcement, tool effects, transport and reconnect behavior; prove no authority expansion and preserve Python dispatch until accepted. |
| Persistent state and writers | `state-writer-audit.md`, `writer-scan-reconciliation.md`, `authority-recovery-audit.md`; residual writer authorities and recovery contracts remain. Backup verification is not backup restore. | Store/domain slices before any state cutover: one authoritative writer, schema/version compatibility, locking, idempotency, crash/replay recovery and reconciliation fixtures per store. G2 independently gates graph-backed writes. G4 requires paired-version rollback drills for active, pending, stale and unknown-commit state. |
| Extensions, formats and adapters | `format-adapter-matrix.md` and migration inventory identify optional parsers, indexers, edit engines, MCP tools, hooks and project adapters; availability/failure parity is not closed by path inventory. | Each owning I6/domain slice: feature detection, missing-extra behavior, adapter discovery and API compatibility, input/path safety, deterministic outputs and installed-package checks. Keep Python path available per capability through its rollback window. |
| Distribution and installed resources | `runtime-assets.tsv`, `packaging-audit.md`, `distribution-evidence-audit.md`; a disposable dirty-tree wheel/sdist included all 114 assets and an installed-wheel resource probe found all 114. The 190 MB sdist leaked ignored `node_modules` and evaluation payloads. | Release/package slice before adoption: explicit source allowlist/exclusions; clean, reproducible wheel and sdist; installed entrypoint and resource checks; published artifact inspection; supported-platform build/install matrix. Do not release the observed sdist. |
| Platform and native dependency baseline | Prescribed Python 3.13 suite: 10,051 passed, 104 skipped, one sibling Ocelot extension failure because it requires GLIBC 2.43 on a GLIBC 2.39 host; Ruff passed. | Each Rust subsystem package gate: supported OS/architecture/libc matrix, minimum runtime ABI, optional/native dependency policy and clean install checks. G4 records the external Ocelot limitation separately from Ozagia parity and requires the supported deployment matrix to pass. |
| End-to-end compatibility and rollback | `authority-recovery-audit.md`, `migration.md`, and the G4 row enumerate active work, pending/stale decisions, unknown commits, route/account switching and renderer crashes. Current Python baseline is not Rust parity. | G4 only after I4–I6 and applicable O3/O4: paired-version canary and rollback with real persisted fixtures; reconcile in-flight operations and unknown commit outcomes; verify artifacts/assets, account/route switch and renderer recovery. I7 may retire Python only after G4 acceptance and the rollback window. |

## Gate policy

- I0 and other pure/read-only contracts may proceed without claiming runtime
  parity. Their results remain opt-in and Python remains authoritative.
- An implementation slice must attach its own differential fixtures, security
  findings, clean package evidence, and rollback/recovery evidence before that
  capability can change dispatch or writer authority.
- Missing evidence is open, not passed. A neighboring slice's test result,
  inventory count, source audit or pilot does not close the gate.
- G2 remains closed for graph-backed writes; G4 remains closed for cutover and
  Python retirement.
