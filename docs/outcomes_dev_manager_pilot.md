# Dev Manager outcomes pilot adapter contract

**Historical integration target.** Dev Manager is discontinued. Preserve the adapter and its fixtures for compatibility checks. Use [Ozagia outcomes](outcomes.md) and the [project runner](unattended_project_runner.md) for current work. This pilot does not authorize a live dispatch.

Status: Stage 1 read adapter plus concrete host-grant HTTP client. This
contract imports a selected Dev Manager binding into Ozagia's local outcomes
journal. The Ozagia code now has a separate exact-action effect path; it cannot
run without a host-owned authority client that resolves current state and
atomically claims a registered grant at the write boundary. The offline
historical fixture remains read-only. No live host service or target was used
for this implementation.

## Host-resolved effect path

The dated sections below are preserved as historical observations of the
earlier read-only implementation. The host-service candidate and client
protocol described here supersede those implementation-status statements;
they do not change the historical fact that no live effect was performed in
those earlier attempts.

The optional read-only snapshot utility can verify a versioned
`ozagia.outcomes.host_binding_snapshot.v1` envelope. It is not used to
authorize effects. The effect path does not accept a caller-created pin as
authorization; the host resolves the Ozagia intent revision and current Dev
Manager source binding from its own stores.

`HostEffectCapability` carries only an opaque one-shot grant ID and epoch into
the task process. The host stores and authoritatively checks the exact intent,
task, work item, attempt, project, repository, component, workspace, Ozagia
revision, Dev Manager source-binding digest, dirty-state digest, relative
target, expected base digest, action digest, decision, policy version, expiry,
and revocation epoch. Ozagia does not mint grants or hold host credentials.

At effect time, `DevManagerOutcomesAdapter.apply()` performs local shape and
grant/request consistency checks, then sends only the proposed edit and opaque
grant ID to `HostEffectAuthority.apply_effect()`. It sends no copied scope as
authority, signing key, or host credential. The host endpoint must derive the
current binding from its own stores, serialize grant claim against revocation,
and run `EffectAdapter` in the host process. It writes only the registered
target after confirming the expected base and action digest. A definite refusal
is distinct from a lost response; ambiguous response status raises
`EffectUncertainError` and must be reconciled, never blindly retried. The
receipt returned to the task excludes workspace paths and backup locations.

The edit request and result are versioned and intentionally small. The
current host `issue_grant` route returns only an opaque ID and epoch; a
versioned wrapper is accepted when supplied by a compatible broker:

```json
{"grant_id":"<opaque>","grant_epoch":1}
```

The task submits an `ozagia.outcomes.effect_request.v1` with intent and attempt
IDs, relative target, expected base digest, proposed text, action digest and
epoch. The host returns `ozagia.outcomes.dev_manager_effect_result.v1`;
unknown schemas, extra capability fields, malformed receipts and lost responses
fail closed. A lost or unsupported receipt is treated as uncertain because the
host may already have applied the effect. Recovery must query the same grant;
callers must not mint a replacement grant or blindly replay a different
action.

After validating the host result, the adapter appends a bounded
`dev_manager.effect_receipt` event to the Ozagia `OutcomeStore` using a
grant-derived idempotency key. The event deliberately omits transport-only
duplicate status so a retry after a lost response returns the same local event
reference. An unavailable `OutcomeStore` interface is rejected before host
dispatch; a journal write failure after a host result is reported as uncertain
and must be reconciled with the same grant. A typed host refusal is recorded as
`dev_manager.effect_refused` without persisting host response detail. Transport
errors and malformed or incomplete success receipts are recorded as
`dev_manager.effect_uncertain`; an `applied` receipt is accepted only when its
observed base matches the request and its new content digest is valid. These
events preserve the exact grant, attempt, target, base and action digest so a
missing or incomplete receipt cannot disappear from durable local inspection.

The adapter also records the host's terminal effect state through the canonical
`OutcomeStore.record_effect()` path. This makes an applied, failed, uncertain,
or reconciled host result visible to Ozagia's effect projections and gates;
the `dev_manager.effect_receipt` event alone is only protocol audit and is not
an effect-state transition. The canonical effect record carries the host claim
ID and binding digest in its receipt. Its idempotency key is scoped to the
opaque grant and returned state, so a same-grant retry can add a later terminal
state after a previously recorded uncertain result without replaying the
external write.

