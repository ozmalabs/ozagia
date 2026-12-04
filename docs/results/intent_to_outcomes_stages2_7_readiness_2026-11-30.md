# Intent-to-outcomes Stages 2–7 readiness audit

Base audit: 2026-11-30; contract audit addendum: 2026-12-01. This is a
source-and-test inventory with dated implementation updates below. Status as
of 2026-12-03: Stage 1B's exact proposal was approved and applied to the
primary checkout through the revision-bound transaction path. Stage 2
local/offline exit passed through the selected-worktree harness mixed-domain
lifecycle; Stage 5 stated exit passed on 2026-12-03; Stages 3, 4, 6 and 7
remain open against their full criteria. Stage 7 now has
an offline roster-pinned member-attestation verifier and membership-gated
estimator release, but no configured organization trust pin or external
publication/fetch path. External integrations remain separately gated. The
base audit itself was read-only and did not run tests. The latest
target-enabled repository suite passed **8,191 tests, 31 skipped, and 6
warnings in 825.82s** on Python 3.14.8 with SSH worker `192.168.40.19`, after
the December 3 Stage 2 interruption, Stage 4 notification-reconciliation,
Stage 5 fence and Stage 7 configuration increments.

| Stage | Existing foundation | Missing exit evidence / implementation |
| --- | --- | --- |
| **2: workflows, project context, controls** | The outcomes journal supports typed revision-bound graphs, exact-gated branch decisions, replay-derived skipped paths, shared-child routing, and typed plus legacy prerequisite checks. Explicit typed `depends_on` edges enforce all listed parents in `ready_work`, queue/start, and branch selection. A join node requires at least two parents and supports `join_policy: "all"` or `"any"`; any admits after one successfully completed typed parent, while legacy prerequisites still require all parents. `core/outcomes/consultations.py` journals idempotent response records bound to the current revision, consultation node and normalized policy snapshot. The CLI response path requires exact TTY confirmation and binds the respondent to the local OS UID; the manual adapter refuses all response submissions because it cannot authenticate respondents. The CLI identifies only a local account, not an organization identity. The MCP surface deliberately has no response-submission tool. The manual adapter, MCP read tool and CLI command now project pending consultation status without appending journal state, then project proposal and resolved status across reopen. The CLI TTY path binds the respondent to the local OS UID. Pending, agreement and disagreement project from the response set. A threshold-ready consultation requires an explicit operator-selected outcome and a required gate bound to revision, policy digest and full response-set digest. Only the existing exact approved decision can resolve it; replay completes the consultation node and releases downstream prerequisites. Late responses are refused after resolution. CLI shows a bounded response summary and selected outcome before its terminal confirmation; MCP and manual surfaces can request gates and resolve an already-approved decision but cannot approve. Exact per-link local OS UID scopes are journaled and rechecked at effect time. Project-bound work pins one link where available; ambiguous links require explicit selection, attempts preserve the pin, and effect/replacement checks reject a different link. CLI supports graph setup, branch gate/decision/selection, project-scope grant/revoke, and repository settings preview/gate/apply/rollback; manual/MCP adapters expose settings transactions but cannot record the separate operator decision. Manual evidence submission refuses caller claims; CLI operator evidence requires exact TTY confirmation bound to the local OS UID; the shared fixed Python-effect validator is available through manual and MCP surfaces. The settings skill journals the transaction lifecycle, protects the raw preimage in a mode-0600 artifact, uses conditional digest writes/restores, and has restart recovery tests. A local JSON project backend uses `edit/txn.py`, per-mapping serialization, exact base digests, an atomic terminal receipt/mapping update, and read-only reconciliation after restart/revocation. An offline mixed-domain regression now composes two exact project scopes, CAS conflict preservation, a CLI-recorded operator decision, MCP branch selection, restart recovery and status/evidence/operation view parity across store/manual/MCP/CLI. A focused validation-error parity regression sends the same incomplete workflow graph through store, manual, CLI and MCP; all map it to `outcomes.invalid_request`, and no workflow is saved. Queued-work creation and workflow-graph writes accept optional expected revisions on store/manual/CLI/MCP; stale revisions map to `outcomes.stale` on every surface and leave the journal unchanged. Work interruption is exposed through manual/CLI/MCP with revision checks and exact revoke refs; after journal commit it signals a registered same-process cooperative executor. Failed-work retry is also available through manual/CLI/MCP, requeues only current-revision failed work and preserves prior attempt history. The accessible terminal `outcomes list` and `outcomes.view.v1` rows include evidence refs, operation proposals/availability and generic unknown-record fallbacks. CLI decision recording now shows the gate target and digest and requires exact typed confirmation in an interactive terminal; a mismatched gate phrase is verified to append no decision. Project scopes use the local OS UID; actor labels are audit-only, with no organization identity or policy. | The low-level response writer accepts caller refs, while the manual adapter refuses all respondent submissions and the CLI binds only the local OS account; no organization identity is established. Settings transactions now pin a code-owned local operator-approval rule and reject weaker caller policy labels; a regression requires the separate exact decision before apply. Dynamic or organization-managed policy administration and organization identity remain open. No MCP approval or consultation response submission is exposed; respondent-authenticated integrations, authenticated response submission/approval, parity for stale/conflict/authorization and mutation-specific errors, automatic revocation fan-out, process-external/distributed worker-stop signaling, and authenticated operation remain open. Artifact retention cleanup is opt-in. The local CAS adapter is not a remote provider and cannot fence an uncooperative editor in the final compare/replace interval; no live provider receipts exist. Full mutation parity, authenticated identity and policy resolution, full lifecycle mutation wiring through the supported harness, and assignment-driven graphical Home remain open; the terminal accessible list/view contract and a bounded harness work-create/read smoke are implemented. |
| **3: expertise and measurement** | Bounded local operator measurements are journaled, including a directly timed `operator_attention` event summarized separately from elapsed run time and a `first_useful_action` marker linked to a prior same-run/revision resume, whose wall-time interval is derived from timestamps; no real attention or first-useful-action observations have yet been entered. `run_verified` requires one current-revision start and finish plus current evidence referencing that finish. Forecasts can derive from those measurements or canonical work attempts; successful attempts count as verified only with current same-revision evidence recorded during the attempt. Both paths pin source refs and replay across revisions. The CLI records from explicit bounded measurement/attempt ID cohorts and lists replay-validated forecasts; the MCP forecast tool returns bounded replay-validated pages. Neither selects the cohort or establishes forecast accuracy. Journal-atomic quota admission/settlement handles overlapping windows; manual expertise versions can be authored with provenance/applicability, activated/revoked, and pinned by exact content/scope; `applicability.requires_expertise` declares prerequisite IDs, `expertise-check` reports missing/inactive/out-of-scope/cyclic gaps, and attempt start pins the active transitive closure with replay validation; local dispatch injects active pinned content. Revocation atomically cancels attempts pinned to the exact revoked version and signals cooperative same-process workers; it preserves unrelated work and refuses unresolved effects. A deterministic offline scorer checks paired caller-supplied held-out cases, requires evidence refs, includes escalation-required cases, and reports expertise authoring/review/maintenance overhead separately and amortized. It now reports total time and cost per correctly verified expected outcome, including expertise setup overhead, and leaves the value undefined when there are no verified outcomes. | Cohort/case selection, expected labels and follow-up time remain caller-selected; the scorer does not validate independent sourcing, assignment/randomization, blinding, evidence quality or causal inference. Operator measurement entry and evidence authorship are not authenticated; attention and perceived-load capture are manual and currently uncollected. Quota readings are caller-supplied. Cancellation cannot forcibly stop an uncooperative executor or remote worker. One small local HyperQwen frame pilot is now recorded; independent expertise-held-out results, real metering/calibration and Stage 3 exit evidence remain open. |
| **4: event-driven coordination** | `core/ozma_bridge.py` has inbox/ack and approved-wake primitives; `core/ozma_mesh.py` can report scheduled wake. `core/outcomes/calendar_events.py` journals synthetic occurrence IDs/reschedules and data-only reevaluation decisions bound to schedule and intent revisions; work admission is work-scoped and idempotent. `due_occurrences` derives a stable, bounded catch-up page from the journal after restart, excludes completed schedules, and exposes only the current reschedule revision. Offline regressions verify that a required exact-gated branch child remains unavailable to occurrence-driven `proceed` before and after store reopen; after independent gate decision and branch selection, `run_due_occurrence_once` starts a bounded local attempt. Executor entry is journal-claimed once; concurrent/replayed starts do not rerun it, superseded/non-proceed schedules refuse, and crash/failure outcomes remain `in_progress` or `uncertain` without an unsafe retry. A caller-configured `notify` timeout now records its duration with an idempotent, replayable `advisory_timeout` hold; replay checks the deadline, and neither API nor CLI fallback can admit work or invoke the executor. A local `calendar-import` CLI reads bounded one-shot iCalendar exports and atomically journals event provenance plus schedule revisions; it defaults to `inspect`, supports known-UID cancellations only at newer source sequences, refuses recurrence, and exposes a bounded read-only `calendar-due` snapshot view. | No live external calendar admission or dispatch, provider notification dedupe, or ChatOps routes; the new bounded local recovery API is not a long-running service or OS watchdog. These tests prove local synthetic scheduling, execution and journal replay, not real service downtime recovery; operator notification delivery and external event catch-up remain open. The bounded local supervisor can continue a fixed-snapshot backlog from a supplied occurrence cursor after reopen. The return-to-work summary is available through paginated CLI/MCP reads, but unattended catch-up/reconstruction is not proven. External calendar and messaging effects remain approval-gated. A locally supervised ICS-file source now snapshots the configured export with no-follow, regular-file, owner and identity checks, then imports through the existing canonical journal before each bounded recovery cycle. It is idempotent across restart and rejects stale source revisions without append; 51 source/ICS/calendar tests pass. This remains a user-maintained local export, not a provider connection or installed OS service. |
| **5: worker replacement and placement** | `core/outcomes/portable_checkpoint.py` journals a replacement event that rechecks current revision and exact active local write scope for project-bound work, refuses unresolved effects, advances the attempt worker/lease/generation, and fences old-generation finish/effect writes. Competing handoffs serialize through the canonical journal. A local subprocess reopens the journal after handoff, receives the checkpoint, and resumes the replacement attempt. A stale-generation `EffectAdapter.apply` test confirms refusal before a local target write or effect record. A focused regression confirms the committed handoff signals an executor registered in the same process. | `core/mesh.py` offers coordination messages and advisory resource leases, not outcomes graph transfer or execution. `core/ozma_bridge.py` has a closed local typed schema and fake-shim seam; production `UnavailableShim` opens no socket because no approved upstream shim contract exists. `peer_dispatch.run_graph_peer` now completes gated graph-only tasks in two distinct local processes over one canonical journal; this peer runner itself is local-only. The separately verified SSH executor carries typed work from the canonical coordinator journal; the remote worker does not read or own workflow state. A second workflow store is out of scope. A local revoke-linked interruption now survives replay and blocks replacement resume. A fake executor regression confirms uncertain graph work is not implicitly retried; no authorized inference fallback is implemented, and the assignment-driven accessible Home list is verified across worker replacement, journal reopen and the journaled local capacity pool. Automatic revocation fan-out, general remote-provider fencing/reconciliation, arbitrary network-partition recovery and cancellation of effect operations remain unproven; acknowledged cooperative cancellation is verified for the deterministic SSH task allowlist when the host is reachable. A constrained single-target SSH JSON adapter now passes one disposable write/reconciliation smoke, as recorded in the 2026-12-02 refresh below. Keep broader live remote/model dispatch gated. |
| **6: capacity provisioning** | `core/resource_grants.py` has entitlement/claim bookkeeping; `core/local_capacity.py` adds a grant-backed logical-slot fixture; `core/outcomes/capacity.py` journals logical slot claim, work observation/count, zero-work drain and release transitions in the canonical outcomes store with replay and restart checks. A regression releases and reuses a logical pool slot while proving a separate enrolled-host claim/session remains unchanged in replay. A pure ambiguous-create contract fixture adopts one discovered match, permits retry only after complete empty lookup, holds reservations until an explicit release receipt and fails closed on conflicts. `core/outcomes/local_provider_fixture.py` simulates idempotent provision/inspect/drain/release with journal receipts; a lost-create response recovers after reopen without a second create, release leaves a separate enrolled-host claim/session unchanged, and replay rejects duplicate/out-of-order lifecycle facts, resource-ID changes, and release without a matching drain receipt. | No actual provider lifecycle or provider-backed ambiguous-create reconciliation, real shared-pool return, or confirmed cloud receipt/cost evidence. The local provider fixture is simulated contract evidence only and does not verify external-host behavior at a provider boundary. |
| **7: measurement sharing and expertise distribution** | `core/outcomes/telemetry_queue.py` builds allowlisted, bucketed aggregate payloads, suppresses cohorts under 20, gates queueing on local opt-in and organization policy, expires data and clears payloads on opt-out/denial. Exact model releases are coarsened to a major-version label. With an explicitly supplied canonical store/control intent, one coarse release key and expiry are journaled for at least 30 days; appends serialize competing queue instances and the reservation survives restart and opt-out/re-opt-in. Payloads stay ephemeral. | The local queue has no network transport. A new bounded local-file aggregate import has independent local/organization controls, recipient-pinned signatures, TTL checks, prepared local cohort comparison, and an exact required TTY review gate backed by a manifest under the canonical outcomes state. Queue cooldown and comparison-manifest records retain only coarse source/workflow/provider/model dimensions, intent revision, expiry and hashes; they contain no aggregate payload, run IDs or member IDs. Separately, the offline signed roster/member-attestation verifier persists stable opaque pseudonymous principal IDs and signed claims in the canonical local journal so replay can detect duplicate principals/nonces; those identifiers are not names or emails and are never included in the queue, comparison output or estimator-input result. The verifier authenticates claims relative to a caller-pinned roster key and exact aggregate digest and is now required for local estimator release. No trusted organization key is configured, and shared pin provisioning, external publisher enforcement, and cross-journal differencing controls remain open. A finite journal limit fails closed. Queue entry now requires an unchanged payload produced by `prepare_batch`, preventing accidental bypass of the minimum-cohort filter; this does not authenticate membership. `core/outcomes/expertise_package.py` now exports/imports bounded canonical packages offline, validates compatibility and scope, preserves source/provenance/package digests, and imports inactive for explicit evaluation/activation; activation, attempt pinning and revocation preserve historical pins. Detached Ed25519 signatures can authenticate a package against an explicit recipient-pinned public key and retain its fingerprint in import provenance; unsigned v1 remains supported. Shared key distribution/revocation, authenticated cohort membership, remote fetch/publication, and a live estimator/routing consumer remain open. |

