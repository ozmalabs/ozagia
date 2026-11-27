# Read-only Dev Manager outcomes pilot adapter contract

Status: Stage 1 adapter-boundary design, version 1. This contract imports a
single historical/selected Dev Manager binding into Ozagia's local outcomes
journal. It does not dispatch work or claim a live integration. The adapter is
read-only: no queue, task, contract, repository, workspace or authorization
mutation is exposed here.

## Scope and ownership

Ozagia owns the intent, immutable intent revisions, local work/attempt records,
outcome journal, aperture decision evidence, imported event provenance and
evidence references. Dev Manager owns its project and repository registration,
task contracts, work-item links, attempts, workspaces, scheduling, budgets,
validation, review decisions and delivery. An Ozagia finding, proposal,
outcome or approval never substitutes for those authorities. This boundary
does not duplicate their lifecycle or change either system's permissions.

The adapter reads Dev Manager's documented operator APIs and a trusted host
resolver projection. It must negotiate exact API/schema versions before use.
Relevant read-only surfaces include `GET /api/work/tasks?task_ids=...` (task
to work-item mapping), `GET /api/work/items/{id}`, `GET /api/execution/attempts/{id}`
and `GET /api/execution/attempts/{id}/overview`. The exact mounted API prefix
is deployment-specific; this document does not imply a public API version or
that every field is exposed by each endpoint. Do not use dispatch, enqueue,
observe, review-decision, delivery, or write endpoints for this pilot.

The 2026-11-27 historical binding is the sandbox project/repository,
component `app`, **task 262 → work item 2367**, execution attempt
`a2c6e9af-a722-4de2-b818-2d5678b0f011`, registered managed workspace
`508b84cca44a4d03a9574ac0840764a6` at
`/applications/data/ozma-review/worktrees/workspace-508b84cca44a4d03a9574ac0840764a6`,
and base revision
`4143f1bbc9f6bd65a9eaa41089e377d7b97dbca1`. Task ID and work-item ID are
distinct namespaces and must never be substituted. These are historical
identities only—not evidence of a current grant, current task state, current
workspace registration, current revision, or permission to write. The identity
resolution is corroborated by the operator API's task mapping and attempt
overview semantics in `../internal/dev-manager/app/routers/work.py`
(`task_work_items`) and `../internal/dev-manager/app/routers/execution.py`
(`get_attempt_overview`); the historical tuple above is the supplied verified
instance record. Do not claim the test fixture independently queried a live
instance.

The OpenCode smoke at
`../internal/dev-manager/OZAGIA_OPENCODE_SMOKE_2026-11-27.md` proves session
directory binding on one OpenCode 2.3 server only. It explicitly does not
prove per-session Ozagia daemon selection, plugin graph capture or permission
behavior. Shared-server capture remains a separate gate; no live model run or
shared-server capture is part of this adapter increment.

## Versioned projection and field mapping

Request envelope: `ozagia.outcomes.dev_manager_binding.v1` (the constant
`CONTRACT_SCHEMA`). Reject unknown contract versions. A host-side resolver
constructs one immutable read snapshot; the validator makes no requests and
does not verify host claims by itself.

| Projection field | Meaning / source | Binding rule |
| --- | --- | --- |
| `intent.intent_id`, `intent.revision_hash` | Ozagia journal identity and semantic revision hash | One intent; hash must equal independently supplied current hash. |
| `work_item.work_id` | Dev Manager work-item ID, resolved from task ID by operator API | This example is `2367`, not task `262`; required and returned. |
| `work_item.task_id` | Dev Manager task/queue ID | `262`; keep separate from `work_id`. |
| `work_item.intent_id`, `work_item.revision_hash` | Ozagia binding back-reference | Must equal selected intent and its current revision. |
| `work_item.attempt_id` | Dev Manager execution attempt UUID | Required, compared to independently selected expected attempt, and returned. |
| `project.project_id` | Registered Dev Manager project | `sandbox`; resolver must affirm registration. |
| `workspace.workspace_id` | Registered managed workspace ID | Exact registered ID; this historical example is `508b84cca44a4d03a9574ac0840764a6`. |
| `workspace.repository_id`, `workspace.component_id`, `workspace.project_id` | Registered repository/component/project mapping | Resolver-confirmed; workspace project must equal project ID. |
| `workspace.repository_revision` | Git base/head revision pinned for this projection | Must equal independently supplied current repository revision. Historical base: `4143f1bbc9f6bd65a9eaa41089e377d7b97dbca1`. |
| `workspace.dirty_state_digest` | Canonical digest of the workspace's relevant dirty state | Required by a production resolver; unknown/missing means no usable baseline. The offline historical fixture records the pinned commit only and cannot assert a current dirty digest. |
| `authority.intent_id`, `principal`, `decision_id`, `operation` | Host aperture decision and operation scope | Intent ID must equal the selected intent; `outcomes.read` only and bind exact intent revision, project and workspace. |
| `authority.visible`, `authorized`, `revoked` | Distinct host outcomes | Visibility permits disclosure only; authorization permits the named read. Both required, with `revoked=false`; unknown fails closed. |
| `authority.checked_at`, `expires_at`, `policy_version` | Currentness/version metadata from host resolver | Required in a live projection; must be fresh at each read and point of effect. Not established by historical fixture. |
| `base_state` | Immutable binding tuple | Project, repository, component, workspace, attempt, commit revision and dirty-state digest; hash this tuple as `base_state_digest`. |
| `aperture_decision` | Versioned decision evidence | The resolver decision ID, principal, `outcomes.read`, scope tuple, policy version and checked/expiry times. Not an enduring grant. |