The Ozagia branch now includes `HostEffectHttpClient` and
`compose_host_backed_adapter()`. Composition reads only
`OZAGIA_OUTCOMES_HOST_URL`; it accepts no host credential, signing key, resolver
callback or copied authority scope. The client uses verified HTTPS (or HTTP
only for loopback development), refuses redirects, bounds request/response
sizes, and treats only a typed pre-effect refusal as definitive. The effect
adapter converts all transport failures and other ambiguous responses to an
uncertain outcome. A local HTTP-server test exercises the real client and
adapter composition without a live service or target.

This is not yet wired to a deployed Dev Manager endpoint. The adapter itself
does not provide process isolation; production use needs the host to own the
writer and a task sandbox that cannot access host credentials or write the
registered workspace directly. Current user services share one Unix UID, so
file mode alone does not establish that boundary.

## Ozagia CLI runtime entry point

`ozagia outcomes effect` is the explicit runtime entry point for the concrete
HTTP adapter. It loads an `OutcomeStore`, reads a bounded UTF-8 replacement
file, obtains the capability from `OZAGIA_OUTCOMES_HOST_GRANT` (JSON containing
only `grant_id` and `grant_epoch`), and composes `HostEffectHttpClient` from
`OZAGIA_OUTCOMES_HOST_URL`. It then calls
`DevManagerOutcomesAdapter.apply()`. The CLI never accepts host credentials or
caller-supplied authority scope; the host grant binds the intent, attempt,
target, base digest, action digest, and epoch.

Example invocation after the host has issued a one-shot grant:

```sh
OZAGIA_OUTCOMES_HOST_URL=https://dev-manager.example \
OZAGIA_OUTCOMES_HOST_GRANT='{"grant_id":"opaque-id","grant_epoch":3}' \
ozagia outcomes effect --intent INTENT_ID --attempt ATTEMPT_ID \
  --target docs/pilot.txt --expected-base SHA256 --new-text-file /tmp/new-text \
  --root /path/to/repository --state-dir /path/to/outcome-state --json
```

An uncertain host response leaves the effect unresolved and exits with an
error; callers must reconcile the same grant instead of issuing a new one.
The local HTTP integration test covers this CLI composition with a disposable
server and never uses a live grant or target.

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

The original Stage 1 Python offline contract validated the supplied registered booleans,
project-workspace relationship, intent/repository currentness, authority
intent and scope, and independently supplied expected task, component, and
attempt IDs. The validated projection returns task and component IDs as well
as work-item and attempt IDs. It deliberately does not claim to validate the
host's authenticity, API response signatures, work-item-to-task mapping or
workspace registry itself. Those are resolver responsibilities. A live
implementation must resolve them from authenticated, read-only Dev Manager
responses and retain response revision/ETag or equivalent currentness tokens.

At Stage 1, `DevManagerOutcomesAdapter` was a read-only journal boundary: its
injected trusted resolver was invoked for each read, the binding was revalidated against
the pinned intent and repository revisions, and the stable task/work-item/
attempt/project/repository/component/workspace identities are appended as
`dev_manager.binding_current` journal events. A failed check appends the typed
`dev_manager.binding_denied` observation (`outcomes.binding_denied`) before
raising; it never runs a caller-provided callback. `read()` returns only the
validated binding snapshot; downstream retrieval was not implemented by that
fixture. The host-grant path above adds a separate effect API and still leaves
dispatch and queue operations outside Ozagia's adapter.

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

---

# Dev Manager outcomes pilot: blocked pre-effect

Date: 2026-11-28. Status: **not executed; no effect or review was performed**.
This report records the attempted Stage 1 pilot check and the evidence needed
to resume it. It is not an acceptance claim for the integrated Stage 1 exit.

## Stop decision

The checked-in `DevManagerOutcomesAdapter` is explicitly an offline,
read-only boundary (`src/ozagia/integrations/outcomes/dev_manager.py:1-7,
102-107, 233-246`). Its trusted constants are described as historical fixture
claims, not a live grant or registration (`:18-33`); its only supported
operation is a validated read and `apply()` raises `BindingError`. The
configured identity is intent `intent-pilot-task-332`, task `332`, work `2346`,
workspace `d1aeaa3d448f44d79827340aec4736bd`, and repository revision
`4e3d97e01922f4a87d783401620ce703f0e5320b`. It does not authorize edits,
validation, review, or delivery.

