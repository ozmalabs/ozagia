# Ozagia intent-to-outcomes Stage 2 contract draft

Source audit: 2026-11-30; implementation baseline decision: 2026-12-01.
Status: **provisional working contract; cleared for bounded local/offline
Stage 2 implementation**. It is tuneable from use. Live model, remote provider,
cloud and external write effects remain separately approval-gated. This
contract keeps the outcomes journal as the sole canonical workflow store and
turns the Stage 2 packet proposal in the [delivery plan](2026-11-27_intent_to_outcomes_delivery.md)
into implementation interfaces based on current source APIs.

## Canonical state and current source boundary

The outcomes journal remains the only canonical writer for workflow lifecycle,
effect and decision records. `DevSession`, project backends, settings files,
Home and surface adapters remain external systems, adapters or read models.
Every workflow lifecycle/effect/decision mutation is submitted through an
`OutcomeStore` service; presentation code and provider adapters never append
records directly. External project backends and settings files remain
authoritative for their own current state; the journal stores their governed
operation and evidence receipts, not a second copy of that state.

Current foundations inspected:

- `OutcomeStore.add_work` stores `work.v1` with same-intent `depends_on` refs;
  `ready_work` returns an advisory ready frontier, and queue/start revalidate
  under the journal lock. This already covers basic prerequisites, joins over
  multiple dependencies, and eligible parallel work. It does not define typed
  branch selection or consultation policy.
- `OutcomeStore.link_project` stores multiple `project_link.v1` rows, but
  `access_scope` is an opaque ref and not an authorization grant. The intent
  revision has one `project_ref`; a work item does not pin `link_id`.
- Project backend mappings have optimistic mapping revisions and a
  caller-reported conflict receipt. `project_backend_operation` explicitly
  does not establish authorization or execution.
- `core/outcomes/backend_effects.py` durably prepares and reconciles a backend
  effect. It is a fence, not a provider adapter. Its current project check
  accepts any active link with the mapped `project_id`; Stage 2 must strengthen
  that check to the exact authorized link and capability before external I/O.
- `core/settings.py` provides the typed settings registry and dry-run setting
  diff. It does not provide a durable preview token, pre-change authorization
  binding or conditional rollback receipt.
- `core/outcomes/view.py` publishes a read-only `ozagia.outcomes.view.v1`
  with blockers, evidence refs and operation proposals. The proposals are not
  authorization decisions.

## Proposed versioned contracts

The following conservative defaults are the initial implementation baseline.
They favor local single-user operation and fail closed when the requested
multi-user or remote authority is not available. The operator can revise these
after using the workflows; changes must preserve v1 journal replay and the
single-writer invariant.

### Workflow descriptors and replay

Retain `work.v1` semantics and replay compatibility. The initial persistence
slice uses a separate versioned `workflow.graph_set` event to bind typed
`workflow_node.v1` descriptors and edges to existing work, keeping descriptors
separate from free-form `details`. Legacy work remains task-shaped until a
graph is set. A graph is immutable within an intent revision; a steering
revision may define a new graph. The graph is revalidated during replay. The
validator and current store API accept these type-specific fields (unused
fields are omitted):

```json
{
  "schema": "ozagia.outcomes.workflow_node.v1",
  "node_type": "branch",
  "branch_group": "review-path",
  "branch_outcomes": ["approve", "revise"],
  "children_by_outcome": {
    "approve": ["verify"],
    "revise": ["edit-again"]
  }
}
```

The descriptor validator requires `branch_group`, `branch_outcomes`, and
`children_by_outcome` for a branch. The mapping keys must exactly match the
declared outcomes; each child ID belongs to one outcome. A join requires at
least two typed `depends_on` parents and a `join_policy` of `all` or `any`;
consultation and verification nodes require their
respective policy/profile reference. For example, a branch edge uses this
typed shape (one edge per declared child):

```json
{
  "schema": "ozagia.outcomes.workflow_edge.v1",
  "parent_id": "review",
  "child_id": "verify",
  "edge_type": "branch_outcome",
  "branch_outcome": "approve"
}
```