The Python offline contract validates the supplied registered booleans,
project-workspace relationship, intent/repository currentness, authority
intent and scope, and independently supplied expected task, component, and
attempt IDs. The validated projection returns task and component IDs as well
as work-item and attempt IDs. It deliberately does not claim to validate the
host's authenticity, API response signatures, work-item-to-task mapping or
workspace registry itself. Those are resolver responsibilities. A live
implementation must resolve them from authenticated, read-only Dev Manager
responses and retain response revision/ETag or equivalent currentness tokens.

`DevManagerOutcomesAdapter` is the bounded journal boundary: its injected
trusted resolver is invoked for each read, the binding is revalidated against
the pinned intent and repository revisions, and the stable task/work-item/
attempt/project/repository/component/workspace identities are appended as
`dev_manager.binding_current` journal events. A failed check appends the typed
`dev_manager.binding_denied` observation (`outcomes.binding_denied`) before
raising; it never runs a caller-provided callback. `read()` returns only the
validated binding snapshot; downstream retrieval is not implemented by this
fixture. This keeps arbitrary code execution outside the adapter's read-only
boundary. The adapter has no write, effect, dispatch or queue API. Deployments
must supply an authenticated resolver; this offline composition point pins the
specific Ozagia project/repository/work-item/workspace tuple.

### Event, effect receipt and evidence projection

Imported event schema is `ozagia.outcomes.dev_manager_event.v1`; evidence
manifest schema is `ozagia.outcomes.dev_manager_evidence.v1`. Both are proposed
adapter schemas (not existing journal record schemas). Preserve the native
outcomes envelope `ozagia.outcomes.record.v1` around journal records.

Every imported event contains `source_system="dev_manager"`, source event ID
and version/cursor, source timestamp, source actor, import timestamp, resolver
schema version, intent ID and revision hash, work-item ID, task ID, attempt ID,
project ID, repository ID, workspace ID, base revision, dirty-state digest,
authority decision ID, and a bounded source reference/digest. Events are
append-only observations; repeated source ID+version is idempotent, conflicting
payloads are a conflict, and an out-of-order/stale source cursor is retained as
stale rather than presented as current.

An `effect_receipt` maps to Ozagia's `ozagia.outcomes.effect_receipt.v1` with
`effect_key`, `state`, action digest, target, expected base, observed base,
result/new digest, attempt ID, work-item ID, workspace/revision/dirt digest,
source receipt reference and timestamp. An imported Dev Manager success/status
is a reported observation, not proof that Ozagia performed or verified an
effect. Do not synthesize an `applied` receipt without source evidence. Any
unknown or ambiguous external effect is `uncertain` and requires explicit
reconciliation; no retry is implied.

An `evidence_reference` maps to
`ozagia.outcomes.evidence_reference.v1`: `source`, stable source ID, immutable
artifact/report reference, artifact SHA-256, validation method and version,
coverage, `freshness` (`current|stale|unknown|absent`), observed revision,
workspace dirty-state digest, attempt/work-item IDs and source response
revision/cursor. Preserve partial, truncated and failed states. Evidence
content remains in its source/managed artifact store and retrieval rechecks
access. The Ozagia journal stores references/digests, not a copied verdict.

## Authority and effect boundary