The baseline's selected real Dev Manager workflow is task 262 in registered
workspace `workspace-508b84cca44a4d03a9574ac0840764a6`, not the adapter's
workspace pin. Its observed checkout is already at commit
`0565adac2c2ba195f99958073d84b38badb602bc` (not the baseline base
`4143f1bbc9f6bd65a9eaa41089e377d7b97dbca1`) and contains untracked
`.opencode/` harness state. The adapter pin and the task-262 workspace are
therefore not interchangeable. No live resolver, current grant, or approved
effect-capable Dev Manager adapter was available to validate this mapping.

**No target write, journal effect, validation run on that target, review
decision, restart injection, or delivery was attempted.** In particular, the
existing task-262 workspace was not modified: its base and state do not match a
fresh isolated pilot precondition. No local adapter behavior was bypassed.
Changed-base refusal, revoked-authority refusal, and uncertain-effect
reconciliation are covered by the deterministic test suite, not by a real
Dev Manager execution in this run.

## Identity and workspace observations

| Item | Observed value |
| --- | --- |
| Ozagia source HEAD | `ae1cefbe967ac89ffdd3aaaf8fca3839a25357a0` |
| Ozagia tracked dirty state | Clean; `git diff` and `git diff --cached` empty |
| Ozagia dirty fingerprint | SHA-256 of empty `git status --porcelain=v1 --untracked-files=all`: `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| Adapter's configured pilot | Intent `intent-pilot-task-332`; task `332`; work `2346`; workspace `d1aeaa3d448f44d79827340aec4736bd`; expected revision `4e3d97e01922f4a87d783401620ce703f0e5320b` |
| Baseline task workspace inspected | `/applications/data/ozma-review/worktrees/workspace-508b84cca44a4d03a9574ac0840764a6`; Git worktree for repository `/applications/data/ozma-review/repos/sandbox`; branch `devmgr/task-262-a2c6e9af` |
| Workspace HEAD | `0565adac2c2ba195f99958073d84b38badb602bc` |
| Workspace tracked diff | Empty |
| Workspace dirty fingerprint | SHA-256 of exact `git status --porcelain=v1 --untracked-files=all` bytes: `b2f5842b5d348cd7844e6de80cee2743f0eeede1eb291ccc4b3d8bddbcb6bf02` |
| Workspace dirty paths | `.opencode/goals/state.json.lock`; `.opencode/goals/state.json.sessions/.migration-v1-complete`; `.opencode/goals/state.json.sessions/fdfffaf0f011c4092f2153b9fc57ac75901fb6b4c80912c93e275ba54e738fc5/state.json`; matching `state.json.lock` |
| Workspace target content SHA-256 | `app/base.py`: `bf7e5dc395a97fabf1c1d0b41acb331716920fdcdc2bb46aaa7d4cf4a60a1e17` |

Fingerprint method: hash the literal bytes emitted by
`git status --porcelain=v1 --untracked-files=all` in the relevant worktree;
the status entries above are the recorded dirty paths. The checkout's HEAD and
status differ from the adapter's configured revision and identity. A separate
current registration/authority lookup was not available, so registration and
authorization are **not asserted** from filesystem presence or historical
records.

## Validation and regression evidence

The required disposable-fixture e2e test and focused regression suite were run
from the Ozagia checkout using the system interpreter and source tree. The
checkout has no `.venv/bin/python`; plain `python3 -m pytest` cannot import the
source package without `PYTHONPATH=src`.

```text
PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
7 passed in 1.52s

PYTHONPATH=src python3 -m pytest -q \
  tests/test_outcomes_e2e.py tests/test_outcomes.py \
  tests/test_outcomes_effects.py tests/test_outcomes_view.py \
  tests/test_outcomes_dev_manager_contract.py