Ordinary prerequisite edges use `edge_type: "depends_on"` and omit
`branch_outcome`. The validator checks edge membership in the same intent,
checks branch edges against the descriptor mapping, rejects duplicate edges
and cycles, and provides a helper to derive unselected branch child IDs. The
graph-set event persists these edges. Typed `depends_on` edges participate in
the same all-prerequisite check as legacy `WorkItem.depends_on` for
`ready_work`, queue/start validation, and branch-node selection.

The current local executor proposal now has a recorded branch selection:
`select_workflow_branch` requires an approved decision whose required gate is
bound to the exact branch and outcome digest for the current revision. The
journal event derives the allowed children, completes the branch node, and
marks a child skipped only after every controlling branch has selected and no
incoming branch outcome includes that child. A shared child waits for all
controlling branch choices and is eligible when at least one selected outcome
includes it. It must still satisfy every typed or legacy prerequisite. Branch
nodes are not worker-dispatchable; a nested branch can be selected only when
its parent routes and ordinary prerequisites are satisfied. Actor remains
audit metadata and is not authenticated identity; no caller-supplied principal
is treated as authority. This is a local journaled approval check, not a claim
of authenticated multi-user authorization.

`join_policy: "all"` waits for every typed parent to complete.
`join_policy: "any"` waits for at least one typed parent to complete
successfully; failed, cancelled or stale parents do not satisfy it. Separate
legacy `WorkItem.depends_on` prerequisites still require all parents. Branch
route decisions remain independent prerequisites. The `any` policy does not
cancel unfinished parents or synthesize/merge their outputs. Queue/start and
the ready-work projection share the same checks. Replay of old `work.v1`
records retains existing semantics; unknown policy values fail closed.

The shared executor API should expose a bounded evaluation result (ready,
waiting on decision/dependency, terminal, or unsupported) and separate
commands to start/stop an attempt, record consultation, timeout and revoke.
Queue/start remain the authority boundary and revalidate the state under the
journal lock. No worker or UI may infer a selection from display order or
mutate executor state outside the journal. Branch selection and a local
consultation response/gate/resolution path are now journaled. Consultation
responses are entered through CLI/manual adapters and respondent refs are
unauthenticated labels; MCP cannot submit responses or approvals. Resolution
requires a threshold-ready response set, an operator-selected allowed outcome,
a required gate bound to the current revision/policy/response-set digest, and
the existing exact approved decision. Replay completes the consultation node
and releases its dependents. Respondent authentication, timeouts, revocation,
and join policies beyond `all`/`any` remain open.

The graph validator and graph-set persistence check node/edge membership,
branch mapping and acyclicity within one intent, and bind the graph to the
current intent revision on append and replay. Branch selection, shared-child
activation, and skipped state are also replay-validated. Join readiness is
derived from the declared `all`/`any` policy and incoming typed dependencies;
a descriptor without its required incoming edges is rejected. Synthesized
join outputs remain unimplemented.

### Exact project-link scope

Add a versioned `project_scope.v1` binding to one active link:

```json
{
  "schema": "ozagia.outcomes.project_scope.v1",
  "link_id": "...",
  "project_id": "...",
  "principal": "...",
  "capabilities": ["read", "write"],
  "scope_ref": "...",
  "grant_epoch": 1,
  "provenance": "..."
}
```

An operation that can match multiple active links must name `link_id`.
`work.added` pins the exact matching link when there is one active match; with
multiple matches the caller must select `project_link_id`, and with no link the
work remains unpinned planning state for backward compatibility. Attempt queue
and start preserve the work pin. Unpinned legacy/unlinked work cannot perform a
scoped effect or replacement. Revocation may interrupt pinned work only when
the exact pinned link is revoked; a different still-active link must not broaden
or stop it. `primary` remains a display/default-selection property and never
grants authority. Capabilities from overlapping links are not unioned. Missing,
ambiguous, stale, unlinked, wrong-principal or revoked scope denies the
operation. The exact link, project, intent revision, principal, capability and
grant epoch are rechecked at effect time. `BackendEffectRequest`, the prepare
fence and the effect receipt must carry the exact `link_id` and scope claims;
the current any-active-link-by-project check is insufficient. Existing
`project_link.v1` records
remain readable as historical link metadata; they do not silently become
scoped grants.