The effective aperture answers two different questions: may this principal
see the data, and may it perform `outcomes.read` on this exact tuple? Neither a
visible project nor a readable task implies operation permission. Dev Manager
and Ozagia remain the policy owners in their respective domains. The adapter
cannot mint grants or widen scope. Resolve the current host decision for each
read at the point data is returned; expiry, revocation, policy change or
resolver uncertainty denies the read. This Stage 1 pilot contract has no
write operation. Future effect adapters must independently check authorization
at effect time, not rely on this read decision.

Fail closed and mark the binding stale when any intent revision, project/task
mapping, repository ID, registered workspace, attempt ID, commit revision,
dirty-state digest, aperture scope or current authorization changes. Do not
rebind automatically to another workspace or attempt. Re-resolve and create a
new binding/attempt only through a separately authorized workflow. Revocation
blocks new reads/effects but does not erase prior event/evidence provenance;
uncertain effects remain uncertain and reconciliation is explicit. Stale,
unknown, absent, failed or truncated evidence cannot satisfy a criterion or
gate. Returned projections carry `checked_at`, `expires_at`, resolver/API
version, source cursor/ETag, `freshness`, and `current` boolean; `current=true`
is a time-bounded observation, never a standing permission.

## Revision and base-state binding

Pin both the Ozagia semantic `revision_hash` and repository commit revision.
Also bind the exact registered project→repository→component→workspace→attempt
mapping and dirty-state fingerprint. A commit SHA alone is insufficient where
the workspace has dirty or untracked relevant files. Hash a canonical tuple
into `base_state_digest`; preserve the fields as well as digest for inspection.
Before using any imported evidence, compare current resolver values against
the stored tuple and recheck the evidence artifact digest. Any mismatch
invalidates currentness; it does not rewrite the old event.

The local outcomes journal's own revision hash binds semantic intent fields;
its effect implementation additionally binds target expected-base SHA, action
digest, attempt, revision and grant epoch. Those local mechanics do not enforce
Dev Manager authorization or remote-workspace fencing. This adapter's validator
is a fixture-level consistency check, not a substitute for a Dev Manager
precondition or target-side fence.

## Journal integrity and restart/reconciliation

The actual `OutcomeStore` is canonical JSONL with per-record content hashes
and `prev_hash` links. It checks canonical serialization, record hashes,
sequence continuity and previous-hash continuity on replay; it is not a
cryptographic signature, externally anchored log, or protection against a
writer recomputing the entire chain. Appends are protected by an `fcntl` lock
and `fsync`. Reads report bytes after the last newline as a torn tail without
serving them; recovery truncates only that incomplete final tail before a
write. Malformed complete/interior records and broken hashes/chains fail
closed. The record hash itself is reproducible and has no secret key.

Restart replays the local journal and resumes only from durable state. Imported
source events reconcile by stable source ID plus version/cursor; do not infer
exactly-once remote delivery. On cursor gap, API unavailability, changed
mapping, source regression or conflicting duplicate, expose a reconciliation
state and fetch an authorized current snapshot before advancing. For an
`intended`/`uncertain` effect, follow outcomes semantics: do not replay it
silently; inspect the source receipt/current target through an authorized
resolver, record explicit applied/failed reconciliation if evidenced, otherwise
leave it uncertain. No restart behavior may enqueue or re-dispatch work.

## Offline fixture and validation

`tests/test_outcomes_dev_manager_contract.py` uses the standard-library-only
validator with a fixture snapshot and no HTTP client. The adapter's trusted
composition-point pin binds Ozagia intent `intent-pilot-task-332`, task `332`,
work item `2346`, attempt `bfb94d1f-cdd0-4077-8ac5-284dc3f6e414`,
project/repository `ozagia`, component `integrations`, registered workspace
`d1aeaa3d448f44d79827340aec4736bd`, and base revision
`4e3d97e01922f4a87d783401620ce703f0e5320b`. This is an offline fixture
projection of the supplied historical tuple: registration, authority and
currentness are synthetic claims, not a live grant. Negative cases reject unregistered
project/workspace, missing mapping/authority/attempt, changed attempt, stale
intent/repository revision, cross-project workspace, denied or revoked
authority, missing or mismatched task/component IDs, and authority for a
different intent. It validates resolver claims, not real-instance currentness;
no network requests or target writes occur.

Run:

```sh
.venv/bin/python -m pytest -q tests/test_outcomes_dev_manager_contract.py
.venv/bin/python -m pytest -q tests/test_outcomes_e2e.py tests/test_outcomes.py tests/test_outcomes_effects.py tests/test_outcomes_view.py
git diff --check
```

## Work log, gaps and follow-ons