113 passed in 3.02s
```

These tests use disposable fixtures. They do not prove a real Dev Manager
binding, authority, or review. `git diff --check` is recorded after this report
is added below.

## Pilot process measurements

**Actual pilot idle/active samples: unavailable.** The pilot topology was not
started because no effect-capable adapter/current authority was available.
Accordingly there are no actual pilot process identities/counts, RSS/PSS
samples, cgroup maxima, or cleanup observations. No synthetic or test-process
measurements are substituted for these acceptance requirements.

Ambient-only observation, not a pilot measurement:

| UTC observation | Method / scope | Raw observation | Interpretation |
| --- | --- | --- | --- |
| `2026-11-27T22:07:11Z` | `uname -a`, `lscpu`, `/proc/meminfo`, `/proc/self/cgroup`, `/sys/fs/cgroup/user.slice/{memory.current,memory.peak}` | Linux `6.8.0-147-generic`, x86_64; 24 logical CPUs; AMD Ryzen 9 5900X; host `MemTotal=65763800 kB`, `MemAvailable=30554356 kB`; inspecting shell cgroup `0::/user.slice/user-1000.slice/user@1000.service/tmux-spawn-d00ae90e-5655-4077-acac-759f3efa8780.scope`; `user.slice memory.current=20256112640`, `memory.peak=48204517376` bytes | Host-wide/ancestor scope and unrelated workloads; not attributable to this pilot. Not comparable to process RSS/PSS or the pilot's cgroup. |
| Same observation | `ps -eo pid,ppid,rss,comm,args` filtered for `ozagi|opencode|uvicorn|pytest` | No Ozagia daemon, OpenCode, or Uvicorn process identified; unrelated Codex sandbox/pytest processes were present | Not a pilot process tree. Full process command lines were not retained because they included unrelated task details. |

Pinned topology/versions **for an actual pilot** are unavailable: no service,
OpenCode server, Ozagia daemon/MCP process, or task validation subprocess was
started. Environment observations only: system Python `3.12.3`, 24 logical
CPUs, Linux x86_64. There is no observed pilot cgroup, so pilot `memory.current`
and `memory.peak` are unavailable. No three-run repeat, median/range, PSS,
thread count, or orphan-cleanup check is claimed.

## To resume

Provide/enable a trusted live resolver for the exact registered isolated
workspace and current task/revision, plus an effect adapter whose authority is
explicitly limited to the one approved path and whose operation authorization is
checked at effect time. Start from a newly isolated workspace at a pinned
commit with an explicitly recorded dirty-state fingerprint. Then use the
existing transaction path, record validation source identity/output, stop at
the review gate, restart/reload and prove no duplicate effect before obtaining
the Dev Manager reviewer decision. Keep Dev Manager as validation/review and
delivery authority. Capture actual idle and active process-tree samples,
including process identity/count, RSS/PSS and scoped cgroup current/peak, with
timestamps and pinned topology; repeat as required by the baseline protocol.

## Re-attempted acceptance checks

At `2026-11-27T22:10:10Z`, this worktree was rechecked at Ozagia HEAD
`ae1cefbe967ac89ffdd3aaaf8fca3839a25357a0`. The only pre-existing worktree
change was this report. Inspection reconfirmed that
`DevManagerOutcomesAdapter.apply()` unconditionally raises
`BindingError("Dev Manager adapter has no effect or write operation")`, and
the binding validator authorizes only `outcomes.read`. The governing baseline
identity remains task 262/work item 2367/workspace
`508b84cca44a4d03a9574ac0840764a6`; the adapter's synthetic task-332 pin is a
different identity. No current resolver, effect authority, or registered fresh
isolated workspace was available in the checked-in interface.

Consequently this attempt did **not** start or alter a pilot process tree and
did not write a target, append an effect receipt, run target verification,
inject a restart, submit/record a Dev Manager review, or deliver anything.
There are no actual-pilot idle/active observations to report. This is a
fail-closed stop, not satisfaction of the real-pilot acceptance criteria.

The requested local regression commands were run in this Ozagia checkout:

```text
PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
7 passed in 1.62s

PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py \
  tests/test_outcomes.py tests/test_outcomes_effects.py \
  tests/test_outcomes_view.py tests/test_outcomes_dev_manager_contract.py
113 passed in 3.16s

git diff --check
exit 0
```

These are deterministic local tests and whitespace validation only. They do
not demonstrate a live Dev Manager binding, target effect, restart recovery,
review decision, or pilot resource measurements.

## Authorization-gated recheck

At `2026-11-27T23:13:35Z`, the available adapter still had only the synthetic
task-332 binding, an injected rather than authenticated current resolver, and
an unconditional refusal of `apply()`. No current registered isolated
workspace, revision and dirty-state fingerprint, or narrowly scoped
effect-time grant was supplied. The task request does not itself authorize
live access, network calls, dispatch, or a target write. Historical identities
and fixture claims are not a substitute. The pilot therefore stops before
binding or effect; no pilot process was started and no actual idle or active
resource measurements are available.

To proceed, an operator must identify the current registered project, task,
work item, attempt and isolated workspace, provide the trusted resolver and
effect-time authorization mechanism, and explicitly approve the exact target
change and any required live, network, dispatch, validation and target-write
actions. Review and delivery remain with their existing authorities.
An approved implementation must verify current revision and content-sensitive
dirty state, enforce the grant at effect time, and fail closed on unavailable
or changed prerequisites; a porcelain status listing alone is not a
content-sensitive fingerprint.

Local deterministic checks in this worktree:

```text
PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
7 passed in 1.58s

PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py \
  tests/test_outcomes.py tests/test_outcomes_effects.py \
  tests/test_outcomes_view.py tests/test_outcomes_dev_manager_contract.py
113 passed in 3.15s

git diff --check
exit 0 (before this entry; rechecked after)
```

## Authoritative real local end-to-end demonstration (non-fixture; not Dev Manager)

**Exactly one real local run is authoritative in this report.** It is separate
from the blocked external Dev Manager pilot described above and from the
deterministic pytest fixture suite. This run used a disposable clone of this
repository and the actual local outcomes/effect/validation/gate implementation;
it did not use a pytest fixture or modify the caller checkout.

### Identity, workspace, change, and journal

The run was executed on 2026-11-28 in
`/tmp/opencode/ozagia-demo-followup/repo`, detached at pinned commit
`ae1cefbe967ac89ffdd3aaaf8fca3839a25357a0`. The workspace, driver
`/tmp/opencode/ozagia-demo-followup/run.py`, captured output
`/tmp/opencode/ozagia-demo-followup/result.txt`, and journal/backup artifacts
are temporary local artifacts, not a durable archive or externally attested
record. The outcome journal path is
`/tmp/opencode/ozagia-demo-followup/repo/.ozagia/outcomes/journal.jsonl`.
The checkout's starting `git status --porcelain=v1 -z
--untracked-files=all` was empty. The content-sensitive fingerprint is SHA-256
of compact, sorted-key JSON rows `[status, path, file_sha256]` for those Git
status entries, excluding ignored state such as `.ozagia`; initially the rows
were `[]`, digest
`4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945`.
This covers Git-visible dirty files, not every filesystem object.

One narrowly scoped change prepended
`"""Local outcomes integration boundaries."""` to
`src/ozagia/integrations/outcomes/__init__.py`. It went through
`EffectAdapter.apply` and the existing edit transaction (base check, backup,
atomic write). Intent `intent-local-demo`, attempt
`attempt-9adc6fc1520164c3`, semantic revision
`b3d288f0c5a83059f2c43a73a80667dc0152eb99f10cf83c7a639cd8488fb296`, and
effect key `local-demo-effect` identify the operation. Expected and observed
base SHA-256 were
`f4338c5317329bec9f8be6a83d7cf102d68e3414283346785aed5e174a4aa109`;
applied effect receipt `or-00000006-bca727df6c76` records result digest
`2bae2f7461fedc11b5563e5801ff1e6b1a4ca626b3a9b0f3712411fba4da7df2`.
The sole post-change dirty row was `[" M",
 "src/ozagia/integrations/outcomes/__init__.py",
 "2bae2f7461fedc11b5563e5801ff1e6b1a4ca626b3a9b0f3712411fba4da7df2"]`,
with fingerprint
`a65a82c8aa47ad92dfed8f91e719249fb23e5aac7b0c0a355a84b37b27dc675b`.
The `pilot.workspace` and `pilot.verified` journal events record the workspace,
pinned commit, both fingerprints, target, artifact digest and validation ref.

`validate_effect` recorded current/passing evidence
`or-00000007-fe3c9f4f054d` (artifact digest
`2bae2f7461fedc11b5563e5801ff1e6b1a4ca626b3a9b0f3712411fba4da7df2`):
`git diff --check` and Python AST parse both exited 0. Coverage is whitespace
and syntax only, not behavioral validation or an external acceptance verdict.
Required gate `local-review`, record `or-00000009-3274d6912a61`, remained
**pending**; no outcome or review decision was recorded.

At the gate, a new `OutcomeStore` reloaded the same journal and the repeated
request returned `duplicate=True` with the same effect reference. Journal bytes
were identical before/after reload: 10,644 bytes, SHA-256
`17f7a892448670211261f31c35814b3148576294fcbe7e91ab6277d8a24656f6`;
target digest was unchanged and backup count remained one. This is a store
reload/retry, not a crash test or a remote exactly-once guarantee.

Two real local refusal observations were made in the same clone and journal:

* Changed base: a separate intent attempted a new edit using the original base
  after the applied change. `EffectStaleBaseError` reported observed digest
  `2bae2f7461fedc11b5563e5801ff1e6b1a4ca626b3a9b0f3712411fba4da7df2`
  versus expected
  `f4338c5317329bec9f8be6a83d7cf102d68e3414283346785aed5e174a4aa109`;
  journal states were `intended`, `failed`, with no target write.
* Revoked local grant: a separate local pilot grant was revoked at epoch 1.
  `EffectRevokedError` identified revocation record
  `or-00000019-6194a3801286`; no effect record or target change resulted.

The gate remained pending after both probes. The final journal is 19,416 bytes,
SHA-256
`f707b4b4d11d6864b06e79fb4ec7f01ac73b2fbb2ed3918725f04e971e86ea8d`.
These are local hash-chained records, not authenticated external authority.
They distinguish real local execution from the deterministic fixture suite:
fixtures test the same code paths on disposable synthetic repositories, while
this run exercised the checked-out project content and local transaction
machinery. The local revocation is not live authority.

### Timestamped process-tree sample during the authoritative run

At `2026-11-28T06:51:37.813110Z`, immediately before the effect, driver PID
`2540004` enumerated `/proc/*/stat` parent relationships recursively from its
own PID, then read each descendant's `cmdline` and `smaps_rollup`. The
point-in-time tree contained **1 process**:

| PID | PPID | Identity | RSS | PSS |
| --- | --- | --- | ---: | ---: |
| 2540004 | 2539999 | `python3 /tmp/opencode/ozagia-demo-followup/run.py` | 27,888 kB | 18,215 kB |

No descendants existed in that enumeration; processes shorter-lived than the
scan are not represented. The driver reported cgroup v2 path
`/user.slice/user-1000.slice/user@1000.service/tmux-spawn-d00ae90e-5655-4077-acac-759f3efa8780.scope`.
The cgroup2 mount was `/sys/fs/cgroup` with mount root `/`. At that exact
nested path, `memory.current` was 1,522,290,688 bytes and `memory.peak` was
1,620,377,600 bytes. This is the demonstration's **ambient topology**: the
cgroup is shared and the peak spans its lifetime, so these values are not
attributable solely to the demonstration. A dedicated cgroup, idle/active
comparison, repeat distribution, process-tree peak and cleanup measurement
remain unavailable; none is substituted with host or ancestor values.

### Fixture and regression checks (distinct evidence)

The task-specific e2e test and focused outcomes regression suite use pytest
fixtures; they are not the real run above:

```text
PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
7 passed in 1.49s

PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py \
  tests/test_outcomes.py tests/test_outcomes_effects.py \
  tests/test_outcomes_view.py tests/test_outcomes_dev_manager_contract.py
113 passed in 3.14s

git diff --check
exit 0
```

The local demonstration proves only local outcomes, transaction, validation,
pending-gate, reload/idempotence and refusal behavior. It does **not** claim a
live external binding, live authority, network call, dispatch, live model run,
external review decision or delivery. Review and delivery remain under their
existing authorities. Earlier conflicting second-run narrative and its
incomplete process sample are superseded and are not evidence for this report;
the demonstration and sample above are the sole authoritative run.

## Earlier authorization-gated check (2026-11-28T03:36:11Z)

The current checked-in adapter remains read-only: its resolver is an injected
trusted boundary rather than a supplied current registration or grant, its
configured binding is explicitly historical fixture data, and `apply()`
refuses effects. No explicit approval for a particular live, network, dispatch,
or target-write action was supplied. The external pilot was not started; no
real Dev Manager effect, recovery, review, refusal, reconciliation, or pilot
resource measurements are claimed. The prerequisites and operator decisions
listed above remain open. This does not contradict the separate, explicitly
local outcomes demonstration.

## Authorization-gated check at 2026-11-28T03:36:11Z

The current checked-in adapter remains read-only: its resolver is an injected
trusted boundary rather than a supplied current registration or grant, its
configured binding is explicitly historical fixture data, and `apply()`
refuses effects. No explicit approval for a particular live, network, dispatch,
or target-write action was supplied. The pilot was not started; no real effect,
recovery, review, refusal, reconciliation, or pilot resource measurements are
claimed. The prerequisites and operator decisions listed above remain open.

Local disposable-fixture checks, not real-pilot evidence:

```text
PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py
7 passed in 1.67s

PYTHONPATH=src python3 -m pytest -q tests/test_outcomes_e2e.py \
  tests/test_outcomes.py tests/test_outcomes_effects.py \
  tests/test_outcomes_view.py tests/test_outcomes_dev_manager_contract.py
113 passed in 3.64s

git diff --check
exit 0 (before this entry; rechecked after)
```