**Stage 5 remote cancellation refresh (2026-12-02).** The SSH executor now
uses a per-attempt random process-control token and a second strict-host-key
SSH command to request cooperative cancellation. Remote control state contains
only transient PID/start-time/cancelability/status metadata beside the staged
worker, not workflow records. The cancellation command signals only bounded
deterministic graph/checkpoint tasks and waits for the matching process to
exit before acknowledging. A host-gated integration on `192.168.40.19`
observed the worker running, revoked its exact scope, interrupted the exact
work item, received the remote `cancelled` receipt, and replayed the canonical
coordinator journal as stale work with a terminal cancelled attempt and no
effect or ready work. The target-enabled SSH executor module passes **18
tests**, and scoped Ruff passes. This proves the cooperative safe-task path
only while the host is reachable. Partition or unreachable-host cancellation
remains unconfirmed and leaves the attempt uncertain; effect operations are
not remotely killable. No second workflow journal was added. The prior full
suite count does not include this change; refresh it before treating it as the
current repository-wide baseline.

## Plan controls

- Do not treat these adjacent systems as satisfying the outcomes-stage exits.
- Preserve the outcomes journal as the single canonical workflow writer; project
  state and backend mappings remain read models or scoped adapters.
- The provisional Stage 1B exit allows local/offline implementation to
  proceed. External calendar, messaging, remote model, cloud-provider and
  remote-write work remains behind the plan's approval gates.
- This audit is a prioritization input, not a substitute for implementations,
  fixtures, live evidence or stage exit records.

**Progress addendum (2026-12-01).** The MCP surface now has idempotent branch-gate and branch-selection tools
backed by the canonical outcomes store, with revision checks and fixed audit
origin labels. It cannot record an approval; selection requires an
independently recorded operator decision. It does not provide general mutation
parity. `integrations/outcomes/manual.py` provides a no-state explicit-store
adapter for manual/local callers, but is not connected to a user-facing
harness. Local executor dispatch injects exact active expertise versions
pinned to the running attempt. Revocation atomically cancels affected attempts
and work, refuses unresolved effects, and signals a cooperative same-process
`run_once` cancellation event; unrelated attempts remain active. It cannot
forcibly terminate an uncooperative or remote executor. Stage 4 has a read-only return-to-work summary over journal events,
including current blocker/work, milestone and decision references, blocked
steps, cursor pagination, and explicit journal gap/tail truncation signals.
The read-only projection is exposed through the CLI and MCP with bounded
pagination; tests confirm reads do not write and a torn tail is reported
without repair.
These are useful starting slices and do not pass the stage exits.

At the 2026-12-01 audit snapshot, the focused outcomes/MCP/graph/harness/
host-client suite passed **554 tests, 1 skipped** in 61.44s after local
terminal confirmation and measurement-derived forecasts were added. It
includes the mixed-domain fixture
(exact project-scope refusals, concurrent-edit preservation, operator-gate
replay and read-view parity across store/manual/MCP/CLI) and settings cleanup
(unresolved/open rollback retention, retry around unlink and symlink refusal).
Changed modules passed Ruff and `git diff --check`; generated reference docs
and `ozagia overview --check REPO_SHAPE.md` also pass. The repository-wide
suite then passed **7,739 tests, 30 skipped, 8 warnings** in 767.58s; it
predates the final return-summary decision/request split and versioned per-work
interruption/view integration. A later focused rerun passed **572 tests, 1
skipped** in 62.43s after adding all-parent join readiness, snapshot-bound
schedule catch-up, ambiguous capacity-create reconciliation, wrong-gate
confirmation refusal, local telemetry cooldown, journaled replacement lease
fencing, resume admission and crash-recovery coverage. Changed modules passed Ruff, generated docs and
`git diff --check` remain current.

After adding revision-bound consultation response journaling, the required-gate
downtime regression, and a subprocess replacement-resume test, the focused
outcomes/MCP/graph/harness/host-client regression passed **583 tests, 1 skipped**
in 62.41s. This includes the held-out scoring helper and restart-safe telemetry
cooldown. Changed-file Ruff, generated-doc checks, `git diff --check`, and the
repository-shape check passed. This verifies local contracts, not empirical
expertise gains, authenticated consultation respondents, supervised downtime,
remote worker fencing, or peer handoff.

After adding consultation gate/resolution surfaces, local CLI/manual response
entry, the bounded terminal approval preview, and the corresponding graph-surface
tool-list assertions, the focused outcomes/MCP/graph/harness/host-client suite
passed **588 tests, 1 skipped** in 63.34s. Changed-file Ruff, generated CLI
reference checks, parser help checks and `git diff --check` passed. The local
response labels remain unauthenticated; the test does not establish Stage 2 exit.

**Current verification refresh (2026-12-01).** The integrated outcomes/MCP/
graph/harness/host-client suite passed **630 tests, 1 skipped** in 66.00s.
This includes read-only consultation status across manual, MCP and CLI; a
TTY-confirmed consultation response bound to local OS UID; local occurrence-
driven execution with gate/replay/crash-window coverage; two-process graph-only
peer execution; and the offline expertise package and CLI path for export,
import, evaluation, explicit activation/revocation and listing. It also covers
verified-outcome cost/time metrics and logical shared-slot reuse. It now also
covers bounded list/event reads and work/graph mutations through the manual
adapter, plus idempotent queued-work creation and bounded typed-graph
persistence through MCP with revision and dependency validation.
The latest run also covers the paginated CLI/MCP return-to-work summary and
CLI forecast recording from explicit measurement/attempt cohorts, replayed
listing and the bounded MCP forecast projection.
The fake OpenCode test verifies coding-mode MCP is configured for the selected
clone and can add/read work in that clone's canonical journal across reopen.
The latest run also covers current-revision evidence recording through CLI and
manual adapters, including idempotency, stale-revision refusal and replay.
Attempt start/finish is now available through CLI/manual/MCP; succeeded
finishes require same-intent current-revision evidence in the serialized store
transaction, with a regression for a concurrent revision change.
These prove local contracts over the canonical journal. They do not establish
authenticated policy or package authorship, live event providers, remote peer
transport/provider lifecycle, or shared publication. The current repository-
wide suite passed **7,839 tests, 30 skipped, 8 warnings** in 777.84s. The
focused suite above is included in that run. Changed-file Ruff, generated-doc
checks, repository-shape check and `git diff --check` passed. No Stage 2–7 exit
is established.

## Follow-up preparation

The delivery plan and [Stage 2 working contract](../plans/2026-11-30_intent_to_outcomes_stage2_contract_draft.md)
now contain the local/offline starting defaults. Since this base audit,
revision-bound graph persistence and branch selection, shared-child routing,
typed all-parent prerequisite enforcement, exact per-link local scope,
journaled repository settings transactions, and several offline fixture slices
have landed. For workflow graphs, readiness and queue/start require every
typed `depends_on` parent to complete (and also honor legacy dependencies).
A two-attempt regression verifies that a typed `join_policy: "all"` node is
ready only when every parent completes; the join then runs as ordinary work.
At the time of this audit only all-parent joins were supported; the later any-parent increment is recorded below. Consultation responses are persisted in the
canonical journal and projected against a revision-pinned policy. Threshold
resolution now uses an explicit required gate bound to the revision, policy
digest and response-set digest; only the existing approved decision path can
complete the node and release dependents. CLI responses require TTY confirmation
and bind to the local OS UID; a graph-pinned `consultation_approvers` allowlist
can constrain that local account. The manual adapter refuses approval and
response writes; MCP does not expose response submission or approval.
Organization-level respondent authentication, trusted policy resolution,
broader surface parity, provider writes, plus
full mutation parity, remain obligations. Explicit artifact-retention cleanup
and a partial mixed-domain fixture have since landed. The table records current
evidence and gaps. The
[provisional starting baseline](intent_to_outcomes_starting_baseline_2026-12-01.md)
records why characterization is carried forward rather than used to block
local work. No claim is made that Stages 2–7 have passed their exits.

**Stage 3 offline increment (2026-12-01).** Added a pure empirical
forecast/backtest calculator in `core/outcomes/forecast.py`. It separates
verified duration from deadline success, counts censoring and cohort coverage,
and reports duration/probability scoring. It only consumes caller-supplied
comparable cohorts and explicit outcomes; current duration-only measurements
do not provide enough evidence to drive it. Forecast persistence/replay has since landed in the canonical journal; the
remaining Stage 3 gaps are empirical held-out expertise results, independently
selected/authenticated cohorts and labels, and real provider metering. The
held-out scorer and a simulated quota calibration evaluator now exist; neither
creates or authenticates empirical observations.
Atomic quota admission is now journal-backed and tested across overlapping
windows, with conservative drift/uncertainty accounting and settlement replay;
its window observations remain caller-supplied. The forecast persistence
increment stores revision-pinned inputs, evidence references and a
replay-verified output digest. These increments do not pass Stage 3.

**Additional local/offline increments (2026-12-01).** Stage 2 now records
revision-bound branch choices through an exact required gate and approved
decision; replay derives selected/skipped paths, and dispatch checks typed and
legacy prerequisites. The repository settings skill journals preview,
approval, apply/rollback starts, receipts and conflicts; it stores the exact
preimage in an owner-only artifact, performs digest-conditional writes and
restores, and reconciles completed writes after restart. Its caller-supplied
settings policy is the code-owned local operator-approval rule; dynamic policy administration remains open. Explicit 30-day-default artifact cleanup now journals start/completion, serializes with rollback/gate creation, refuses symlinks, and retries safely after crashes. The coding harness uses the canonical outcomes MCP surface on its selected
worktree. A fake OpenCode integration test verifies that the generated MCP
config points at the clone, exposes outcomes tools, and can add/read work in
that clone's canonical journal after reopen; it uses no model or network. MCP
cannot record an approval. The manual adapter is not wired into a user-facing
harness, so full mutation parity and a manual UX fixture remain open. Stage
4 now has a synthetic local occurrence adapter with idempotent reschedule
records in the canonical journal, with no calendar/network/message/work
dispatch. These increments do not satisfy the respective stage exits.


**Stage 6–7 offline increments (2026-12-01).** Stage 6 has a logical local
capacity fixture that recovers grant claims, requires explicit observation of
work before drain, and releases only after a verified local drain. It does not
provision or inspect provider resources, and work/drain state is fixture-local.
Stage 7 has an in-memory allowlisted/bucketed telemetry queue with a minimum
cohort of 20, organization-gated opt-in, retention, and clearing on opt-out or
policy denial. Exact model versions are coarsened. A process-local cooldown
now suppresses repeated queue submissions for one coarse cohort key, but
caller-supplied rows/timestamps are not independently verified, the cooldown
does not survive restart, and cross-process overlapping submissions can still
be differenced. There is no upload/download path or durable queue. Both remain
starting fixtures, not stage exit evidence.


**Stage 5 offline increment (2026-12-01).** A portable-checkpoint fixture validates size and content hash, then allows
resume only with a matching revision, distinct worker, newer lease, active
access, and no unresolved effects. Checkpoints append to the canonical journal
and replay revalidates revision, content hash, sequence and idempotency key
after reopen. It does not perform a lease handoff. Eight focused tests pass; this is not Stage 5 exit
evidence.

**Stage 6 failure-mode fixture (2026-12-01).** `reconcile_ambiguous_create`
models the safe decisions after a provider create response is lost. An
incomplete lookup cannot trigger another create; a complete lookup with one
match adopts it; a complete empty lookup permits a create retry while keeping
the reservation held; multiple matches require manual reconciliation; and only
an explicit release receipt marks a reservation releasable. This is a pure
contract fixture and does not contact a provider. The six capacity tests pass,
including the existing journaled slot claim/work/drain/release lifecycle;
provider lifecycle, shared-pool return and cloud evidence remain open.

**Verification refresh (2026-12-01).** The post-suite additions for
`work.interrupted` replay/view behavior, return-summary separation of recorded
decisions from approval requests, and settings artifact cleanup passed a
focused regression run: **35 passed** across portable checkpoints,
interruptions, return summaries, mixed-domain parity and settings cleanup.
Changed modules passed Ruff and `git diff --check`. This refresh does not
replace the full-suite snapshot above. No Stage 2–7 exit is complete: the
remaining work still includes trusted/authenticated authority, full surface
parity, real event and provider integrations, worker handoff/fencing, sourced
measurement cohorts, and publication controls. Keep live/model/provider/cloud
effects behind their existing approval gates.

**Expertise revocation increment (2026-12-01).** Revoking an expertise version
records the exact active attempts pinned to that version in the same journal
event. Replay atomically cancels those attempts and work, preserving unrelated
work; revocation fails if any affected attempt has an unresolved effect. A
same-process `run_once` executor receives a cooperative cancellation event,
and any later success response loses to the journaled cancellation. This does
not forcibly stop an uncooperative process or remote worker. The expertise,
interruption and outcomes regressions passed **80 tests**; the broader suite
later passed **554 tests, 1 skipped**.

**Measurement-to-forecast increment (2026-12-01).** `run_verified` now
references current-revision evidence linked to exactly one run start and finish
after the current intent revision. `derive_forecast_observations` uses
the explicitly selected run IDs but derives start/verification status and
time-to-verification from the journal; an unverified finish stays censored.
`record_forecast_from_measurements` persists those observations and pins their
measurement/evidence record IDs. `record_forecast_from_attempts` also reads
canonical attempt start/finish records directly; success without qualifying
evidence becomes partial, not verified. Attempt IDs and follow-up remain
caller-selected, and evidence authorship is not authenticated. The focused
forecast/measurement suite passed **23 tests**. The broader outcomes/MCP/graph/
harness suite passed **554 tests, 1 skipped**; changed modules passed Ruff,
generated docs are current, and `git diff --check` is clean.

**Local operator confirmation increment (2026-12-01).** The CLI's
`decision-record` now requires an interactive terminal and exact gate-specific
confirmation after displaying the target and action digest. It derives its
audit label locally and refuses noninteractive/MCP calls. The mixed-domain
path exercises the confirmation before MCP selects the branch. Twenty-five
CLI, MCP and mixed-domain tests pass with Ruff and `git diff --check` clean.
This is local human-presence confirmation, not authenticated identity,
organization policy resolution, or an MCP confirmation channel; those Stage 2
requirements remain open.

**Stage 7 initial process-local differencing mitigation (2026-12-01).** The in-memory
telemetry queue now blocks a second release for the same coarse
source/workflow/provider/model bucket for at least 30 days. A bounded,
thread-safe cooldown map retains only those coarse keys and survives queue
expiry and opt-out/re-opt-in; it does not retain member IDs or payloads. An
adversarial fixture proves changed aggregate values cannot be queued as a
second release during the cooldown, including simultaneous queue calls. This
fallback mode still uses caller time and does not survive restart.