- Evidence paths inspected: `docs/intent_to_outcomes_spec.md` (CORE-1,
  EXEC-1, OPS-1), both Stage 1 plans, `../internal/dev-manager/OZAGIA_INTEGRATION_PLAN.md`,
  `../internal/dev-manager/OZAGIA_OPENCODE_SMOKE_2026-11-27.md`,
  Dev Manager `app/routers/work.py`, `app/routers/execution.py`,
  `app/work_store.py`, and Ozagia `src/ozagia/core/outcomes/{store,records,
  effects,validation,gates}.py`.
- The Dev Manager API mapping route and attempt overview are read-only and
  distinguish task, work-item and attempt identities. Historical record is
  evidence only; no current operator grant was inspected or inferred.
- Gaps: no deployed, versioned adapter API contract/capability negotiation;
  no authenticated resolver implementation here; no source ETag/cursor or
  signed event proof captured for the historical tuple; dirty-state digest and
  live authority currentness are absent from the offline historical fixture;
  shared-server Ozagia graph capture remains unsupported/not demonstrated.
- Follow-on: pin and contract-test the actual Dev Manager API build; implement
  authenticated read-only resolver and currentness/dirty-state calculation;
  version and conformance-test imported event/evidence envelopes; add restart
  reconciliation against source cursors and effect receipts; separately prove
  exact workspace graph binding in an isolated real-server smoke before any
  live workflow. Preserve Dev Manager validation, review, scheduling and
  delivery ownership.
- No live model, network call, queue operation, dispatch, target edit, authority
  change, cutover or remote effect was performed for this increment.
- Adapter-boundary evidence: the offline adapter fixture confirms per-read
  resolution, pinned identity persistence, typed denials for stale intent,
  revision/mapping and revoked authority, and bounded source references with
  origin/timestamp. This remains fixture evidence, not a live Dev Manager
  registration or authority check.
- Verification for the adapter increment: `PYTHONPATH=src python3 -m pytest
  -q tests/test_outcomes_dev_manager_contract.py` passed (21 tests);
  `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
  tests/test_outcomes.py tests/test_outcomes_effects.py
  tests/test_outcomes_view.py` passed (44 tests); `git diff --check` passed.
- Configuration-pin follow-up: adapter construction now requires a valid
  hexadecimal intent revision pin and raises the fixed typed
  `AdapterConfigurationError` for missing or invalid pins and mismatched
  trusted mapping, rather than recording a resolver denial.
- Verified in this worktree: `PYTHONPATH=src python3 -m pytest -q
  tests/test_outcomes_dev_manager_contract.py` passed (48 tests);
  `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
  tests/test_outcomes.py tests/test_outcomes_effects.py
  tests/test_outcomes_view.py` passed (44 tests). `git diff --check` passed.
- Verification from this worktree: `PYTHONPATH=src python3 -m pytest -q
  tests/test_outcomes_dev_manager_contract.py` passed (14 tests), and
  `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes*` passed (58 tests).
  `git diff --check` passed for tracked changes. Because these deliverables
  remain untracked, each new file was separately checked with
  `git diff --no-index --check /dev/null <file>`; all four were whitespace
  clean. The prescribed `.venv/bin/python` is absent in this worktree; an
  initial invocation could not run, so checks used `/usr/bin/python3` with
  `PYTHONPATH=src` instead.
- Follow-up hardening: resolver exceptions and absent snapshots now append the
  typed denial event; denial reasons do not copy arbitrary resolver exception
  text. The adapter requires pinned project, repository, and workspace IDs,
  validates intent identity, and records bounded source origin and normalized
  source timestamp separately from its observation timestamp. Unsafe paths and
  malformed timestamps are omitted.
- Follow-up verification: `PYTHONPATH=src python3 -m pytest -q
  tests/test_outcomes_dev_manager_contract.py` passed (24 tests);
  `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
  tests/test_outcomes.py tests/test_outcomes_effects.py
  tests/test_outcomes_view.py` passed (44 tests); `git diff --check` passed.
- Audit-failure hardening: resolver validation now completes before journal
  writes. Failure to append either a denial or a current-binding event raises
  `AuditUnavailableError` (a `BindingError` subtype) with a safe fixed message
  and no chained cause; the read callback is not run. Focused tests exercise
  both append failures, ensure no resolver/store detail leaks, and confirm the
  callback is skipped.
- Final follow-up verification: `PYTHONPATH=src python3 -m pytest -q
  tests/test_outcomes_dev_manager_contract.py` passed (26 tests);
  `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
  tests/test_outcomes.py tests/test_outcomes_effects.py
  tests/test_outcomes_view.py` passed (44 tests); `git diff --check` passed.