The caller may request a scope but caller-supplied `principal`, `scope_ref`,
`grant_epoch` or provenance string is not authorization proof. For the first
local implementation, the trusted resolver is the Ozagia process context: it
derives `local-user:<uid>` from the operating-system identity and loads
capabilities and grant epoch from the exact active journal link/grant. The
service constructs the scope; callers cannot construct or broaden it. Link
revocation increments that link's epoch and invalidates its scopes. Multi-user
servers and remote providers remain unsupported until an authenticated
principal resolver and trusted revocation source are integrated; absent that
context, deny the operation. The journal `actor` field remains audit metadata,
not proof of identity.

### External project-backend effect

The adapter is an integration over the existing
`BackendEffectRequest` / `prepare_backend_effect` /
`reconcile_backend_effect` flow. It runs only after the journal fence is
prepared. For backends with revision or ETag conditional writes, it sends the
exact expected revision and records the provider receipt. A typed adapter
result contains `mapping_id`, `mapping_revision`, `link_id`, `effect_key`,
`idempotency_key`, expected and observed backend revisions, remote receipt
reference, and evidence reference. Do not encode `conflict` as an effect
state: the current effect vocabulary is `intended`, `applied`, `uncertain`,
`reconciled` and `failed`.

An observed concurrent revision is preserved and reported through the separate
project-backend conflict record; the adapter never overwrites it
unconditionally. If the provider guarantees that a conflict made no write,
record a `failed` effect receipt. If no-write cannot be guaranteed, retain
`uncertain` and reconcile. A timeout or lost response is
`uncertain` and must reconcile against provider state before retry or
reassignment. A provider without conditional writes cannot claim fenced
exactly-once behavior; it reports the uncertainty and follows the configured
reconciliation path. Only the core outcomes service writes the corresponding
receipt to the canonical journal.

The receipt must distinguish `expected_pre_write_revision` (the CAS
precondition) from `observed_post_write_revision` (the version returned by a
successful provider write or later read). Do not reuse one field for both.
Current `reconcile_backend_effect` compares the observed revision to the
pre-effect mapping revision, so its applied-resolution semantics do not yet
prove a provider that advances ETags. Before implementation, either extend the
receipt and reconciliation contract to verify the post-write revision or
document a provider-specific resolution that proves the same property. Test
successful CAS with an advanced ETag, conflict preserving the concurrent
revision, lost response followed by reconciliation, and duplicate
reconciliation after restart.

### Settings preview, apply and rollback

Use `core/settings.py` as the authoritative typed registry. A
`settings_preview.v1` journal record contains setting scope, config identity,
preimage digest, proposed-value digest, protected transaction-artifact
reference, and the pre-change policy reference. Do not place raw values,
secret material or a full sensitive diff in the workflow journal. Retain the
serialized preview payload and raw preimage as one immutable transaction
artifact under the project's Ozagia state directory (for example the existing
`<state>/edits/backups/` area), with restrictive owner-only permissions,
content hashes, and access through a validated journal reference. This is
rollback evidence, not a second workflow database. It must survive restart;
retain it while the effect is unresolved or rollback remains allowed, and
delete it only after a journaled resolution and expiry of the configured
retention window.