**Stage 7 journal-backed cooldown increment (2026-12-01).** An optional
`LocalTelemetryQueue` mode now takes an explicit canonical `OutcomeStore` and
telemetry-control intent. Under the journal append lock it scans and validates
prior cooldown records, refuses a still-active coarse bucket, and appends the
new bucket tuple, current revision and expiry as a generic outcomes event.
The event omits aggregate payloads and run/member IDs. The store clock sets the
expiry; cooldown state and opt-out survive queue recreation while queued
payloads remain ephemeral and are cleared on opt-out. If the process crashes
after reservation but before queueing, the release window is conservatively
consumed. Reopen and competing-store-instance tests verify replay and
serialization; 12 telemetry tests pass. This does not authenticate cohort
membership, coordinate distinct journals/publishers, or meet publication
disclosure controls. A finite journal-event cap fails closed.

**Stage 5 local replacement handoff (2026-12-01).** A new
`assignment.worker_replaced` journal event binds a running attempt to its
latest checkpoint, current revision and strictly newer numeric lease. For
project-bound work it requires the exact active local write scope. It refuses
unresolved effects and binds the replayed attempt to a newer worker/lease atomically;
stale-generation finish and effect calls fail. A durable
`assignment.resume_started` event admits one executor entry per replacement
lease. Retry after handoff but before admission is supported. If a process is
lost after admission, takeover requires a newer worker/generation; the same
checkpoint can be reused only when still latest and no effect has been recorded
since it. Revision, exact scope and effect state are rechecked immediately
before executor entry. A subprocess test reopens the journal after handoff,
receives the checkpoint in a deterministic local executor and completes under
the new lease. A stale-generation local file-effect test confirms the target
stays unchanged and no effect is recorded. The focused checkpoint suite passed
**21 tests**;
focused outcomes/MCP/graph/harness/host-client regression passed **572 tests,
1 skipped** at that historical snapshot, and changed-module Ruff passed. This exercises a same-process
executor contract plus local process-boundary recovery, not a fenced remote
target or peer handoff; Stage 5 remains open.

**Stage 3 held-out scoring fixture (2026-12-01).**
`score_held_out_comparison` provides a deterministic, model-neutral offline
scorer for paired baseline/with-expertise cases. It rejects cases not marked
held out, requires an expected outcome and evidence reference per arm, includes
escalation-required cases, and reports execution time/cost separately from
expertise authoring, review and maintenance overhead. The overhead is also
amortized into the with-expertise total for the supplied cohort. Focused tests
cover expected escalation, overhead arithmetic and invalid inputs. This makes
the planned experiment easier to run consistently; it creates no empirical
results and does not establish independent labels, blinding, random assignment,
evidence quality or a causal expertise effect. Stage 3 remains open.

**Current authority and quota-calibration addendum (2026-12-01).** Settings
transactions now resolve `policy_ref` only to the code-owned
`ozagia.settings.operator-approval.v1`; repository proposals cannot choose or
edit the rule, and apply/rollback each need a separate exact required gate and
recorded decision. The focused regression rejects a weaker policy reference
and confirms no configuration write occurs without the decision. This closes
the local self-authorization path under an immutable local rule. Dynamic
policy administration and organization identity remain open; this is not an
organizational authorization system. The Stage 3 offline quota calibration
evaluator scores explicit predicted-versus-observed readings by provider/model/
pricing version and cache-share/concurrency cohorts, including bias, MAE,
p90 error and underestimation rate. Its simulated pricing/cache/concurrency
regression is useful for tuning an initial estimator but is not provider
metering. The later full-suite refresh completed on 2026-12-01: **7,852
passed, 30 skipped, 8 warnings in 775.78s**, including the settings policy,
quota calibration, join-policy and MCP validator additions. This supersedes the earlier
full-suite snapshots above; it does not establish any Stage 2–7 exit.


**Join-policy increment (2026-12-01).** Typed joins now support both `all` and `any`. The `any` policy waits for one successfully completed typed parent; a failed, cancelled or stale parent does not count. Separate legacy prerequisites still require all parents, and branch-outcome selection remains an independent condition. Remaining parents continue running, with no cancellation or output merge semantics. Store readiness and effect-time start checks share the same prerequisite helper. Tests cover initially blocked state, success after one parent, failed-parent refusal, legacy prerequisite enforcement, journal reopen, and leaving the other parent unchanged.

The integrated core, graph, MCP, manual and mixed-domain regression passed
**181 tests** in 7.12s after the join-policy change and malformed-policy guard;
the later full-suite run also includes both.


**MCP-generated verification increment (2026-12-01).** The outcomes MCP
surface now has `outcomes_validate_python_effect`. It resolves an applied
effect from the canonical journal, requires the current intent revision, runs
only Ozagia's bounded diff and Python syntax checks, and records its own
validator evidence through the evidence and outcomes stores. It accepts no
caller-selected command or free-form evidence payload. A stale artifact yields
failed/stale evidence, which the store refuses for a successful attempt.
Focused MCP/graph-surface/harness tests passed **125 tests** in 39.02s,
including exact retry replay and stale-artifact refusal. The later full suite
above includes this increment. This improves local harness progress/evidence
parity but does not provide arbitrary test execution or approval authority.

**Validator TOCTOU and clock-provenance correction (2026-12-01).** The
shared `validate_effect` path now hashes its Python target after the fixed
checks and records `target_unchanged_after_validation`; a concurrent edit
marks evidence stale even without an optional test command. A deterministic
MCP regression changes the file between syntax parsing and the final digest
check and verifies that success is refused. MCP no longer accepts an observed
time from its caller: it records Ozagia process time and recovers that stored
time when replaying the same idempotency key. The corrected effect/CLI/MCP/graph
regression passed **92 tests** in 7.74s; the 7,852-test repository-wide run
above includes the correction.

**Local calendar-file import increment (2026-12-01).** `ozagia outcomes calendar-import`
reads a caller-selected bounded UTF-8 `.ics` export, defaults
to `inspect`, hashes source identity and UIDs, and atomically journals the
snapshot, per-event sequence/provenance, and changed occurrence revisions.
Repeated imports are idempotent; stale event sequences and changed start times
at an unchanged sequence refuse before append. Date-only entries use a pinned,
configurable IANA timezone (UTC default); missing events are not cancellation
signals.
The adapter rejects unsupported recurrence, detached events, tentative status,
floating times, malformed or duplicate UIDs, and unavailable/ambiguous local
times before writing. It accepts a source cancellation only for a previously
imported UID at a higher sequence; omission from an export still does not
cancel. Cancellation and executor-entry claims share the journal lock, so
cancellation that wins first prevents the callback, while committed in-flight
work is not interrupted. The combined calendar import, due-page, cancellation,
occurrence, CLI and core regressions passed **134 tests**; changed-file Ruff, docs generation, repo
overview and diff checks passed. This verifies a local file source only, not
live calendar synchronization, notification delivery, external-effect
deduplication or supervised catch-up. Stage 4 remains incomplete.

**Repository-wide verification refresh (2026-12-01).** After the calendar
import, timezone semantics, due-page CLI, and corresponding tests/docs landed,
the full suite passed **7,871 tests, 30 skipped, 8 multiprocessing fork
deprecation warnings** in 772.02s. This supersedes the 7,852-test snapshot
above. It verifies the combined repository test suite; it does not establish
the outstanding Stage 2–7 external, empirical or operator-run exit evidence.
It includes the stale-`SEQUENCE` and cancellation executor-fence changes; the
134-test calendar, CLI and core regression run above provides focused coverage
for these contracts.

## Current-state reconciliation (2026-12-01)

Later increments in this report supersede these earlier snapshot statements:

- Stage 2 typed joins support both `all` and `any`; `any` requires one
  successfully completed typed parent. Cross-surface error parity and broader
  mutation parity remain open.
- Stage 3 local execution injects the exact active expertise versions pinned to
  an attempt. The paired held-out scorer exists, but no empirical paired cohort
  or independently sourced labels have been collected. The quota calibration
  evaluator is a simulated/offline analysis of caller-supplied readings; real
  provider metering and enforceability evidence remain open.
- Stage 5 now journals lease handoff and local stale-generation fences, with a
  subprocess reopen/resume test. Remote target fencing, distributed
  cancellation/revocation and peer transport remain open.
- Stage 7 has an optional journal-backed cooldown reservation for coarse
  release buckets. Payloads remain ephemeral and there is no upload/download
  path, authenticated cohort membership or independent-publisher disclosure
  control.

These corrections update inventory only. No Stage 2–7 exit is established by
local fixtures; live/model/provider and external effects remain approval-gated.


**Stage 3 operator-attention measurement capture (2026-12-01).** A distinct
`operator_attention` measurement records a directly timed bounded interval.
The journal summary reports `operator_attention_ms` separately from elapsed run
`duration_ms`; the CLI exposes the event. Fifteen focused measurement and
forecast-CLI tests pass, including the separation check. This is collection
infrastructure only: no real attention sample has been entered, and manual
measurement is unauthenticated.


**Stage 4 reschedule admission-deduplication regression (2026-12-01).** A
restart test replays an earlier admitted work item, adds a newer schedule
revision, and confirms that the same work cannot be admitted again. The
conflict leaves the journal cursor unchanged and creates no attempt. The Stage
4 calendar-event suite passes **21 tests** after this regression. This proves
local work-admission deduplication only; it does not prove external message
delivery deduplication or supervised downtime recovery.


**Stage 2 stale queued-work parity (2026-12-01).** Work creation accepts an
optional expected current revision through the canonical store, manual adapter,
CLI and MCP. A regression submits the same stale request through each surface,
checks the shared `outcomes.stale` result and verifies no cursor or work-item
change. The focused error-parity/manual/MCP/CLI attempt suite passed 26 tests;
this closes stale precondition parity for queued-work creation only, not the
remaining mutation or authorization parity.

**Stage 2 and 4 replay/parity increments (2026-12-01).** Queued-work creation
accepts an optional expected revision through the canonical store, manual,
CLI and MCP paths. A shared stale request returns `outcomes.stale` on each
surface and appends no record or work item. The regression complements the
invalid-workflow validation parity case; it does not establish general
mutation or authorization parity. Stage 4 now also tests that, after journal
reopen, a rescheduled occurrence cannot admit work already admitted by an
earlier schedule revision. The conflict leaves the cursor unchanged and
creates no attempt; this proves local admission deduplication, not external
notification delivery deduplication.

**Repository-wide verification refresh (2026-12-01).** After the attention
capture, cross-surface stale-work precondition and rescheduled-occurrence
regressions, the full suite passed **7,880 tests, 30 skipped, 8
multiprocessing fork deprecation warnings in 771.68s**. The combined focused
measurement/forecast, parity, calendar and provider-fixture regression passed
**65 tests**; changed-file Ruff, generated docs, overview and diff checks
passed. This supersedes the 7,871-test snapshot above, without establishing
any Stage 2–7 exit.

**Stage 3 manual expertise authoring (2026-12-01).** `expertise-define` now
records bounded local content as an immutable version with provenance refs and
applicability; the manual adapter delegates to the same canonical store. New
versions remain inactive and activation still requires separate exact terminal
confirmation. The initial resume-from-state candidate is documented for
operator review and adaptation. The focused CLI test verifies persisted source
refs/applicability and inactive state. No expertise effect has been measured;
held-out comparison remains open.


**Latest verification (2026-12-01).** After adding the manual expertise
definition CLI and inactive resume-from-state candidate, the full suite passed
**7,881 tests, 30 skipped, 8 multiprocessing fork deprecation warnings in
771.77s**. The focused expertise CLI, API, package and manual-adapter run
passed **27 tests**; changed-file Ruff, generated docs, overview and diff checks
passed. This supersedes the 7,880-test snapshot above.


**Stage 3 expertise dependency readiness (2026-12-01).** Manual expertise
entries may use `applicability.requires_expertise` to declare ID-based
prerequisites. The CLI, manual adapter and read-only MCP tool expose a gap report; start
resolves and pins the transitive active closure, failing closed on missing,
inactive, out-of-scope or cyclic prerequisites. Focused tests prove gap
reporting, transitive attempt/worker-context pins, replay after reopen and cycle
refusal. This adds dependency mechanics, not validated expertise efficacy.

**Stage 3 dependency readiness and verification update (2026-12-01).** Expertise
requirements are now declared in applicability and checked through CLI, manual
and read-only MCP projections. Start resolves/pins the transitive active
closure and replay rejects incomplete or cyclic pin sets. Focused coverage
passed **47 tests**. The full suite passed **7,883 tests, 30 skipped**, with
three failures limited to stale MCP surface snapshots; after updating them, the
surface suite passed **33 tests**. Changed-file Ruff, generated docs and diff
checks passed. This improves implementation readiness only; the held-out
expertise comparison and real attention/outcome cohort remain open.

**Stage 3/4 follow-up regressions (2026-12-01).** Stage 3 focused coverage now
also checks missing and out-of-scope dependencies and fail-closed start. Stage
4 now checks cancellation fencing after canonical journal reopen and retry of
the same occurrence; the executor remains unentered and no duplicate attempt
is created. These tests add local recovery evidence only, not the empirical or
live integration stage exits.

**Stage 2 workflow graph stale-precondition parity (2026-12-01).** Typed
workflow graph writes accept an optional expected revision hash, enforced
atomically inside the canonical writer and included in the idempotency
fingerprint. Store, manual, CLI and MCP paths share the check. Cross-surface
regression confirms stale writes return the typed stale error and leave the
journal cursor unchanged. Focused error-parity/manual/CLI/MCP tests passed 53;
this narrows parity work but does not establish organizational authentication
or complete mutation/error parity.

**Focused cross-stage verification refresh (2026-12-01).** The parity, manual,
CLI, MCP, expertise, graph-surface and calendar-file focused run passed **116
tests, with the cancellation-race regression deselected**; that restart/race
test passed separately. Changed-file Ruff, generated docs and diff checks pass.
The 7,883-pass full-suite run predates the latest parity and edge regressions;
a clean full-suite run is not claimed.

**Stage 7 package applicability type safety (2026-12-01).** Offline import now
requires exact JSON primitive types as well as matching values when checking
recipient applicability, including collection members. Package tests pass.
This prevents bool/integer equivalence from widening compatibility, but package
digests remain integrity checks, not authenticated publisher identity; signer
trust, publication and opt-out remained open at that checkpoint. The signed
fetch path is recorded in the current Stage 7 addendum below.

**Stage 5 local revocation/replay (2026-12-01).** Checkpoint handoff followed
by exact project-scope revocation and a revoke-linked interruption now has a
restart regression. Replay marks the work stale and attempt cancelled, and a
replacement resume refuses before callback entry. The portable-checkpoint
suite passes **22 tests**. Automatic revocation fan-out and remote fencing
remain open.

