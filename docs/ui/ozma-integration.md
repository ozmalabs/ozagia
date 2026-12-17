# Ozagia Rust migration: Ozma application and web service

[Implementation DAG](implementation-dag.md) · [Inventory](migration-inventory.md) · [Existing repository context](../ozma_integration.md)

SDK integration baseline: [`ozmalabs/ozma-sdk` commit `f0126b9`](https://github.com/ozmalabs/ozma-sdk/commit/f0126b9469547e53af94a0a4a62b209da45ff3f0)
at read-only checkout `/applications/data/projects/ozmadev/ozma-sdk-application-ir`
(branch `feat/application-interaction-ir`, clean when inspected). The user-expected
`../ozma-sdk` path does not exist in this workspace. Remote HEAD resolves to the
same pinned commit. Pin the commit, not a moving branch. Require a reviewed
release before distribution depends on it. Keep existing context and inference
pins until separately tested.

## O1 — Contract inventory and Python oracle

Read `spec/prose/profiles/{application-interaction,web-service,webmcp}.md`,
`spec/contracts/ozagia-console{,-web}-draft-1.json`, `rust/ozma-interaction`
and `conformance/golden/ozagia-{application,hints,console-residuals}.json` in
the SDK. The SDK publishes the service and transport. Ozagia owns the domain,
authoritative grants, policy, storage, journal, execution and server.

| Surface | Rust obligation |
|---|---|
| Session, settings and status | Session bootstrap is host-private. Do not put cookies, CSRF, paths, prompts or account details into generic widget/model snapshots. Require system authority for system reports. |
| Projects, goal, research and graph | Resolve viewer grants before serialization and counts. Legacy `/api/view` and `/api/research` require system access. Keep indexed code, permission-filtered setup graph and project research distinct. |
| Runs, details, requests and SSE | Preserve unavailable versus empty, session identity, visibility and truncation, quotas and fresh authorization throughout a subscription. |
| Preview, submit, decision, withdrawal and cancellation | Server verifies role, ownership, origin, assurance, policy version and digest. No task definition is a grant. Preserve idempotency and journal reconciliation. |
| Repository context | Retain `repository-context/draft-1`, pinned numeric-loopback TLS and approved files on `/v1/ozma/context`; keep legacy `/v1/graph` and liveness separate. Never bridge the engine token to the browser. |
| Inference, MCP, SDK tools | Keep graph-only inference request/result v1 and existing MCP protocol fixtures. Browser WebMCP is opt-in, separate from MCP or agent sockets. Start with a redacted, scoped read projection only; do not automatically publish console routes or command names. |

At `aed0994` plus local changes, the SDK probe identified 69 literal `/api/`
method/path pairs (GET/POST). 16 bound now, 53 inventoried only. Pair GET and
POST separately. For each residual, assign Rust owner, clients, input/output,
scope, failure and rollback tests, then add a reviewed binding or record why
it stays provider-private. Inventory dynamic pages, redirects, authentication,
HEAD, downloads, assets and extension endpoints separately. Include the 41 CLI
entry points and direct library callers in D1; do not create an HTTP route per
command by default.

At the pinned residual snapshot the 53 pairs group as follows (inventory only,
not permission to expose them): GET workspace 6, identity 4, inference 4,
project 7, research 4; POST identity 7, inference 2, project 17, research 2.
The contract says hints/task descriptions are not grants. For each pair decide
Rust domain operation, provider-private behavior or retirement with owner,
effects, auth and parity tests. SDK expansion reports should identify missing
shared semantics (typed capabilities, effect/recovery contract) rather than
requesting a shared endpoint for an Ozagia-private route.

From Ozagia with `SDK` set to the candidate checkout and test dependencies
including `jsonschema`, run. The consumer test imports adjacent SDK conformance
fixtures, so add the SDK's `conformance/` directory to `PYTHONPATH`:

```sh
PYTHONPATH=src:tests:"$SDK/conformance" .venv/bin/python -m pytest -q "$SDK/conformance/ozagia_console_provider.py" -o markers=runs_default
```

2026-12-16: parent ran the probe from the Ozagia checkout with the SDK conformance
path configured: **3 passed in 3.16s**. It uses disposable HTTP/socket providers,
in-memory sign-in and a fake model; this does not qualify production deployment.
Extract HTTP assertions into transport-neutral vectors for Axum; do not ship
the Python fixture harness in the Rust application.

## O2 — One application, adaptive presentations

Resolve the signed-in principal and selected project outside the renderer. Use
one Rust reducer for local drafts, modes, selection, pending request IDs and
typed outcomes. Keep application logic independent of Leptos, Ratatui, clap
and Widget IR. Map the [four modes](modes.md) to `setup`, `project`, `agentic`
and `auto`. Auto proposes an explained scope; ambiguity, missing access or a
scope conflict must stop before dispatch. Preserve the request's original
scope on switch. Navigation must never start a run or consume a model token.

Project the same tasks and bindings into native Ozma widgets and accessible
Leptos DOM. SSR may supply the shell; hydration runs local WASM logic, not a
remote screen. Ratatui and CLI invoke typed tasks directly. Hints are advisory,
including suggested CLI names; retain existing CLI scripts until parity. Test
an offline draft, changing modes and layouts during a pending review, 34/52/80
column PTY, piped JSON and sign-out. Compare semantic trace and effect count,
not pixels. No browser, controller or OzmaOS required for standalone operation.

### Interface-intent handoff: live DOM checkpoint (2026-12-17)

SDK handoff commit `3b832d0` adds [the interface-intent delivery plan](../../../ozma-sdk-coherence/docs/interface-intent-plan.md)
and [draft profile](../../../ozma-sdk-coherence/spec/prose/profiles/interface-intent.md).
Its T2 and T3 evidence feeds SDK delivery gate A4; T2 prerequisites T0/I1 and
T3 prerequisites T1/T2/I3 remain explicit. Treat the following as a planned,
non-production O2/A4 slice, not qualification or authorization to change
production routing.

Start with a live Svelte/DOM adapter for one pending-operation review and its
explicit confirmation flow. Keep the adapter read-only: it renders an
owner-authorized snapshot and emits typed intent, while the original runtime
alone validates and executes a fresh confirmation. Give each rendered entity
an opaque stable ID scoped by application instance, authority scope and
binding generation; labels, row positions and reused DOM IDs are not identity.
Bind snapshots to a revision boundary and apply patches atomically only
against their expected base. On a gap, conflicting duplicate, reorder
that changes binding, remount, route/focus/property-only change, DOM mutation,
permission loss or revocation, suspend affected inputs, hide newly unauthorized
values, invalidate confirmations and acquire a fresh authorized snapshot.
Reject delayed events from older generations. Preserve focus, selection and
drafts only where identity, disclosure and meaning still match.

The original Ozagia runtime remains sole owner of domain state, authorization,
journal writes, operation execution and effects. The DOM sends typed intent;
it cannot grant rights or optimistically claim confirmed state. Selection,
render, patch, reconnect and remount are effect-free. A fresh explicit
confirmation is checked by the owner against current principal, target,
arguments, revision and authorization. Test the shared Studio-in-two-meshes
trace from the SDK handoff: select B while A remains active, edit draft and
reorder, revoke before confirmation, reject stale confirmation after a new
revision, then confirm once. Drop the reply and reconcile with the owner before
any retry; remount with reused row IDs and verify old input fails and hidden
values disappear. Assert exactly one owner receipt/effect across source-driven
and Ozma-driven transitions.

Record browser/runtime/adapter revisions, fixture digest, state and binding
generations, normalized events, revocation/refusal reasons, owner receipt and
effect count. Keep original Svelte routes and runtime as the rollback target;
disable the candidate adapter and retire its bindings without replaying events.
This evidence may inform O2 and A4, while O3 service parity and O4 deployment
remain separate gates. T2/T3, A4, production authorization and all existing
approval gates stay open until their named owners review evidence.

## O3 — Axum service parity

Resolve web-service references at build/test time. Route each method/path to
one domain operation; preserve existing wire responses including additional
Svelte fields beyond the SDK minimum projection. Verify both old and new
clients against both providers. Use `tests/test_console_runs.py` and
`tests/test_console_run_policy.py` as behavior oracles. No dual execution of
effects. Maintain status distinctions: anonymous run read 401, invalid CSRF
or non-owner withdrawal 403, stale decision digest 409, stream limit 429,
preview 200 without dispatch, submit 201 for either pending request or start.
Replay the same idempotency key with exactly one fake turn. Reconcile a lost
reply by inspecting request, session and journal before retry. Preserve origin,
WebAuthn and step-up checks outside views and model calls.

Treat heartbeat comments, snapshot, problem and end as SSE stream frames.
Check access before headers and on each refresh; close immediately on scope
loss, sign-out or end. Test disconnect/reconnect, stale session, account switch,
stream exhaustion and worker restart. Use independent subscription lifetime;
never replay a submit on reconnect.

## O4 — Deployment and rollback

Package Ozagia as a standalone application and optional Ozma service provider.
For OzmaOS, map app identity, service dispatch, declared resources, settings,
vault handles, logs and cancellation to the admitted workload; one supervisor
and one journal writer per instance. Deny absent capabilities before effects.
Keep the Ozma controller a scoped service consumer, not an Ozagia store owner.
Prove reattachment or fenced recovery after restart, observe one active writer,
and rehearse rollback of matched server, UI, SDK revision and state snapshot.
Record evidence separately for portable SDK, browser, native desktop and
OzmaOS. None of these tests alone permits production cutover.