Applying requires the preview ID and expected preimage digest; the service
rechecks policy and digest immediately before the conditional write. Compare,
policy check and write must share one serialized settings transaction/lock; a
check followed by the current unguarded `set_values` call has a TOCTOU race and
is insufficient. If that atomic boundary is unavailable, conditional apply
fails closed. `edit/txn.py` is only a low-level replace primitive: its
last-moment digest recheck is not a serialized settings transaction and it
does not lock out arbitrary editors. Stage 2 must add a settings-specific
transaction/lock spanning precondition check, pre-change policy check and
write, with an immediate reread before replace. This guarantee covers
cooperating Ozagia writers; a portable hash check cannot prevent an
uncooperative process from changing the file in the final check-to-rename
window. If policy requires fencing arbitrary writers, refuse the conditional
write or expose that platform limit instead of claiming compare-and-swap.
Repository-scoped config can use the project root; user-scope config outside
that root needs an explicitly reviewed root, backup and state-dir policy. The
write should use `edit/txn.py` for atomic replace and backup; its backup
creation must explicitly enforce owner-only mode for settings preimages rather
than relying on ambient umask. The resulting journal receipt contains the
preview ID, before/after digests, applied keys, artifact reference and
evidence reference, but not the sensitive raw values.

Rollback is a new conditional operation: it is allowed only while the current
digest equals the exact after-digest produced by that apply, and restores only
that preview's captured raw preimage. A values-only old/new diff is
insufficient to preserve comments and formatting. A stale preview or
concurrent edit conflicts without overwrite; policy recheck and conditional
restore use the same serialized transaction boundary. The settings file
remains authoritative configuration;
the outcomes journal records authorization, decision and receipt references,
not a second copy of current settings state. Removing a gate and performing
the action it protects cannot be authorized by the same pre-change policy
mutation.

### Surface and view contract

CLI, MCP, harness and manual entry points expose the same versioned view and
operation names. They call the same `OutcomeStore` service APIs for writes and
preserve idempotency/error semantics. A view operation being enabled means the
operation is structurally available; the backend still performs the effective
aperture check at effect time. A human approval is an authorization action:
MCP cannot record one until a trusted caller identity/confirmation contract is
available. It may create the revision-bound gate and select only after an
independently recorded decision. MCP does expose a narrow validator operation
for applied current-revision Python effects; it runs only fixed diff and
syntax checks and records validator-generated evidence, never a caller-asserted
evidence payload or arbitrary test command. The CLI `decision-record` route
requires a
terminal and exact
gate-specific typed confirmation after displaying the action digest; its
locally derived UID/user label remains audit metadata, not authenticated
identity or policy resolution. Direct manual store calls remain trusted local
operator invocations with actor labels as audit metadata. This deliberate
surface restriction leaves mutation parity incomplete. Shared CLI/MCP
registration files are edited serially by
the integrator. Home is a read-model consumer; its optional graph does not
replace the accessible list or authorize operations.

## File ownership and verification

The delivery plan's Stage 2 packets own non-overlapping new adapter modules
and tests. The lifecycle integrator alone edits
`src/ozagia/core/outcomes/{records.py,state.py,store.py,view.py,backend_effects.py}`
and workflow descriptor/replay code. If conditional settings writes require a
new registry transaction primitive, the integrator owns `src/ozagia/core/settings.py`
and its tests; the settings contributor owns only the outcomes settings-skill
adapter and tests. Backend contributors own only the new integration adapter
and its tests. Surface owners use separate adapter modules; shared
registration files are integrated sequentially.

Contract tests must cover:

- replay of existing v1 journals, typed branch selection, joins, parallel
  frontier, validated branch-to-child edges, acyclic graph replay, skipped
  branch terminal semantics, consultation, stop/timeout/revocation and
  restart;
- multiple project links without grant broadening; missing/ambiguous/stale
  link, revision, principal, capability and grant rejection, including
  untrusted caller-supplied scope claims and unavailable revocation source;
- provider compare-and-swap success with advanced post-write revision, conflict
  preserving concurrent edit, duplicate receipt, crash after external call,
  uncertain reconciliation and restart;
- conditional settings apply, pre-change authorization, stale preview,
  concurrent settings edit, digest-guarded rollback, refused self-approval,
  restart recovery from the protected preview artifact, retention cleanup and
  absence of raw secret values from journal events;