**Full verification refresh (2026-12-02).** After the Stage 2 MCP
evidence-provenance refusal, Stage 5 cancellation-token replay guard and Stage 7
signed-package lifecycle integration landed, the target-enabled full suite
passed **8,043 tests, 31 skipped, with 8 multiprocessing fork deprecation
warnings in 805.68s** using Python 3.14.8 and the configured remote worker at
`192.168.40.19`. This supersedes earlier full-suite totals. The result verifies
the current local implementation and regressions; it does not close any
remaining empirical, provider, authenticated-identity, operational or human
approval gate.

**Stage 5 actual-host canonical effect reconciliation (2026-12-02).** Extended
the `192.168.40.19` disposable JSON backend smoke to simulate losing the
coordinator's terminal journal write after the remote worker commits the
target and its idempotency receipt. A new `OutcomeStore` reopens the original
coordinator journal and reconciles from the remote receipt; the test verifies
the effect resolves as `observed_applied` and advances the backend mapping once.
The actual-host case plus all four adapter tests pass. Scoped Ruff passes. This
strengthens canonical-journal reconciliation evidence but does not test an
unreachable worker, remote revocation or cancellation of an effect already in
flight; Stage 5 remains open.

**Clean repository-wide verification (2026-12-01).** After correcting the MCP
surface snapshots and adding the latest Stage 2, 3, 5 and 7 local regressions,
`.venv/bin/python -m pytest -q` passed **7,893 tests, 30 skipped, 8
multiprocessing fork deprecation warnings in 772.99s**. This supersedes the
intermediate run that reported stale surface snapshots. External and empirical
stage exits remain open.

**Stage 2 interruption surface parity (2026-12-01).** Work interruption is now
available through the manual adapter, CLI and MCP. All paths forward the same
optional revision precondition and exact revoke reference; a cross-surface
stale request leaves journal cursor/work state unchanged. Focused parity run:
**129 passed**. Respondent identity, MCP trusted human decisions, automatic
revocation fan-out and full mutation parity remain open.

**Stage 4 bounded restartable local recovery (2026-12-01).** The new
`recover_one_due_occurrence` scans a bounded, snapshot-pinned due projection and
runs at most one eligible mapped `proceed` item through the existing fenced
executor path. It skips `inspect`, `notify` and unmapped work, and returns a
continuation cursor. Calendar event tests passed **22 tests**, including a
restart between two eligible occurrences and a gate-refusal case. A live
provider, service loop, notification delivery and full supervised downtime
recovery remain open.

**Latest clean repository-wide verification (2026-12-01).** After adding the
Stage 2 interruption parity surfaces and Stage 4 bounded restartable catch-up,
`.venv/bin/python -m pytest -q` passed **7,895 tests, 30 skipped and 8
multiprocessing fork deprecation warnings in 774.19s**. This supersedes the
7,893-test run above.

**Stage 2 accessible terminal list (2026-12-01).** `outcomes.view.v1` list rows
now carry compact evidence references, enabled operations, all operation
proposals (including disabled/unknown types) and generic unknown-record rows.
Human `outcomes list` presents these as labeled text, alongside status, work,
blocker and outcome. Focused view tests pass **7 tests**. This verifies the
terminal accessible-list contract, not a graphical Home UI or cross-surface
usability.

**Latest verification after the accessible terminal list (2026-12-01).** The
outcomes-focused suite passed **532 tests, 1 skipped**. The repository-wide
suite then passed **7,895 tests, 30 skipped and 8 multiprocessing fork
deprecation warnings in 792.98s**. Generated docs, changed-file Ruff,
overview and diff checks passed. This includes the accessible evidence and
operation list projection and its updated end-to-end text assertion.


**Stage 3 perceived-load capture (2026-12-01).** A new optional measurement
records a 1–7 self-rating linked to same-intent work/attempt and a bounded task
context. Summary returns raw observations and distributions, no mean or
performance inference; timed attention remains separately totaled. This is
measurement tooling only; no real ratings or study results from Ozagia use
have been collected. The capture was informed by 2026 task-context and
task-to-release studies cited in the [provisional baseline](intent_to_outcomes_starting_baseline_2026-12-01.md).

**Verification refresh (2026-12-01).** After exact project-link pins and the
perceived-load measurement landed, the repository-wide suite passed **7,908
tests, 30 skipped, with 8 multiprocessing fork deprecation warnings in
770.16s**. Generated documentation, overview consistency, diff whitespace and
the touched outcomes-file Ruff check pass. A repository-wide Ruff check still
reports four pre-existing lint findings in Dev Manager evidence tests; those
files are outside this plan's implementation slice. This refresh does not
change the stage exit assessment: local implementation is substantial, while
empirical and external-boundary evidence listed above remains open.

**Stage 7 malformed package text (2026-12-01).** Offline expertise package
parsing now maps invalid UTF-8 encoding from unpaired surrogate input to the
typed validation error; a regression covers the malformed local input. The
package test file passes **8 tests**. This hardens local input handling only;
it does not establish authenticated publisher identity or network transfer.


**Stage 2 exact project-link pin (2026-12-01).** Work with one matching link
auto-pins it; multiple matching links require explicit selection; no-link work
remains unpinned and cannot later perform scoped effects/replacement. Attempts
carry the pin; local backend-effect and replacement paths enforce it. Revocation
can stop work on the exact revoked link without affecting work pinned to an
overlapping link. Legacy records replay with no pin and old idempotency hashes
remain stable when the optional argument is omitted. The outcomes-focused suite
passed **536 tests, 1 skipped**. Automatic revoke fan-out remains open.

**Stage 3 perceived-load capture (2026-12-01).** An optional 1–7 context-linked
self-rating can be recorded for same-intent work/attempt. Summary exposes raw
observations and distributions but does not compute an average or infer an
effect; directly timed attention remains separate. No real Ozagia rating has
been collected. Study details and links are in the provisional baseline.

**Latest clean repository-wide verification (2026-12-01).** After exact link
pins for work/attempts and the optional context-linked perceived-load measure,
`.venv/bin/python -m pytest -q` passed **7,908 tests, 30 skipped and 8
multiprocessing fork deprecation warnings in 770.16s**. This supersedes the
7,895-test run above.

**Stage 2 cooperative interruption signal (2026-12-01).** After a
`work.interrupted` record commits, `interrupt_work` now signals a registered
same-process cooperative executor for its active attempt. The threaded
regression confirms that a late worker success cannot override the journaled
terminal interruption. Process-external and remote workers still require a
separate cancellation transport. The interruption suite passes **6 tests**.

**Stage 2 failed-work retry parity (2026-12-01).** The canonical
`retry_work` service is now available from manual, CLI and MCP surfaces. It
requeues only failed work still bound to the current intent revision and keeps
the previous attempt as failed history; it does not launch execution. The
cross-surface fixture verifies store/manual/CLI/MCP all reach queued state.
`tests/test_outcomes_error_parity.py` passes **5 tests**. Remaining Stage 2
mutation/error parity, authenticated organization identity/policy and remote
provider evidence remain open.

**Verification refresh after Stage 2 retry parity (2026-12-01).** The full
suite ran 7,944 tests: **7,911 passed, 30 skipped, 3 failed** because graph
surface expected-tool snapshots did not yet include `outcomes_work_retry`.
After updating those static snapshots, `tests/test_graph_surface.py` passed
**33 tests**. The full suite was not rerun after this test-only correction;
the combined retry/interruption/checkpoint/capacity/package focused run passed
**80 tests**.

**Stage 4 recovery crash-window fix (2026-12-01).** `recover_one_due_occurrence`
now scans current journaled `proceed` admissions as well as schedules without
reevaluation. After restart, it can resume an admission committed before
attempt start or execution result by reusing the original admission and
revision pin. Existing executor-entry claims still return `in_progress`
without reentering the callback. Calendar event and ICS suites pass **40
tests**. A long-running supervisor, external event-source catch-up and
notification recovery remain open.

**Stage 5 wake-claim denial conformance (2026-12-01).** A local regression
confirms a wake request without matching host approval remains pending after
refusal and consumes no approval budget. The wake claim is non-spawning and
model-free; this covers denial only. Inference fallback is still unimplemented,
so Stage 5 fallback conformance remains open.

**Latest clean repository-wide verification (2026-12-01).** After the retry
tool snapshots and Stage 4 admitted-occurrence recovery fix, the full suite
passed **7,915 tests, 30 skipped and 8 multiprocessing fork deprecation
warnings in 770.04s**. This supersedes the intermediate snapshot-only failure
noted above; it does not close the remaining empirical or external stage exits.

**Stage 3 hard-quota start enforcement (2026-12-01).** With active journaled
hard windows, `start_attempt` now requires a fresh reservation tied to the
current work revision; replay checks applicable window coverage and one-use
consumption. Failed-work retries need a fresh reservation, direct transitions
to `running` cannot bypass the gate, and worker/manual/CLI/MCP plus scheduled
recovery pass the reservation ref. Stale readings fail without an append.
Focused quota/manual/CLI/MCP tests pass **37 tests**. Values remain
caller-supplied and uncalibrated against provider meters.

**Latest clean repository-wide verification (2026-12-01).** With the Stage 3
reservation-at-start guard and Stage 7 detached signing included,
`.venv/bin/python -m pytest -q` passed **7,921 tests, 30 skipped and 8
multiprocessing fork deprecation warnings in 771.16s**. This verifies local
replay and package-signature handling, not real metering, publisher key
distribution, external providers or empirical outcome effects.

**Stage 7 detached package publisher signatures (2026-12-01).** An optional
Ed25519 sidecar signs the canonical package digest. CLI verification requires
the exact recipient-pinned PEM public key; signed imports record its SHA-256
fingerprint in provenance and remain inactive. The optional signing extra is
lazy-loaded, signatures/private keys are not journaled, and unsigned v1 import
remains available unless signature is required. Four focused tests cover
signature verification, wrong-key refusal without journal writes, provenance,
duplicate-key rejection and CLI import/export. POSIX CLI use rejects symlinks
and any group/other key-file permissions; other platforms rely on filesystem
ACLs. Key distribution/revocation and network publication/download remain
open.

**Stage 3 quota lifecycle surfaces (2026-12-01).** `ManualOutcomesAdapter`
and local CLI now support reservation admission, settlement and inspection
through canonical journal operations. CLI inputs use bounded JSON snapshots
and explicit required windows. MCP exposes only a paginated read-only quota
projection (max 100 rows/page); it cannot submit meter readings or mutate
quota state. Scheduled recovery carries an explicit occurrence-to-reservation
mapping into the same start guard. Focused quota, surface, calendar, MCP and
graph-surface tests pass **104 tests**; caller-supplied readings remain
uncalibrated against real provider metering.

**Stage 2 branch-denial parity (2026-12-02).** A rejected branch decision is
tested through the store, manual adapter, CLI and MCP. All return the same
typed invalid-state refusal, and the journal cursor, branch selection map and
child work states remain unchanged. The focused error-parity suite passes
**6 tests**; no production change was needed.

**Stage 7 telemetry cooldown atomicity (2026-12-02).** Batch retention and
requested cooldown expiry bounds are validated before reserving a journal
cooldown. A timestamp-overflow regression confirms invalid enqueue input
leaves neither pending payload nor cooldown event. The focused telemetry queue
suite passes **13 tests**. This protects local opt-in privacy state; it does not
authenticate cohorts or coordinate independent publishers.

**Stage 2 stale-retry parity (2026-12-02).** A failed work item pinned to a
superseded revision cannot be retried through store, manual, CLI or MCP. Each
surface reports `outcomes.stale`; replay cursor and failed work state remain
unchanged. This adds one cross-surface failure case; broad mutation parity and
authenticated policy remain open.

**Stage 2 stale attempt-finish parity (2026-12-02).** Succeeding an attempt
against a superseded intent revision refuses as `outcomes.stale` through
store, manual, CLI and MCP. The journal cursor remains fixed and attempts
remain running. The error-parity suite now passes **8 tests**; this test-only
addition was checked after the latest repository-wide suite.

**Stage 2 atomic attempt-start revision fence (2026-12-02).** An optional
expected revision is now checked by the store under its writer lock, before
idempotency replay and attempt creation; CLI and MCP no longer rely on
pre-lock reads, and the manual adapter forwards the same token. Stale attempts
refuse as `outcomes.stale` with an unchanged journal cursor and no attempt
record on every surface. Omitting the token preserves legacy fingerprints.
The focused error-parity/attempt/manual/MCP suite passes **35 tests**; a fresh
repository-wide run is in progress.

**Stage 3 measurement projection integrity (2026-12-02).** Summary reads now
fail closed on malformed raw measurement schema/kind/IDs/timestamps/numeric
bounds/required durations and on duplicate measurement IDs, rather than
silently skipping or deduplicating. Raw-journal regressions pass as part of the
**48-test** measurement/reachability suite. This detects projection corruption,
not fabricated or inaccurate caller-entered observations.

**Stage 3 revision-interval and legacy measurement validation (2026-12-02).**
Present revision hashes are validated against the intent revision graph and the
measurement event's sequence interval. Older records without the field remain
readable with revision inferred from sequence. Decision-recorded and
rescue-steering records must link to an earlier same-run, same-related-ID
request inside that revision interval. Non-object payload/data, unsupported
fields and invalid references fail closed. The measurement/reachability suite
passes **54 tests**. This is journal-integrity evidence, not authenticated
human observations; a full repository run is in progress.

**Stage 6 concurrent local provision (2026-12-02).** A two-instance race
against the same canonical journal confirms one simulated create receipt and
matching adopted result. The capacity fixture and telemetry suites pass
**19 tests**. This does not establish an external provider's idempotency or
release receipt.

**Stage 3 measurement revision provenance (2026-12-02).** New measurement
events retain their revision hash. `decision_recorded` and `rescue_steering`
must match a previous `decision_requested` on the same intent revision, run
and related ID. Mismatches refuse before append, including a request recorded
on an older revision. The combined Stage 2–4 focused suite passes **77 tests**.
This improves provenance integrity; it does not authenticate operator-entered
observations or supply real cohort data.

**Stage 4 bounded local recovery cycle (2026-12-02).**
`run_local_recovery_cycle` processes a bounded backlog on one fixed journal
snapshot, accounts for inspected/unmapped candidates, and returns a stable
continuation cursor. It invokes only the existing journal-claimed `proceed`
executor path. A restart/pagination regression confirms continuation after
store reopen without duplicate execution. Calendar-event tests pass **25**;
long-running watchdog supervision, external calendars and notification
delivery remain open.

**Stage 4 bounded supervisor loop (2026-12-02).** The embeddable
`supervise_local_occurrences` loop polls with injected clock/wait/stop
callbacks, caps cycles, and preserves snapshot/cursor while draining backlog.
Tests verify stop before side effects, due work becoming eligible between
polls, stop after execution, fixed-snapshot behavior under concurrent journal
append and a bounded idle cycle limit. Calendar tests pass **29**. An installed
OS service/watchdog, process manager and external event/notification delivery
remain open.