- Provenance/no-leak follow-up: preserve the bounded default `dev_manager`
  source origin, and replace all resolver/validation exception details with a
  fixed safe denial reason in both typed errors and journal payloads. Regression
  tests cover default-origin persistence and an untrusted `BindingError`.
- Final verification for this follow-up: `PYTHONPATH=src python3 -m pytest -q
  tests/test_outcomes_dev_manager_contract.py` passed (28 tests);
  `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
  tests/test_outcomes.py tests/test_outcomes_effects.py
  tests/test_outcomes_view.py` passed (44 tests); `git diff --check` passed.
- Read-boundary/path follow-up: `read()` no longer accepts or invokes arbitrary
  callbacks and returns only the validated binding snapshot; actual external
  retrieval remains unimplemented. Home-relative references (`~/`, `~user/`,
  and backslash forms) are rejected while safe opaque evidence IDs remain
  supported. Final verification: `PYTHONPATH=src python3 -m pytest -q
  tests/test_outcomes_dev_manager_contract.py` passed (33 tests);
  `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
  tests/test_outcomes.py tests/test_outcomes_effects.py
  tests/test_outcomes_view.py` passed (44 tests); `git diff --check` passed.
- Embedded-path hardening: evidence references now use a strict opaque
  `namespace:token` allowlist, excluding separators, URI syntax and percent
  escapes. Regression cases cover prefixed absolute paths, drive/home paths,
  encoded separators and ordinary opaque provenance IDs.
- Final embedded-path verification: `PYTHONPATH=src python3 -m pytest -q
  tests/test_outcomes_dev_manager_contract.py` passed (44 tests);
  `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
  tests/test_outcomes.py tests/test_outcomes_effects.py
  tests/test_outcomes_view.py` passed (44 tests); `git diff --check` passed.
- Binding correction: adapter composition now enforces the trusted Ozagia
  project/repository/work-item/workspace/revision tuple rather than accepting
  caller-selected alternate identity. The fixture uses task 332 → work item
  2346, component `integrations`, the supplied attempt/workspace IDs, and base
  revision. These remain synthetic offline claims; no live authority is implied.
- Verification after binding correction: `PYTHONPATH=src python3 -m pytest -q
  tests/test_outcomes_dev_manager_contract.py` passed (45 tests);
  `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
  tests/test_outcomes.py tests/test_outcomes_effects.py
  tests/test_outcomes_view.py` passed (44 tests); `git diff --check` passed.
- Synthetic intent pin follow-up: the trusted composition point now fixes both
  `intent-pilot-task-332` and its fixture semantic revision (`1` repeated 64
  times). A configured revision mismatch fails with the fixed typed
  configuration error; an alternate requested intent is rejected before the
  resolver runs. These are synthetic offline pins, not evidence of live
  currentness or authorization. Verification: the task-specific contract test
  passed (50 tests), focused outcomes regression passed (44 tests), and
  `git diff --check` passed.
- Provenance-origin hardening: origins are now restricted to bounded opaque
  labels, the exact `dev-manager://attempt/<opaque-id>` form, or host-only
  HTTP(S) origins without credentials or path/query/fragment. Authority
  decision IDs are persisted only as path-free opaque tokens. Adversarial
  coverage checks local-resource and credential/path-bearing URIs and verifies
  rejected authority references do not appear in journal payloads.
- Verification for provenance-origin hardening: `PYTHONPATH=src python3 -m
  pytest -q tests/test_outcomes_dev_manager_contract.py` passed (68 tests);
  `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
  tests/test_outcomes.py tests/test_outcomes_effects.py
  tests/test_outcomes_view.py` passed (44 tests); `git diff --check` passed.
- Intent-mismatch denial recording: an alternate requested intent now appends
  the typed `dev_manager.binding_denied` event attributed to the trusted
  configured intent (with the fixed safe reason "requested intent mismatch")
  before raising, while the resolver is never invoked and the untrusted
  requested identifier is never persisted. A failed denial append raises the
  safe `AuditUnavailableError` and the read does not proceed. Regression
  coverage extends the existing before-resolver mismatch test and adds a
  denial-append-failure case; existing successful and denied binding behavior
  is unchanged.
- Verification for intent-mismatch denial recording: `PYTHONPATH=src python3
  -m pytest -q tests/test_outcomes_dev_manager_contract.py` passed (69
  tests); `PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
  tests/test_outcomes.py tests/test_outcomes_effects.py
  tests/test_outcomes_view.py` passed (44 tests); `git diff --check` passed.
