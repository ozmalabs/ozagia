# Native inference and session inspection · N4/N5

24 December 2026 · [Delivery plan](../plans/2026-12-24_native_intent_workspace.md)

`ozagia.native_inference.demo_view()` and `ozagia.native_sessions.demo_view()`
return `{title, rows: [{id, label, detail}]}` using synthetic data only. Atlas has
three deployments, an uncertain hold and a settled charge. The inbox has 20
sessions. Its queued and held sessions illustrate offline states; the live
bridge normalizes unsupported session states to unknown.

## Host read APIs

Pass trusted host objects, never client-supplied grants or owner paths. Re-read
authority on each request. Replace the previous view on failure or revocation,
discard cached content on project changes and refresh after event gaps. These
functions return snapshots without subscriptions, commands or approval tokens.

* `native_inference.inference_view(grants, project, load, policy_revision=...,
  catalog_revision=..., task='question', pin=None, evidence=None)` requires
  system access and project owner before calling `load()`. Supply a `Snapshot`
  with display-safe deployment IDs, capabilities, effective policy and a frozen
  `core.intent_routing.CatalogSnapshot`. `catalog_from_models` adapts an existing
  catalog; missing prices prevent recommendations. Supply current revisions
  separately. `resolve_shadow` enforces pins, locality, capability and evidence
  reuse. Recommendations are hypothetical; no capacity is acquired.
* `Snapshot.charges` must be complete for the principal and policy revision,
  in the same units as the cap. Pass `None` for partial or unavailable accounting,
  `()` only for verified zero charges. The host must isolate the ledger or
  scope rows before projection: `LocalAssignmentOwner.recover()` alone cannot
  identify the principal on every uncertain hold. Never pass a mixed ledger.
  Unknown and reserved amounts remain charged. Completed entries without
  validated actuals are shown separately. Only the assignment owner can settle
  charges or arbitrate concurrent reservations.
* `native_inference.profiles_view(bridge, actor)` reads service drain state,
  model source and listed profiles via `RunBridge.inference_status()`.
  `mesh_usage_view(bridge, actor)` uses `RunBridge.mesh_usage` for aggregate
  tokens, elapsed time and micro-USD. Both require system access. These service
  figures have separate scope from the project simulation.
* `native_sessions.session_view(bridge, actor, projects, project=..., query='')`
  searches the authorized recent `RunBridge.overview` by ID, title or state.
  Keep the complete trusted registration tuple so ambiguous roots fail closed.
  Pass `session=...` for `RunBridge.view` history, worker status, call and edit
  totals and owner-filtered messages. Transcript positions are snapshot-local.
  Treat message text as untrusted content; the owner filters paths and hidden
  roles but offers no general guarantee of secret removal. Use only on a host
  authorized to display that transcript.
* Pass `original=...` instead of `session` to check a lost reply with the exact
  original submission including idempotency key. `RunBridge.lookup` enforces
  current start policy, replay window and request matching. It uses service turn
  IDs where available and legacy message matching otherwise. A positive result
  still requires fresh history authorization. A miss is uncertain. No result
  initiates a retry, continuation or worker action.

## Verification and limits

`.venv/bin/python -m pytest -q tests/test_native_inference.py tests/test_native_sessions.py`
passed **8 tests**. Ruff passed on both modules and test files. Tests use real
policy, shadow routing and bridge authorization with synthetic service replies.
They cover stale catalog, evidence reuse, unavailable review, forbidden pin,
unknown price, exhausted cap, revocation, wrong project, disconnect, changed
request, turn mismatch and repeated history recovery. A disposable SQLite owner
records one fake driver invocation, blocks a second reservation after reopening,
rejects mismatched evidence and settles from trusted synthetic readback. Only
tests invoke assignment or reconciliation. Profile restart coverage recreates
the bridge against a stub status source; persistence across a real service
restart remains unverified.

Tool denial and human handoff are transcript observations. Child cancellation
is an observed worker update. No tool decisions, session creation, continuation,
pause, fork, archive, addressed composer, cancellation or handoff commands are
implemented. No dedicated checkpoint, artifact, per-session spend, nested worker
lineage, live capacity, fallback history, settings rollback or drain control is
claimed. No model, live daemon, native host, packaged UI or cross-host writer
was exercised. N4/N5 remain inspection pilots.