**Stage 5 prohibited implicit fallback refusal (2026-12-02).**
`resume_once` documents and enforces explicit executor injection. With no
callable executor, it refuses before appending worker replacement or resume
admission; journal reopen confirms the original worker and lease generation
remain active. The checkpoint suite passes **24 tests**. This proves refusal
when no executor is supplied; authorized model fallback and remote fencing
remain unimplemented.

**Latest repository-wide verification (2026-12-02).** After the quota
lifecycle surfaces, scheduled-recovery mapping, branch-denial and stale-retry
parity, telemetry cooldown atomicity, measurement revision provenance and
bounded local recovery and supervisor loops, Stage 5 missing-executor refusal,
Stage 2 writer-locked attempt-start revision fencing, Stage 3 fail-closed
measurement summaries, Stage 6 concurrent fixture provision, and Stage 3
revision-interval validation of new and legacy measurement events,
`.venv/bin/python -m pytest -q` passed **7,950 tests, 30 skipped and 8
multiprocessing fork deprecation warnings in 800.72s**. This supersedes the
7,944-test snapshot; empirical and external-provider stage exits remain open.

**Stage 2 settings transaction harness parity (2026-12-02).** The manual adapter and MCP now expose repository settings preview, gate, apply and rollback. MCP cannot record approval; apply and rollback require an exact approved decision created separately through the interactive CLI. Regressions verify that an unapproved apply leaves both the settings file and journal unchanged, approved apply/rollback work through the canonical journal, and a harness preview targets only the selected worktree. The focused MCP, settings, graph-surface, manual-adapter and harness suite passes **155 tests**; Ruff, generated-doc freshness and `git diff --check` pass. This closes one local harness/API surface gap but does not establish full Stage 2 parity or the authenticated identity and policy exit.

**Repository-wide verification after Stage 2 settings harness parity (2026-12-02).** The full `.venv/bin/python -m pytest -q` run passed **7,951 tests, 30 skipped and 8 multiprocessing fork deprecation warnings in 771.40s**. This supersedes the 7,950-test snapshot above. No Stage 2–7 exit is established by this suite; empirical, identity/policy and external-provider evidence remains outstanding.

**Historical additional local increments (2026-12-02; MCP evidence behavior superseded by the provenance audit below).** MCP briefly exposed revision-pinned caller-claim evidence, later removed because caller refs were unauthenticated. The Stage 4 supervisor accepts a paired occurrence cursor and fixed journal snapshot sequence so a bounded backlog can continue after journal reopen without rerunning completed items. The combined MCP, graph-surface, error-parity, calendar, harness, settings and manual-adapter suite passes **195 tests**. The full repository suite including these increments passes **7,962 tests, 30 skipped and 8 multiprocessing fork deprecation warnings in 780.12s**. These local slices do not establish authenticated evidence or external event/service exits.

**Stage 5 prohibited implicit fallback conformance (2026-12-02).** A fake graph executor returns an uncertain result and is called exactly once; the work remains waiting with one uncertain attempt and no retry/fallback executor is entered. The peer-dispatch suite passes **3 tests** with scoped Ruff and diff checks. No model fallback runner exists, so authorized fallback remains unimplemented; remote fencing and process-external cancellation remain open.

**Stage 3 resume-to-first-useful-action measurement (2026-12-02).** The new `first_useful_action` record links to a prior resume within the same run/revision; time ordering, one marker per resume, and absence of caller-supplied duration are validated. Summaries derive elapsed wall time and CLI presentation keeps it distinct from operator attention. Measurements, reachability and CLI suites pass **102 tests** with scoped Ruff and diff checks. This enables later empirical capture but adds no observations; real user runs remain required. The repository-wide run including this measurement path and Stage 5 prohibited-fallback conformance passes **7,962 tests, 30 skipped and 8 warnings in 780.12s**.

**Stage 7 prepared-payload enqueue guard (2026-12-02).** The queue now accepts only an unchanged payload produced by `prepare_batch`; a raw mapping or modified cohort bucket is refused before enqueue. This prevents accidental API bypass of minimum-cohort suppression. The guard is not authentication against malicious same-process code and supplies no genuine membership proof. Telemetry queue tests pass **14 tests** with scoped Ruff and diff checks; publication, authenticated cohorts and remote fetch remain open.

**MCP process signal cleanup (2026-12-02).** Full-suite verification found the MCP server CLI kept its SIGTERM handler installed after `main()` returned, which could interfere with later process tests. `main()` now restores the prior handler in `finally`. The focused MCP server suite passes **42 tests**; the restoration regression plus the three affected process/concurrency tests pass **5 tests**. The repository-wide rerun after this fix and the Stage 7 payload guard passes **7,964 tests, 30 skipped and 8 warnings in 791.86s**.

**Latest repository-wide verification (2026-12-02).** Following the Stage 7 prepared-payload enqueue guard and MCP SIGTERM-handler restoration, `.venv/bin/python -m pytest -q` passes **7,964 tests, 30 skipped and 8 multiprocessing fork deprecation warnings in 791.86s**. This supersedes the 7,962-test snapshot. The run includes the process/concurrency tests that failed before the handler lifetime fix; those now pass.

**Stage 7 disabled publication API contract (2026-12-02).** The companion
website Worker has a local D1-backed contract for already-aggregated telemetry:
publisher token auth, strict allowlist and minimum bucket 20, idempotent
publication IDs, a 30-day coarse-dimension cooldown, public fetch of aggregates,
whole-publication withdrawal tombstones, and expiry cleanup. Five Node tests
run against an injected fake D1 binding. Current Wrangler config has no D1
binding or publisher token, so requests return 503 and nothing is published.
Publisher authentication does not authenticate cohort membership or prove the
claimed threshold; multiple journals/publishers can still differ, and member
deletion cannot be applied without re-aggregation. No live Cloudflare resource,
secret, upload, or retention verification was used. Stage 7 remains open.

**Stage 1B local HyperQwen smoke (2026-12-02).** The graph-mode harness
completed an isolated synthetic coding task against the local HyperQwen
`qwen3.8-27b` service documented in `/home/matt/code/setup`. The model fixed a
toy function, ran two passing tests and returned a report. This demonstrates
the local conversational harness path, but the task did not create an Ozagia
outcomes intent, approval, effect or decision. It does not replace the first
three real outcome measurements or replicated independent-frame experiment; details and
artifact hashes are in the [Stage 1B pilot evidence](intent_to_outcomes_stage1b_native_pilot_2026-11-30.md).

**Stage 5 first cross-host checkpoint resume (2026-12-02).** A bounded SSH
executor used strict host-key checking to dispatch a typed task and portable
checkpoint to `matt@192.168.40.19` (`SFFPC`). The stdlib-only temporary worker
validated checkpoint scope/hash and next node; the coordinator kept the
canonical journal, reopened it, and confirmed success under the replacement
worker at lease generation 4. The focused real-host test suite passes **10
tests**, with Ruff and `git diff --check` clean; temporary remote files were
removed and no persistent service was installed. This proves a constrained
remote resume path only. The worker has no model, journal, gate, approval or
effect APIs. At the time of this checkpoint-resume test, remote target
fencing, partition reconciliation against the single canonical journal and
concurrent remote peers remained open. The later 2026-12-02 refresh below
records a constrained canonical-journal single-target fence; Stage 5 remains
incomplete.

**Stage 4 local notification transport (2026-12-02).** A stdlib ntfy adapter
now accepts only an explicit literal-loopback HTTP origin, bypasses proxies,
rejects redirects, bounds title/body/receipt sizes and verifies the server's
topic/message receipt. Sixteen unit tests pass. A disposable loopback ntfy
container delivered a message on a random topic to a subscriber; receipt ID,
title and body matched. The container had no volume and both it and the
`docker.io/binwiederhier/ntfy:latest` image were removed after the smoke test;
no image digest was retained. No HA credential or hosted service was used.
This provides a direct local transport starting point only; the adapter
is not wired to calendar events, the canonical journal or supervised dispatch.
Notification policy/dedupe, restart catch-up and external event-provider
recovery remain open.

**Combined verification refresh without SSH target (2026-12-02).** The complete
`.venv/bin/python -m pytest -q` run after the HyperQwen evidence, SSH worker
and local ntfy adapter passes **7,989 tests, 31 skipped and 8 multiprocessing
fork deprecation warnings in 859.37s**. The SSH host-only test is gated on
`OZAGIA_SSH_WORKER_TARGET`; without it, that one test skips. Its separate
authorized run against `matt@192.168.40.19` passes all **10 SSH tests**. The
combined focused SSH/ntfy suite passes **25 tests, 1 skipped**; changed-file
Ruff, diff check, and repository-shape check pass. Full empirical and
operational stage exits remain open.


**Stage 5 two-host graph peer increment (2026-12-02).** A second actual-host
SSH case now completes a distinct gated branch on `192.168.40.19` while the
coordinator runs the other branch and joins only after both succeed. Exact gate
rejection starts no attempts; an unsupported remote operation remains
`uncertain` in the coordinator journal. Reopen/replay retains the successful
branch/join history and admits no duplicate work. With the host target set, the
SSH suite passes **11 tests**. This proves sequential local/remote peers over
one coordinator-owned journal; it does not prove concurrent peers, independent
journal replication or partition recovery. The later constrained remote
effect adapter is recorded separately below.


**Stage 3 local HyperQwen frame pilot (2026-12-02).** A pre-registered
graph-mode comparison on fresh worktrees held task, tools and workspace
constant while varying only one legacy-caller evidence item. All six visible
checks passed; the hidden `timeout=0` requirement passed **3/3 with the evidence
and 0/3 without it**. A single related A-style retry-default transfer case
passed **1/1**. No rescue prompts were used. The registration, run, transcript
hashes, times and full limitations are in the [frame-smoke report](intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02.md). This is a
useful model-specific pilot signal, not causal evidence, an independent
held-out study or a real Ozagia outcome. Unknown sampling default, one task,
and a held-out case sharing the same falsy-value pattern limit the inference.

**Stage 5 sandbox fence prototype (2026-12-02).** The fixed-path remote test
fixture rejects stale generation and wrong-base writes on `192.168.40.19`,
preserves target contents on refusal, and reopens state across fresh remote
processes. The focused SSH suite passes **12 tests**. Sandbox permissions,
symlink checks, locking and fail-closed split-write behavior are covered. This
does not call the canonical effect adapter or journal and does not prove
production remote-target fencing; the remote target/sidecar two-file update
needs a recovery contract. See the Stage 5 delivery-plan addendum.