- equivalent status, blocker, evidence, operation names and idempotent
  mutations through CLI, MCP, harness and manual entry points.

## Initial implementation decisions

These defaults resolve the decisions needed for bounded local/offline Stage 2
work:

- Workflow v2 uses typed parent/child edges, an explicit outcome-to-child map,
  acyclic graph validation, typed `depends_on` prerequisites requiring all
  parents for ordinary work, and a journaled terminal `skipped` state for
  unselected children. Join nodes support the starting `all` and `any`
  completion policies described above. Only a
  deterministic rule or authorized human decision may select an outcome.
- `work.interrupted.v1` gives explicit per-work causes and terminal states:
  operator stop→`cancelled`, timeout→`failed`, and project-scope revocation→
  `stale`. It is revision-bound, idempotent, refuses unresolved effects for
  that work, and terminalizes its active attempt in the same journal record.
  Revocation requires the exact recorded revoke event and no remaining active
  scopes for the project. It does not fan out automatically or signal a running
  worker; callers reconcile/stop that worker separately.
- Local identity and revocation use the process-derived OS UID and exact
  link-scoped capability/grant epoch. No caller-supplied identity is trusted.
  Remote/multi-user authorization is deferred and fails closed.
- The first local JSON project adapter now uses `edit/txn.py`, scoped target
  backups, exact SHA-256 preconditions, and a per-mapping lock. Its terminal
  effect receipt and backend mapping revision advance in one canonical journal
  event. Restart reconciliation observes the target without rewriting and can
  record a result against the historical grant epoch after revocation. Remote
  provider APIs remain behind the adapter interface and have not been
  exercised. An uncooperative editor can still race in the final compare/replace
  interval.
- Provider receipts distinguish expected pre-write revision from observed
  post-write revision. Extend core reconciliation to verify the resulting
  version; never compare a successful post-write ETag to the pre-write ETag.
- The implemented repository settings workflow stores immutable JSON envelopes under `<state>/outcomes/settings/`, with directory mode `0700` and artifact mode `0600`, containing preview data and the exact raw preimage. Journal events contain hashes and artifact references only. Digest-conditional apply and rollback use local writer locking and restart recovery. An explicit opt-in cleanup API journals start/completion, serializes with rollback and settings-gate creation, and removes resolved artifacts only after a caller-selected retention window (30 days by default); crash recovery and symlink refusal are tested. The supplied policy reference is audit/consistency metadata, not authenticated policy resolution.
- Consultation responses are immutable journal events bound to a consultation
  node, current revision and normalized policy snapshot. The local gate digest
  includes the full response-set hash and selected outcome. Exact approval
  completes the node through replay; late responses and changed response sets
  refuse. The gate prompt shows a bounded response/outcome summary. This is a
  usable single-user starting point, not trusted respondent attribution or an
  authenticated policy engine.
- Required parity surfaces are the CLI, MCP, supported harness and a direct
  manual `OutcomeStore` invocation. MCP approval-recording remains disabled
  until caller authentication/confirmation is defined; this blocks full Stage
  2 parity for now. MCP caller-asserted evidence writes are disabled;
  validator-generated Python evidence is available for the narrow check above.
  The accessible CLI list is required; graphical Home remains
  a read-model follow-on.

These choices are defaults for implementation, not claims that external
authority/provider behavior has been proven. A later contract change must
identify the affected record/API version and include migration/replay tests.

## Implementation addendum: atomic attempt-start revision precondition

The store and manual adapter now accept an optional expected `revision_hash`
for attempt start. When supplied, `OutcomeStore.start_attempt` checks the
current intent revision inside the same journal writer lock and before
idempotency replay or attempt creation. CLI and MCP forward this token instead
of performing a pre-lock read/check. A stale token returns `outcomes.stale`
without appending or changing work/attempt state. Omitting the token retains
the original request fingerprint and replay behavior. This closes the
revision-check race for callers that observed the revision before invoking
start; the check remains optional for backwards compatibility, while callers
that require an observation-bound start should pass it.