**Final target-enabled full verification (2026-12-02).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`, `.venv/bin/python -m pytest -q`
passes **7,992 tests, 30 skipped and 6 multiprocessing fork deprecation
warnings in 798.37s**. All three actual-host SSH conformance cases ran; the
prior full run without the target skipped the host-only cases. Changed
SSH/ntfy files pass scoped Ruff, `git diff --check` passes, and
`ozagia overview --check REPO_SHAPE.md` reports that stable repository shape
matches. Live HyperQwen and ntfy calls ran separately; the paired-frame
results are in the [HyperQwen pilot report](intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02.md).
Full empirical and operational stage exits remain open.

**Current-state refresh (2026-12-02).** A disposable local HyperQwen 3.8 27B
conversation selected `outcomes_work_add`, received its MCP stdio result,
selected read-only `outcomes_show`, received that result, and returned a final
response. Journal reopen showed one queued item and no attempts, gates,
decisions or effects. The [sanitized evidence and rerunnable script](intent_to_outcomes_stage2_hyperqwen_mcp_smoke_2026-12-02/)
preserve the prompt, tool schemas, model arguments, receipts, final response
and artifact hashes. This is a bounded conversation, not a completed outcome,
approval path or the full Stage 2 surface exit.

Stage 4 now has an explicitly invoked journaled local ntfy dispatcher with
append-before-send, receipt binding and replay validation of the due-time
window. Fifty focused tests pass; real ntfy 2.38.3 loopback delivery reopened
as `sent`. Automatic due dispatch, a live calendar source and supervised
downtime recovery remain absent.

Stage 5 now has a constrained `SSHJsonBackendAdapter` for one `issue.json`
inside a random sandbox on `192.168.40.19`. It shares `OutcomeStore`'s effect
prepare/complete/reconcile path; the worker computes the request digest,
locks CAS/reconciliation and persists per-effect receipt/tombstone data. Local
guards prevent unlink, scope revocation and mapping change while affected
effects are unresolved. Focused adapter/executor tests pass **26 passed, 4
skipped**; one actual-host disposable write/reopen/reconcile smoke and changed-
file Ruff pass. This is integrated single-target fencing evidence, while
remote revocation/partition recovery and process-external cancellation remained
open at this adapter increment, before the acknowledged cancellation slice
recorded below. The worker still does not read the canonical journal; preserve
one authoritative workflow store rather than adding a replica. An optional exact-`work_id`
admission selector now lets distinct peers claim separately assigned items
while retaining current-state validation and canonical journal locking.

The local+SSH concurrent graph-peer test uses two local processes sharing one
coordinator journal and a deterministic remote worker on `192.168.40.19`. The
branches overlap, both succeed, and the join checks both completed records.
The host test passed three consecutive runs; the affected outcomes/peer/SSH
suite passes **89 tests** with Ruff clean. This demonstrates concurrent
graph-only execution across the local/SSH boundary, not peer recovery after
partition. The later cancellation slice below proves cooperative stop only
for the deterministic allowlist while the host is reachable. The remote worker
does not read workflow state; the canonical outcomes journal remains the sole
workflow store.

Stage 6 now has an opt-in local Podman provider conformance run using the
preloaded immutable image, `--pull=never`, no network, read-only root and
bounded resource limits. Create/inspect/reopen/zero-work/drain/release and
receipt replay passed; an enrolled-host claim/session remained unchanged.
Two focused tests and Ruff pass, and the labeled disposable container was
removed. Cloud credit/cost evidence, shared-pool return and broader capacity
behavior remain open.

These additions are conformance evidence and do not change stage exits. Stage
3 still lacks independent expertise-held-out results and real operator
measurements. The resume-from-canonical-state candidate and the legacy
`timeout=0` frame pilot test different interventions; no comparison was
fabricated from that mismatch. A valid next pilot needs preregistered matched
cases from real Ozagia work with independently checked outcomes and explicit
stop/escalation cases, then verified result, runtime, rescue/recovery and
authoring/review overhead. Stage 7 still lacks authenticated cohort
publication/fetch.
The canonical `<state>/outcomes/` journal remains the only workflow writer.

**Stage 2 supported harness refresh (2026-12-02).** `ozagia agent --mcp coding`
now accepts repeatable `--mcp-tool-allow` options and an explicit deny-all
switch. The MCP server filters both discovery and direct calls; unknown
configured tools fail closed. `tests/test_mcp_server.py` and
`tests/test_harness_opencode.py` pass **129 tests**, with scoped Ruff and
`git diff --check` clean. A local HyperQwen 3.8 27B OpenCode run used the
supported harness on a disposable Git project, completed one queued
`outcomes_work_add` and read-only `outcomes_show`, and received a server denial
for an unavailable `dev_context` call. Reopened state showed one queued item
and zero attempts, gates, decisions, evidence or effects. The sanitized trace
is in the [Stage 2 smoke evidence](intent_to_outcomes_stage2_hyperqwen_mcp_smoke_2026-12-02/).
This closes the supported harness proof gap for this bounded round trip;
broader mutation/manual lifecycle parity remains open, so Stage 2 does not
pass.

**Stage 2 manual evidence revision parity (2026-12-02).** Manual evidence
recording now requires the current revision; a caller cannot disable that
precondition. Stale evidence and explicit downgrade attempts leave the journal
unchanged. The focused manual/mixed-domain suites pass **10 tests**. See the
[Stage 2 manual parity result](intent_to_outcomes_stage2_manual_parity_2026-12-02.md).
This resolves one parity discrepancy; broader mutation/error parity and
organization identity remain open.

**Stage 4 locally supervised ICS-file polling bridge (2026-12-02).**
`ICSFileSource` reads one bounded regular-file snapshot, refuses final-component
symlinks, enforces the effective UID owner by default on POSIX, compares file
identity across open and refuses an in-place change during read. The exact
snapshot bytes are parsed/imported through `OutcomeStore`; raw source content,
file path and raw event UID are not persisted. `supervise_ics_file_source`
polls before every bounded supervisor cycle. A deterministic test updates the
source between polls with a newer schedule revision, restarts/reopens the
canonical journal, and confirms one execution with no duplicate retry. Stale
sequence, symlink, wrong owner and oversize files are refused without journal
append. The local file is a synchronized export seam, not a live calendar
provider; installation under a persistent OS watchdog and notification plus
named-approver end-to-end routes remain open, so Stage 4 does not pass.

**Stage 4 packaged import-only timer (2026-12-02).** The `calendar-import` CLI
now delegates to that same hardened snapshot reader, and a regression verifies
symlink rejection leaves the canonical journal unchanged. Optional systemd
user service/timer examples under `examples/systemd/user/` invoke only
`--policy=inspect`, use a private network namespace and a bounded run, and do
not dispatch work. Both units pass `systemd-analyze verify`; the focused CLI,
ICS-source and unit tests pass **24 tests**. They remain examples: no unit was
installed or enabled, and provider recovery, supervised work dispatch and
named-approver notification remain unproven.

**Stage 4 transient systemd/ntfy integration (2026-12-02).** A transient
`systemd --user` oneshot imported a due occurrence from a local ICS snapshot,
kept its required gate pending, sent an advisory through rootless local ntfy
2.38.3, then reopened the one canonical outcomes journal. The receipt matched;
there was no decision, attempt or effect, and return-to-work still surfaced the
approval request. The service completed successfully in 135 ms. This proves one
bounded local integration path but not an installed persistent supervisor,
external calendar recovery, automatic notification scheduling or a human gate
decision. See the [integration report](intent_to_outcomes_stage4_systemd_local_notify_2026-12-02.md).

**Verification refresh (2026-12-02).** The latest target-enabled
`.venv-plan-verify/bin/python -m pytest -q` on Python 3.13.16 passes **8,041
tests, 31 skipped and 12 multiprocessing fork deprecation warnings in
821.63s**, including all enabled SSH host cases, the Stage 2 conflicting-
idempotency and manual-approval refusal regressions, Stage 4's hardened CLI
calendar import, Stage 5's uncertain-disconnect recovery, the Stage 6 fresh
observation-session regression, and Stage 7 fetch/import and signature checks.
Changed outcomes, adapter and test files pass scoped Ruff. Repository-wide
Ruff reports four existing F841/F401 findings in unrelated Dev Manager
evidence tests. `git diff --check`, `sha256sum -c` for the Stage 2 HyperQwen
smoke artifacts, and `ozagia overview --check REPO_SHAPE.md` pass; the latter
reports stable shape matches with snapshot timestamp/HEAD differences only.
The three-test opt-in Podman lifecycle suite passed separately on Python
3.13.16, including an actual cached-image rootless provider lifecycle and
stale-session drain refusal; the actual loopback
ntfy delivery was received and replayed as sent, and the Stage 5 actual-host
disposable SSH write/reconciliation smoke passed. The Stage 7 disabled-by-default
D1 contract separately passes 12 native Node tests across cohort and package
APIs, including Worker-level route dispatch, fail-closed behavior and scheduled
expiry cleanup.
These increments improve local conformance without closing the
remaining empirical, supervised-service, remote partition/effect-cancel,
cloud-cost or authenticated-publication exits. The Stage 4 timer examples are
not installed; actual network-partition recovery remains unproven.

**Stage 5 lost SSH result fault injection (2026-12-02).** A local transport
fixture now disconnects after remote dispatch. The coordinator records an
uncertain attempt, reopens with the work still waiting, and refuses to launch a
duplicate attempt on the next dispatch tick. Six focused SSH executor tests
cover disconnect, timeout, malformed response and refusal paths; scoped Ruff
passes. This is fault injection over the local transport wrapper, not evidence
of recovery after an actual network partition; remote fencing and effect-op
cancellation remain open.

**Stage 2 work-create idempotency conflict parity (2026-12-02).** Reusing one
work-create idempotency key with a different payload returns the same
`outcomes.conflict` code through the store, manual adapter, CLI and MCP. The
focused regression confirms no extra journal record or work item is written.
This closes that one conflict mapping case; authorization errors and broader
mutation-specific parity remain open, and no Stage 2 exit is established.

**Stage 6 Podman recovery-session regression (2026-12-02).** The local
provider now uses a fresh default observation session after adapter recreation.
The opt-in rootless Podman lifecycle test reopens the provider and verifies
that the old zero-work observation cannot authorize drain; a new current-
session zero-work observation is required. Against the preloaded immutable
Python image, the focused Podman suite passed **3 tests** with scoped Ruff.
The adapter removed its uniquely labeled disposable container, made no image
pull or network request, and left enrolled-host capacity unchanged. This is
actual local-provider evidence; shared-pool return and cloud release receipt/
cost evidence remain open, so Stage 6 does not pass.

**Stage 2 manual approval refusal (2026-12-02).** `ManualOutcomesAdapter` no
longer accepts `record_decision` writes: actor labels cannot establish a
trusted approver. Tests verify the call leaves the canonical cursor unchanged;
manual branch selection and consultation resolution still require an existing
exact decision. The TTY-confirmed CLI remains the only current human decision
path. This closes the untrusted manual approval bypass, not organization-level
identity, authenticated consultation respondents, or the broader Stage 2 exit.
The store's decision method is documented as a trusted internal primitive,
not an authentication boundary; actor strings remain audit-only.

**Stage 2 dependency-blocked attempt-start parity (2026-12-02).** A typed
dependent work item cannot start before its prerequisite completes; store,
manual, CLI and MCP all return `outcomes.invalid_state` without changing the
cursor, work state or attempts. The error-parity suite passes **11 tests**.
This covers one readiness refusal path, not the broader authorization and
mutation-parity exit.

**Stage 7 signed expertise package transport (2026-12-02).** A bounded
`expertise-fetch` CLI path now retrieves one exact package version from an
allowlisted HTTPS host, refuses redirects and oversized/slow responses,
verifies package identity, digest and detached Ed25519 signature against the
recipient's locally pinned public key, and imports it inactive into the
canonical journal. The companion Worker has a disabled-by-default D1 endpoint
for publisher-token-gated immutable publication and public retrieval; D1 and
token remain unconfigured. The Python fetch/package/CLI/signing suites pass
**26 tests** using an in-process loopback server, and the Worker API suites pass
**12 fake-D1 tests**. No public service was contacted, package was published,
or expertise activated. Actual publication/fetch/activation/revocation, signer
operations and authenticated cohort membership remain unproven; Stage 7 stays
open.


**Stage 2 authenticated-respondent refusal (2026-12-02).** The manual adapter
now rejects consultation responses because its API has no trusted respondent
identity. A caller-supplied label cannot establish quorum membership. Tests
verify no event is appended on refusal and cover the authenticated canonical
writer path separately (**17 passed** across manual and consultation suites;
scoped Ruff passes). Organization identity and authenticated API respondents
remain open.

**Stage 5 remote cancellation-token replay guard (2026-12-02).** Remote
cancellation tokens are now single-use; a replay is refused without replacing
the original worker control record. Three focused tests cover reuse, acknowledged
cancellation and effect-operation refusal; scoped Ruff and `git diff --check`
pass. This local regression does not establish cancellation during a network
partition.

**Stage 1B local HyperQwen-managed workflow (2026-12-02).** The supported
`ozagia agent` harness produced a bounded documentation proposal in an
isolated project snapshot; MCP tools were denied and no model file edits were
accepted. The proposal was applied through `effect-local`, checked with
`git diff --check`, CLI-help and bounded content assertions, then replayed as a
duplicate without a second write. After journal reopen, the exact human-review
gate remained pending and the intent state was `waiting_decision`. The real
local workflow evidence is recorded in the [pilot report](intent_to_outcomes_stage1b_hyperqwen_managed_pilot_2026-12-02/README.md).
This establishes the model-backed local workflow path but not operator approval,
attention/context measures, or Stage 1B/3 empirical exit.

**Stage 7 integrated local signed-package lifecycle (2026-12-02).** A new
regression covers local signed fetch → inactive import → explicit compatibility
gap → activation → attempt pin → revocation → journal reopen. It confirms the
historical attempt pin is unchanged and later attempts cannot use the revoked
version. The focused fetch/expertise/package/signing/CLI suites pass **41
tests**, with scoped Ruff and `git diff --check` clean. No public D1 service,
publisher or cohort membership was used. This is stronger local lifecycle
coverage; authenticated membership, live publication/fetch and an independent
usefulness evaluation remain Stage 7 exit gaps.

**Stage 6 cloud-provider gate audit (2026-12-02).** Local rootless Podman and
ambiguous-create fixtures do not prove provider-backed reconciliation, external
shared-pool return or a cloud release receipt/cost. No provider/Docker service,
credit coverage or approved spend allowance is currently identified in the
plan evidence. No provider was contacted and no spend was incurred. The next
required input is the provider/service and credit scope plus a bounded spending
allowance; only then can a disposable tagged lifecycle produce authoritative
receipts and metering.

**Stage 2 MCP evidence-provenance refusal (2026-12-02).** MCP now refuses
arbitrary `outcomes_evidence_record` writes because it has no provenance
verification boundary. The error is `outcomes.invalid_request`; the journal
cursor remains unchanged, and a successful attempt cannot finish using a
caller-invented evidence reference. The fixed Python-effect verifier remains
available. MCP/graph-surface/server suites pass **99 tests**, scoped Ruff
passes. Authenticated operator evidence and broader parity remain open.

**Stage 6 real local Podman lifecycle (2026-12-02).** The opt-in adapter test
ran against a cached immutable Python image with rootless Podman and passed in
7.97s. It exercised create/start/inspect, journal reopen with fresh work
observation, drain/stop/release and resource absence; it also confirmed the
independent enrolled-host claim was unchanged. The container had no network,
mounts or devices and used bounded resources. No image was pulled. This closes
a real local-provider conformance slice only; the cloud provider/credits,
shared-pool external return, cloud receipt and cost criteria remain unproven.

**Stage 3 real-case preregistration and scorer cost handling (2026-12-02).** A
blank operator-fillable protocol now captures independent source/acceptance
criteria before dispatch, task-source distinction, frozen inputs, expertise
applicability and exact pin, comparison order, independent review, model/harness
identity, overhead, evidence and directly observed attention. No tasks have
been registered and no effect is claimed. The paired scorer now takes `null`
for unmetered run or expertise-preparation costs; output schema v2 propagates
unknown totals and deltas instead of reporting a false zero. Focused scorer and
CLI regressions verify both unknown and explicitly known zero cost. Stage 3
still lacks real held-out cases, validated forecast cohorts and quota/provider
metering calibration. See the [preregistration sheet](intent_to_outcomes_stage3_real_case_preregistration.md).

**Full verification after latest Stage 3–6 increments and Stage 4 CLI dispatch (2026-12-02).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passed **8,048 tests, 31 skipped, with 8
multiprocessing fork deprecation warnings in 811.38s** on Python 3.14.8. The
suite includes Stage 5 actual-host lost-response reconciliation and Stage 3
unknown-cost scorer semantics. The Stage 6 real Podman lifecycle and Stage 4
transient systemd/ntfy flow were run separately as opt-in integration checks.
Scoped Ruff and `git diff --check` pass. No open Stage 2–7 exit gate is
converted to complete by this test result.

**Stage 4 loopback notification CLI (2026-12-02).** The tested one-shot
notification adapter is now reachable through `outcomes
calendar-notify-local`. The command requires a due `notify` occurrence and a
journaled hold; it restricts the origin to literal loopback, reads a bounded
message file, records intent before send, and refuses retry after uncertain
delivery. Six focused CLI/dispatch tests pass. An actual local ntfy 2.38.3 run
matched the HTTP receipt to the journal after reopen while preserving the
pending review gate and creating no decision, attempt or effect. Persistent
event recovery and named-human decision verification remain Stage 4 gaps.

**Stage 5 remote effect cancellation fence (2026-12-02).** The disposable
`replace_json` worker serializes cancellation and the target's atomic rename
under the same per-token control lock. If cancellation wins, the worker returns
a typed `no_write` receipt (`cancelled: true`, unchanged observed revision,
no new revision); the adapter validates it and closes the canonical effect as
failed/no-write before returning `state: cancelled`. If the rename wins, the
worker records `completed` under that lock, the executor preserves the
original response, and the adapter records/returns `applied`, even when a
cancel request arrives during response serialization. Deterministically
instrumented tests passed both race orderings on `matt@192.168.40.19` (**2
passed**). A pre-dispatch revoked-scope regression refuses before remote
mutation. The focused SSH suites pass **19 tests, 9 host-gated skips**; scoped
Ruff and `git diff --check` pass. This is a reachable-worker point-of-effect
fence for this one JSON target. `run_once` creates a cooperative cancellation
event, and the SSH executor can observe it. But canonical interruption refuses
while a backend effect is unresolved, which is the interval covering the
remote write. Therefore journaled in-flight revocation cannot trigger this
adapter's mid-effect fence. The journaled cancellation request now preserves
the unresolved effect and active attempt while it signals a same-process
executor and makes pending requests observable through canonical-journal
polling to other processes. It pins exact revision/attempt/lease/effect identity,
blocks another effect on the same attempt, and freezes same-link writes for a
pending revocation. After a terminal remote receipt, the adapter calls the
idempotent finalizer, which performs scope revocation (when requested), the
existing work interruption, and a resolved marker; uncertain effects remain
pending. CLI/manual/MCP have distinct request/finalize surfaces; `work-interrupt`
still refuses unresolved effects. Actual-host cancel-wins and commit-wins
tests pass through `run_once` and the canonical request (**2 passed**), with
focused replay, binding, freeze and retry coverage. Network partition remains
uncertain; the canonical coordinator journal remains the sole workflow
journal, and Stage 5 remains open.

The next Stage 5 increment is recovery across worker loss or network partition:
retain the request and unresolved effect after restart, retrieve/verify the
remote terminal receipt, and resume finalization without duplicate writes.

**Stage 5 cancellation handoff fence and partition fault injection (2026-12-02).**
Portable worker replacement and resume admission now refuse an attempt with a
pending journaled cancellation, including the interval after a terminal effect
receipt but before cancellation finalization. A fake-SSH test drops the
coordinator response before or after the remote write, confirms the request
and effect remain pending during unreachability, reopens the journal, then
recovers from the surviving remote receipt without repeating the write.
The SSH adapter, portable checkpoint and interruption suites pass **48 tests,
3 skipped**; scoped Ruff passes. Recovery assumes the target and receipt state
eventually become reachable. Permanent loss leaves cancellation/effect
unresolved by design; Stage 5 remains open.


**Stage 2 evidence provenance boundary (2026-12-02).** Manual evidence writes
fail closed because the adapter cannot authenticate actor labels or source refs.
The local CLI now requires interactive terminal presence and an exact phrase
containing the SHA-256 digest of the complete claim, displays the claim before
confirmation, and records the local OS UID. A non-TTY attempt appends nothing;
a confirmed TTY evidence claim is exercised in regression coverage. A manual
adapter test confirms unauthenticated evidence cannot append or satisfy the
successful-attempt evidence guard. The MCP free-form evidence tool also refuses
claims; fixed-validator evidence remains available. The raw store writer is an
internal trusted primitive, not an authentication boundary. The focused manual
and CLI suites pass **38 tests** with scoped Ruff. This does not establish
organization identity or independent source verification. The 8,048-test full
suite above predates this slice.

**Latest full verification (2026-12-02).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passed **8,052 tests, 31 skipped, with 8
multiprocessing fork deprecation warnings in 821.26s** on Python 3.14.8. This
includes the Stage 2 evidence-provenance changes and Stage 5 reachable-worker
cancellation fence for constrained `replace_json` effects. The combined
focused Stage 2/5 regression selection passed **84 tests**. Generated CLI
reference docs match their sources (47 pages). Earlier 8,048-test records
remain historical; this is the current suite result. The full run does not
close the real-case, provider, persistent-service, production revocation
routing, authenticated-cohort or human-review gates.

**Stage 2 manual read-projection parity (2026-12-02).** The no-state manual
adapter exposes bounded return-to-work summaries and paged replay-validated
forecasts from the same `OutcomeStore`; a regression confirms both reads leave
the journal cursor unchanged. All **11 manual-adapter tests** pass. This closes
only those read surfaces; broader mutation/error parity and authenticated
actor identity remain open.

**Stage 4 persistent advisory timeout catch-up (2026-12-02).** The bounded
`outcomes advisory-timeout-scan` command and optional persistent systemd user
timer now record durable `hold` reevaluations for mapped overdue `notify`
occurrences in the canonical journal. Reopening and rescanning does not
duplicate holds; no delivery, work start or gate resolution occurs. The
calendar/CLI/systemd selection passes **63 tests**; generated CLI docs, scoped
Ruff, `git diff --check` and `systemd-analyze verify` pass. The unit template is
not installed on a host. Named-human delivery, calendar-provider reschedule
recovery, live supervision and full unattended-activity reconstruction remain
open, so Stage 4 does not pass.

**Stage 6 local Podman crash-window recovery (2026-12-02).** The disposable
provider resumes drain when the canonical zero-work fence exists but the
provider stop/receipt was interrupted, including a stop applied with its
response lost. Release likewise completes the logical capacity-slot release
when provider absence is already journaled. Fault-injection coverage passes
in `tests/test_outcomes_podman_local.py` (**5 passed**, 1 opt-in actual-provider
test skipped); scoped Ruff and `git diff --check` pass. No cloud endpoint was
called. Provider-backed cloud receipts and measured credit/billed usage
remain open.

**Stage 2 deterministic validation parity (2026-12-02).** Fixed Python-effect
validation now uses one integration service for MCP and `ManualOutcomesAdapter`.
It requires an applied or reconciled-applied receipt in the canonical journal,
enforces current-revision validation, derives an actor/effect-namespaced
idempotency key, recovers the original observation time on retry, and stores
validator-generated evidence only. The focused manual/MCP tests pass **29
tests**; scoped Ruff and `git diff --check` pass. This closes one validator
parity gap only; broader mutation/lifecycle parity and authenticated
identity/policy remain open.

**Stage 2 revocation-scope error parity (2026-12-02).** A valid project-B
revocation receipt cannot interrupt queued work pinned to project A. Store,
manual, CLI and MCP return the same `outcomes.stale` error, and the regression
confirms no journal append, work-state change or interruption event. The
error-parity suite passes **12 tests** with scoped Ruff clean. This proves one
authorization boundary only; broad mutation/error parity and organization
identity/policy remain open.

**Full verification after journaled in-flight cancellation (2026-12-02).**
With `OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passed **8,065 tests, 31 skipped, with 6
multiprocessing fork deprecation warnings in 832.19s** on Python 3.14.8. The
actual-host cancel-wins and commit-wins cases now exercise the canonical
request through `run_once`; the full run includes journal polling, CLI/manual/
MCP and receipt-driven finalization. Scoped Ruff, `git diff --check`, and
generated CLI reference checks pass (47 pages). Network-partition recovery and
the remaining stage exits are still open.

**Latest target-enabled full verification (2026-12-02).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passed **8,074 tests, 31 skipped, with 8
multiprocessing fork deprecation warnings in 816.13s** on Python 3.14.8. This
historical full run includes manual return-to-work/forecast reads, advisory
timeout catch-up, cancellation handoff/partition fault injection and Podman
drain/release crash-window recovery. The focused cross-stage selection passed
**133 tests, 4 skipped** at that point.

**Stage 2 MCP read-error parity (2026-12-02).** MCP list, show and events
responses now include stable `code` fields for invalid requests and missing
intents, consistent with the CLI and manual/store errors. Tests verify the
codes and confirm rejected reads leave the canonical journal unchanged.
`tests/test_outcomes_error_parity.py` passes **11 tests**. Mutation and full
lifecycle parity remain open.

**Stage 4 return-to-work event reconstruction (2026-12-02).** The bounded
timeline now renders schedule/reschedule, reevaluation, execution start/result,
cancellation, notification intent and sent/uncertain/refused-retry milestones
with stable journal references. Notification bodies and message content are
not projected. A journal-backed regression covers the local notification
lifecycle; the return-summary and notification-dispatch suites pass **10
tests**. This improves reconstruction but does not establish named-human
verification, provider reschedule recovery or comprehensive unattended
activity; Stage 4 remains open.

**Stage 4 pinned local approver route (2026-12-02).** Consultation workflow
nodes may pin `consultation_approvers` as bounded `local-tty-uid:<uid>`
principals. The response policy's optional `allowed_respondents` must match
the graph, and the CLI checks the current account before exact TTY
confirmation. Replay revalidates the binding. A mismatched UID and a
self-appointed policy both fail without appending. The focused
consultation/CLI/workflow suites pass **60 tests**; scoped Ruff passes. This is
local-account verification, not organization identity or
notification delivery to a person; provider recovery, installed supervision
and complete unattended reconstruction remain open.

**Latest target-enabled full verification (2026-12-02).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`, `.venv/bin/python -m pytest
-q` passed **8,117 tests, 31 skipped, and 8 multiprocessing fork warnings in
821.99s** (Python 3.14.8). Repository Ruff, generated docs (47 pages), and
`git diff --check` pass. This clean run supersedes the preceding intermittent
actual-host SSH failure. Stage 1B's exact review/application gate is closed.
Empirical, provider, permanent remote-loss, cloud-cost and authenticated-
publication gates remain open.

**Stage 4 due-occurrence local notification route (2026-12-02).** The opt-in
`outcomes calendar-notify-due-local` command checks one current `notify`
occurrence, journals or reuses a canonical `hold`, then sends one loopback
ntfy advisory with durable intent/result records. The random-topic local HTTP
test reopens the journal and confirms the review gate remains pending, work
remains queued, and no attempts/effects/decisions are created; a retry cannot
send twice. The dispatch/return-summary suite passes **11 tests**. This does
not establish installed supervision, named-human verification, or provider
reschedule recovery; Stage 4 remains open.

**Stage 6 actual Podman create-receipt loss recovery (2026-12-02).** The
opt-in rootless Podman test injects a crash after create/start but before the
canonical receipt. A new adapter adopts the same labeled container, records
one receipt and capacity claim, then requires a fresh zero-work observation
before drain. Six tests pass with a cached immutable image and no pull/network;
Ruff and diff checks pass, and no disposable container remains. Cloud receipts,
cost and actual shared-pool return remain open.

**Stage 2 durable attempt-queue surface parity (2026-12-02).** The existing
canonical `queue_attempt` operation is exposed through manual, CLI and MCP.
Tests verify assignment/lease metadata survives reopen and a dependency-
blocked claim is refused across store/manual/CLI/MCP without journal changes.
The focused graph/MCP/CLI/queue group passes **93 tests** with Ruff clean. A
selected-worktree OpenCode MCP regression runs queue → start → failed finish,
reopens the journal and checks the pinned assignment metadata (**3 focused
tests**); it uses no model or network. Broad mutation parity, authenticated
assignment authority and complete lifecycle wiring through the coding harness
remain open.

**Stage 2 attempt-queue revision fence (2026-12-02).** `queue_attempt` also
accepts an optional expected revision hash, checked atomically in the canonical
store before append and included in the idempotency fingerprint. Manual, CLI
(`--revision-hash`) and MCP carry the same precondition. A stale-revision test
confirms `outcomes.stale` and no journal append on all four surfaces. Scoped
queue-surface tests pass **3 tests**. This closes a stale-view race for
assignment creation; authenticated assignment authority and broader Stage 2
exit criteria remain open.

**Stage 3 paired report detail (2026-12-02).** The held-out comparison reports
paired correctness cells and case-level duration differences; case-level cost
differences are null unless every case has known cost on both arms. The scorer
requires a source reference for
each expected label and emits case-keyed rows with both arms' outcomes,
evidence refs and per-case differences (schema v3; CLI accepts v1–v3). Focused
scorer and CLI tests cover the change. This adds traceability only; independent
case selection, authenticated labels and real outcome evidence remain open.

A cached local Qwen3.5 9B model also passed a CPU-only availability probe and
was unloaded immediately; GPU memory was unchanged. The probe is recorded in
the [Stage 3 preregistration sheet](intent_to_outcomes_stage3_real_case_preregistration.md)
and is not a task comparison or cost estimate.

The disposable HyperQwen-to-MCP structural smoke was rerun against the local
`qwen3.8-27b` endpoint and passed. It created one queued item through the
allowlisted MCP tool, inspected it, then reopened the disposable canonical
journal with zero attempts, gates, decisions or effects. See the refreshed
[smoke report](intent_to_outcomes_stage2_hyperqwen_mcp_smoke_2026-12-02/README.md).

**Stage 4 bounded ICS notification supervisor (2026-12-02).**
`calendar-notify-supervise-local` imports one hardened local ICS snapshot,
scans a bounded canonical-journal page, and dispatches only explicitly routed
occurrences through loopback ntfy. Deterministic notification IDs bind delivery
to each schedule revision. Reopen reports prior sends as `already_handled` and
unresolved sends as `uncertain` without retry; a reschedule receives one new
revision-bound notice. Future events produce no hold or send, and this path
never starts work or resolves gates. Historical replay now evaluates
notification eligibility against the journal as of the intent event. The
supervisor/notification/ICS/CLI focused group passes **127 tests**; Ruff,
generated docs (47 pages), and diff checks pass. This remains a bounded local
file-source service command, not an installed supervisor, live calendar
provider, or verified human response.

The periodic supervisor now filters its pending page using explicit route IDs
and journaled handled revisions. Sent, uncertain, conflicting reevaluations,
and unmapped rows cannot occupy the page and starve later routed notices; a
new route can make an unmapped row eligible on the next activation. It reports
bounded handled/unmapped counts and uses no second cursor store. Tests cover
progress across repeated no-cursor activations, no uncertain retry, reschedule
revision delivery, and unmapped/conflicting rows before mapped work. The
notification/ICS focused group passes **36 tests**. An optional persistent
five-minute user systemd timer is supplied with a fixed loopback origin,
requested loopback-only IP filters, and read-only configuration;
`systemd-analyze verify` passes. An actual unprivileged user-manager run later
warned that it cannot enforce those IP filters. In that environment the
adapter's exact loopback URL is the active destination guard, not an OS
firewall. Stage 4 still lacks a live calendar provider and verified
named-human response.

## Stage 4/5 local increments (2026-12-02)

The Stage 4 notification unit now accepts a configurable port while pinning
its origin to loopback. A focused integration stages the checked-in service
and timer in a temporary config root, verifies the units with
`systemd-analyze`, runs the exact service command against a temporary ICS file
and ephemeral loopback ntfy server, and verifies the receipt after reopening
the canonical journal. Ten focused supervisor/unit tests pass. This does not
prove activation by the host's user manager or reboot catch-up; there is still
no live calendar provider or named-human response evidence.

The Stage 5 accessible list now exposes all current-revision queued/running
assignments with work, worker, lease, baseline and project-link identity in
stable journal order. Its replacement/reopen regression verifies
the intent/work/assignment identity remains stable while worker and lease
advance, and a journal-managed logical pool claim/work count survives replay.
The full view module passes nine tests. The target-enabled SSH adapter and
executor suites previously passed 32 tests. An actual-host scenario dropped
the response after a real generation-1 write, reconciled the receipt, replaced
the assignment with generation 2, and replayed the exact prepared generation-1
request. At that point, the receipt tombstone prevented a second write, but the
worker had no stale-generation lease fence. The December 3 increment below
adds a journaled single-host fence and supersedes that limitation for the
constrained replacement path; it still does not prove arbitrary partition
recovery. Stage 5 also has a locally tested, gate-bound one-shot inference
fallback runner (details below), but no managed-worker-pool execution evidence.


## Stage 7 signed aggregate import increment (2026-12-02)

The local aggregate baseline path verifies a bounded signed file against
recipient-pinned Ed25519 keys, expiry, schema and independent local/organization
controls. It compares only against an unchanged `prepare_batch` result for the
same cohort dimensions. The required gate points to a durable manifest under
`<state>/outcomes/`, with a validation evidence reference that keeps the
existing approval path intact. Release rechecks the signed artifact, current
config, manifest and intent revision. Twenty-two focused baseline/queue tests
pass. This provides local download configuration and comparison capability,
not network fetch/publication, authenticated cohort membership, or a consumer
that uses pooled estimates.

## Stage 5 one-shot local inference fallback (2026-12-02)

The journal now replay-validates a gate-approved authorization, one request
start and one terminal receipt. The runner is pinned to the local HyperQwen
alias and endpoint, uses its mode-restricted local API-key file, requires the
live-run opt-in, sends one tool-free request with a total deadline, and stores
output as a content-addressed proposal rather than evidence. Ambiguous
responses become uncertain, preserve the reservation, and cannot retry after
reopen. Fake-server record/runner/quota/outcomes tests pass **99 tests** in the
recorded combined group; the subsequent JSON-envelope boundary regression
brings the inference runner suite to **11 passing tests**. Ruff and diff checks
pass, including crash-before-dispatch after reopen, scope revocation before
start, and two competing dispatchers producing one network call. A bounded
actual local HyperQwen request through this runner then returned HTTP 200 and
a complete receipt (90 tokens, 6-byte proposal) under a temporary journal,
with no evidence or effects and an unsettled reservation; see the
[sanitized smoke record](intent_to_outcomes_stage5_hyperqwen_runner_smoke_2026-12-02.md).
Stage 5 remained open for general remote generation fencing, arbitrary
partition reconciliation and managed-pool Home continuity at this audit
snapshot.

**Stage 5 journaled single-host fence update (2026-12-03).** The constrained
SSH replacement path now persists its exact fence request before network I/O,
records a matching receipt after the host acknowledgement, then admits the new
lease. Pending fences block dispatch, finish and other intent events. The
target-enabled portable-checkpoint/adapter/executor group passes **56 tests**,
including timeout and lost-response recovery on `matt@192.168.40.19`, exact
receipt replay and refusal of a stale-generation new digest. This closes the
single-host fence slice only; arbitrary partition recovery, a distributed
worker pool and managed-pool Home continuity remain open.

## Stage 7 offline member-attestation verifier (2026-12-03)

The local verifier accepts a caller-supplied, recipient-pinned Ed25519
organization key and verifies an expiring signed roster of opaque pseudonymous
members. Member attestations bind the pinned roster, allowed cohort fields and
period, unique nonce, and exact aggregate digest. Separate roster, member and
release events use the canonical outcomes journal; replay checks signature,
revision, validity windows, roster version, duplicate principals/nonces,
distinct-member threshold and one release per cohort scope. The estimator
release path now requires a matching membership event; its digest, event ref,
roster key ID and period are bound into the exact review gate and durable
comparison manifest. Tests use ephemeral generated keys and fixture IDs; no
trusted organization key is configured. Membership, baseline and queue tests
pass **33 tests**; repository Ruff and diff checks pass. The local trust pin
must be supplied by a trusted caller, while nonce and release de-duplication
apply only within one journal. No remote publication or live download has been
verified, so this is not evidence of an authenticated real-world cohort or a
Stage 7 exit.

## Stage 1B exact operator review and primary application (2026-12-02)

The user approved the exact `docs/ops.md` proposal after review. Its SHA-256
action digest (`53101e2b…ef560`) was recomputed against the primary checkout's
current base and recorded on a required gate in the primary checkout's single
`.ozagia/outcomes/` journal. The decision, `effect-local` transaction receipt,
validation evidence, successful attempt, satisfied outcome and terminal intent
transition are durable there. The write used the exact approved bytes, matched
the recorded base hash, and created a backup under `.ozagia/edits/backups/`.
The earlier pilot journal and its pending-gate view remain a historical
snapshot of the disposable checkout; the new primary-worktree journal is the
current canonical workflow record. This closes the local Stage 1B approval and
application milestone while empirical characterization remains open.


**Refresh after December 3 local implementation increments.** Stage 2 spawned
workers now observe canonical operator interruption and exact-link revocation;
17 interruption tests pass. Stage 4 local ntfy reconciliation verifies an exact
cached event against the canonical notification intent and records only
`server_observed`; 76 focused notification/recovery tests pass. Stage 5 now
checks scope and project mapping before contacting the worker, and controlled
transport partition plus lost-ack recovery is covered against
`matt@192.168.40.19`; 58 portable-checkpoint/SSH tests pass. The assignment
activity regression uses a journaled capacity pool, replaces its worker,
reopens the store and confirms the pool slot/work count and rendered Home list
remain consistent. Stage 7 adds a strict user-editable telemetry config loader
and read-only CLI check; 18 focused tests pass.

The target-enabled repository suite then passed **8,166 tests, 31 skipped, and
8 multiprocessing fork warnings in 833.32s** on Python 3.14.8. These are
local implementation and controlled-host conformance results. They do not
close Stage 3's held-out real-task study, Stage 4's live calendar/provider,
installed supervisor and human-response evidence, Stage 5's distributed
multi-host pool and broader provider boundaries, Stage 6's real provider/cost
receipts, or Stage 7's trusted organization key, publication, fetch and
consumer criteria.


**Stage 4 staffing estimate update (2026-12-03).** The what-if scheduler now
has an explicit staffing snapshot input that includes source refs, observed and
valid-through times, available staff and booked staff counts. It refuses stale
or zero-free-capacity snapshots, limits human-task concurrency to fresh
unbooked capacity, and copies the provenance/freshness details into the report
with `authenticated: false`. The full focused critical-path suite passes 45
tests. This is an offline caller-input path; provider ingestion, identity
authentication and verified real-world booking freshness remain open.


**December 3 Stage 4/6/7 follow-on verification.** Stage 4 now offers a
provenance-labelled staffing what-if helper that requires fresh cited capacity
inputs and bounds human-task concurrency by unbooked staff; 45 critical-path
tests pass. The values remain caller-supplied and unauthenticated. Stage 6
recovery now revalidates the full disposable Podman sandbox before adopting a
container after restart/lost receipt; the focused provider tests pass 12, with
the opt-in provider test skipped. Stage 7's new
`build_estimator_inputs` revalidates the signed, membership-released, approved
comparison and emits only paired conservative buckets; the focused suite passes
11 tests. These implementation increments do not provide live calendar or
staff identities, cloud lifecycle/cost evidence, a trusted organization key,
external publication/fetch, or a deployed estimator/router. Stages 3, 4, 6 and 7 remain
open.


**Stage 4 local identity/intake enforcement update (2026-12-03).** The owned
`[outcomes]` config is strictly parsed before outcome state initialization for
the affected CLI commands. It can narrow calendar source bytes/events and
notification title/body bytes, and optionally allow only configured local
TTY UID respondents for consultation responses and cached-notice observation.
Defaults preserve the prior TTY policy and hard adapter ceilings. The limits
are checked before source import, notification journal intents, or cached
service lookup. The config is still operator-supplied and the UID is only a
local OS identity; it supplies no organizational identity or external calendar
provenance. The focused local-policy, ICS, notification and CLI suites pass
**82 tests**; scoped Ruff passes. Stage 4's live source, installed supervised
recovery, verified named-human route and fresh staffing inputs remain open.


**Latest verification and local Stage 4–7 increments (2026-12-03).** The
target-enabled full repository suite passed **8,188 tests, 31 skipped, and 8
warnings in 827.06s** on Python 3.14.8 with worker `matt@192.168.40.19`. The
new Stage 4 `[outcomes]` policy is validated before store initialization; its
optional TTY UID allowlist and independently narrowed calendar/notification
limits pass 82 focused tests. Stage 6 rejects unsafe privileged/capability,
device, and port-mapped Podman recovery targets; 17 focused tests pass with
one opt-in skip. Stage 7 emits conservative paired estimator buckets only
after revalidating signature, membership, exact approval, policy, revision,
comparison and TTL; 11 focused tests pass. The intermittent HTTP readiness
test race was fixed and both parameter variants pass. Repository Ruff,
generated CLI references (47 pages), and `git diff --check` pass. Stage 2
local/offline and Stage 5 managed-local-pool Home criteria are covered. The
overall Stage 3–7 exits remain open for real observations, live provider and
service evidence, verified human identity, distributed continuity, spend
receipts, and trusted organization publication/fetch.

**Stage 5 managed-pool/Home integration verification (2026-12-03).** The
opt-in actual Podman lifecycle test now composes local provider recovery after
lost create receipt, one journaled capacity claim, assignment of work, portable
checkpoint replacement, journal reopen, active pool/work-count projection and
the accessible `outcomes list` rendering. It also refuses drain while work
remains and releases only after a fresh zero-work observation. The actual test
passed against the already-cached immutable Python image (1 passed in 3.72s);
no image pull occurred and cleanup left no container with the Ozagia provider
label. Its fixed no-op container proves managed capacity/assignment/Home state
continuity, not execution of the graph task inside Podman. Stage 5's Home
activity criterion is now tested across the actual local provider lifecycle;
distributed multi-host pool continuity remains outside the evidence.


**Stage 5 exit status reconciliation (2026-12-03).** The stated Stage 5 exit
is passed for the constrained scope. The opt-in actual Podman test now joins
provider receipt recovery, capacity assignment, checkpoint replacement,
canonical journal reopen and accessible Home projection, then drains/releases
the local resource while preserving a separate enrolled-host claim/session.
It passes 1/1 on cached immutable image `4f228bc1…`; the ordinary Podman
module passes 14 with 1 opt-in skip, and no disposable container remains. The
adapter register records per-family effect/fence/reconciliation/retry limits.
Together with target-enabled SSH dispatch/revocation and controlled partition
recovery, this covers the written Stage 5 exit. It does not establish general
multi-host pool coordination or production Ozma transport. The subsequent final target-enabled full suite passed 8,191 tests, 31 skipped
and 6 warnings in 825.82s; see the latest verification below.


**Latest full verification and stage status (2026-12-03).** The final
target-enabled repository suite passed **8,191 tests, 31 skipped, and 6
multiprocessing fork warnings in 825.82s** on Python 3.14.8 with worker
`matt@192.168.40.19`. The actual opt-in Podman managed-pool/Home integration
passed 1/1 separately using only the cached image; cleanup left no disposable
container. Stage 5's stated exit is passed for the constrained local plus
single-remote-host scope. Stages 3, 4, 6 and 7 remain open for independent
real-task measurement, live service/named-human evidence, cloud lifecycle/cost
receipts, and trusted organization publication/fetch. Ruff, generated CLI
references (47 pages), and `git diff --check` pass.


## Stage 7 local telemetry review and estimator CLI (2026-12-03)

Two offline commands now expose the reviewed local path: `telemetry-baseline-review`
loads explicit local config, signed aggregate, observations and signed membership
bundle, compares cohorts, records/reuses a verified local membership release,
and requests the exact required human gate; `telemetry-estimator-inputs`
revalidates those inputs and emits paired conservative buckets only after the
exact gate is approved. Neither command makes network requests. Generated-key
end-to-end tests cover pending then approved gate state, absence of principal
IDs from command output, no journal mutation on a mismatched cohort, and
refusal of changed observations/config/artifact. Strict input tests cover
symlinks, FIFOs without blocking, duplicate keys and excessive nesting. The
focused CLI/config/baseline/membership/queue suites pass 39 tests with scoped
Ruff clean. Approval remains an interactive exact local decision; no trusted
organization key provisioning, publisher enforcement, external fetch or
cross-journal differencing control is established, so Stage 7 remains open.


**Latest target-enabled verification after the local telemetry CLI (2026-12-03).** With `OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`, `.venv/bin/python -m pytest -q` passed **8,194 tests, 31 skipped, and 8 multiprocessing fork warnings in 826.32s** on Python 3.14.8. This includes the Stage 7 generated-key review → exact gate approval → estimator-input CLI path and its refusal/privacy regressions. The focused telemetry CLI/config/baseline/membership/queue group passes 39 tests. Full-repository Ruff, generated docs (47 pages), and `git diff --check` pass. Stage 2 local/offline and Stage 5 stated exits remain passed; Stages 3, 4, 6 and 7 remain open for their stated empirical, live service/human, cloud-provider and organization trust/publication evidence.


**Open exit evidence register (2026-12-03).** The delivery plan now records
the minimum evidence and missing external input for every open stage. The
current project journal has no eligible unfinished operator-selected intent
for Stage 3; the real-case preregistration remains blank. Stage 4 needs a
selected live event source and named approver route. Stage 6 needs a selected
credit-covered provider and approved hard spend cap before provisioning.
Stage 7 needs organization-controlled publisher trust and disclosure policy.
These gates cannot be satisfied by the existing synthetic fixtures, local
Podman tests, transient notification tests, or generated membership keys.


**Stage 4 user-manager persistent timer catch-up (2026-12-03).** A temporary
runtime-enabled instance of the checked-in notification service and a
`Persistent=true` timer ran under the actual user systemd manager. A future
local ICS occurrence was imported, the timer was stopped across its due time
and two timer boundaries, and re-enabling caused an immediate catch-up. One
notice was delivered to an ephemeral rootless loopback ntfy 2.38.3 instance;
reopened canonical journal evidence shows the required gate pending, zero
decisions/attempts/effects, and one sent notice. A subsequent service run did
not duplicate it. The cadence was accelerated for this test; it did not
simulate host/user-manager restart, provider rescheduling, or a named human.
The manager warned that it could not enforce `IPAddressDeny/Allow` as an
unprivileged user manager. The fixed loopback URL remains enforced by the
notifier, but OS-level egress filtering is not proven. Artifacts are in the
[persistent catch-up result](intent_to_outcomes_stage4_systemd_persistent_catchup_2026-12-03/README.md).


**Stage 6 local resource hard-cap regression (2026-12-04).** Added explicit
Podman inspect-contract cases proving a labeled container is rejected if its
memory cap is raised or removed, CPU cap is raised or removed, or PID cap is
raised or removed. This supplements the actual local Podman lifecycle evidence,
which records 256 MiB, 0.5 CPU and 64 PIDs, and the quota tests that refuse
attempt starts without a fresh reservation covering each active locally
enforced hard window. The focused Podman/quota run passed **31 tests, 1
skipped**; the skip is the separately opt-in actual Podman run. Scoped Ruff and
`git diff --check` pass. These checks establish local contract behavior; they
do not provide a provider-independent resource guarantee, cloud spend cap,
shared-pool return proof, or cloud receipt/cost evidence. Stage 6 remains open.
