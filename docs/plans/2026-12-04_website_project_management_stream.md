# Ozagia website and project management stream

**Stream B baseline.** The [later console record](2026-12-10_web_console_redesign.md) and [browser recovery rehearsal](../results/2026-12-14_r7_browser_recovery.md) cover subsequent local work. Keep the original project identity and replay criteria. Human acceptance and authority to migrate projects remain separate.

Status: approved direction; B0 interface discovery is recorded. The local
project workspace and first journaled project-operation slices are in
progress. This is Stream B of the
[intent-to-outcomes delivery plan](2026-11-27_intent_to_outcomes_delivery.md).
Stream A continues the staged delivery and exit work in that plan in parallel.

## Outcome

Deliver an Ozagia website and project-management experience that can replace
Dev Manager for organizing and operating Ozagia projects. The site should let
a person find a project, understand its current work and evidence, coordinate
people and decisions, and invoke authorized Ozagia operations from one
coherent product surface.

### Proposed interaction: start with a request, add structure when useful

“What's holding up the release?” should work from a local agent conversation.
Show which workspace the answer covers, the finding, and its evidence. If no
release is identifiable, ask which one the person means. Creating a project or
connecting a tracker should never be the price of getting a local answer.
Offer **Link to project** on the same intent so its discussion, decisions and
receipts remain accessible when someone later organizes the work.

Borrow variable aperture from Ozma (reviewed at `788128ea3`): its
`docs/gui-configuration-alpha-plan.md` describes refining an ordinary-language
goal without replacing it. Its SDK `sdk/spec/proto/ozma/v1/aperture.proto`
distinguishes chosen, forced and negotiated limits and records what a person
can do about a limit. Apply that distinction in Ozagia's own vocabulary:
keep the destination and consequential effects visible; let **Review scope**
expand to repositories, linked items, permissions and evidence. Expanding
details must not expand authority. For example: “You can read REL-42. Posting
requires Jira write access. Keep the update as a local draft or request access.”

Jira issues, GitHub issues and pull requests should be optional links to work.
Each connector should declare which objects it can read and which actions it
can take. Keep the provider's stable ID, URL and observed revision with the
link; the tracker owns its fields and the outcome journal owns intent and
decisions. Start with read-only linking. For publication, preview the exact
destination and text, then record the authorized operation and its receipt.
If the remote item changed, show the difference before applying; if delivery
is uncertain, reconcile before retrying. A disconnected provider should leave
local work usable and mark its last observation as stale. Another provider
should fit this contract without adding required fields to conversational intake.

**Local slice implemented:** the bespoke terminal can save and reopen standalone
goals, review scope, link the same goal to a project in the current journal,
and attach manually supplied tracker references. The browser console can focus
on one project and inspect those references on demand. GitHub and Jira Cloud
reads are available on explicit refresh; the terminal can retain a reviewed
local update draft and show when its destination or observed revision changes.
Draft review shows cited evidence and the old and new tracker values. Manual
posting can be recorded in the outcome journal with the comment permalink and
draft text digest. This is an operator report. Read-only verification can
record whether the reported comment matches the saved draft, or leave it
unverified when the tracker cannot be read or compared. Automated publishing remains
unavailable for these adapters because the comment endpoints cannot enforce
the reviewed item revision. Representative usability sessions remain open.

**Usability acceptance:** watch a first-time user answer the release question
without a connection, then a project lead link the conversation to a project
and draft a Jira update from GitHub evidence. Before publication, ask each to
identify what will change, where, and how to back out. Repeat by keyboard and
with write access denied. Success means they can finish or retain their draft
without assistance and can distinguish local findings from published updates.

**Current operating gate (2026-12-05):** the owner-local six-project registry,
console, journal-backed project workflows, and local backup/restore path are
implemented. The latest read-only project projection successfully replays
Ozagia at cursor 267; one intent is project-linked and 44 remain standalone.
The other five registered project journals are absent. The replay compatibility
fix is in the shared outcomes source and accepts the legacy v5 receipt while
supporting versioned v5/v6 forms; this stream did not rewrite the journal. A
verified pre-replay snapshot and a verified cursor-267 snapshot are retained
under the operator's local state directory. Resume live workflow acceptance
from this healthy source. In the current Projects view, unlinked standalone
intents are collapsed under an explicit “not linked to this project” label;
Firefox verified the six-project rendering, 44-row expansion and no-overflow
state. Recent activity is scoped to linked intents and shows an explicit empty
state where a project has none. Read-only API checks confirmed all six journal
hashes were unchanged. Representative owner review, Dev Manager migration
decisions and shared deployment remain open gates. The operator selected
local single-user operation without an external identity provider as
sufficient for the MVP. The RBAC design includes optional Authentik OIDC for
future named or multi-user access; neither Authentik nor RBAC enforcement is a
prerequisite for the local pilot.
See the current evidence in
[`website_project_management_mvp_readiness_2026-12-05.md`](../results/website_project_management_mvp_readiness_2026-12-05.md).

## State and authority boundary

- `<state>/outcomes/` remains the sole canonical workflow state store.
- Project metadata, membership, roles and website preferences may be stored
  separately, with stable project identifiers linked to workflow intents.
- Work status, attempts, effects, approvals, decisions and evidence are read
  from journal-backed projections and changed only through existing Ozagia
  operations. A cached or indexed copy is disposable and never authoritative.
- Authentication and project membership scope what a person can see. The
  backend independently checks operation authority at effect time; page access
  or a UI control does not grant permission.
- Dev Manager is the legacy system being replaced and a possible migration
  source, not a runtime or delivery dependency.

## Delivery increments

### B0 — product and contract discovery

- Inventory existing CLI, MCP, outcomes and OpenCode surfaces that can support
  project setup, membership, work, decisions and evidence.
- Define stable project identity, project-to-intent binding, membership and
  role semantics, API/view versions, and migration/export needs.
- Define the local loopback single-operator mode, which requires no external
  identity provider, and keep it distinct from optional authenticated or
  multi-user deployments. Include an RBAC model for the latter without making
  its implementation a prerequisite for the local MVP.
- Record the optional identity direction and any unresolved external
  configuration without treating it as already deployed.

**Exit:** a reviewed interface map, data/authority boundary, initial backlog,
and deployment/auth decision with explicit open questions.

### B1 — read-only project workspace

- Provide project discovery and a useful project overview.
- Show active work, dependencies, current status, decisions, evidence and
  recent activity from journal-backed projections.
- Include empty, loading, stale and unavailable states; identify source
  revision and freshness where available.
- Meet keyboard navigation, semantic structure and responsive-layout basics.

**Exit:** a person can find a project and accurately answer what is active,
blocked, decided and evidenced; views are checked against the canonical
journal and do not mutate workflow state.

### B2 — project administration

- Create and edit project metadata, link a project to its repository and
  intents, and manage membership and roles.
- Make identity, access changes and audit history explicit.
- Add import/export or migration support for the project metadata needed to
  leave Dev Manager without importing its workflow history as a second source.
- Define a reviewed migration mapping and a user-validated cutover checklist
  so a project can move to Ozagia without losing its identity, membership,
  links or usable evidence references.

**Exit:** project administration is covered by authorization and migration
checks; exported/imported metadata can be reviewed before import; and a
cutover rehearsal reconciles project identity, members and intent links while
leaving workflow history authoritative in Ozagia's journal.

Project membership and RBAC are not prerequisites for the local
single-operator MVP. They remain required by this increment's multi-user
cutover exit; defer their enforcement until that deployment is selected.

### B3 — journaled project operations

- Add work creation, assignment, dependency review, decision capture, evidence
  review and approval-request flows using the versioned Ozagia operations.
- Require exact revision/context previews for consequential changes and show
  the resulting journal references.
- Keep every external, model, spending and organization-publication effect
  behind the stage's existing approval gate.

**Exit:** UI operations reconcile to canonical journal records after refresh
and restart; stale revisions, unauthorized users, duplicate requests and
uncertain effects fail closed or enter the existing reconciliation flow.

### B4 — operational readiness

- Validate backup/restore, auditability, accessibility, security boundaries,
  and behavior when the workflow service is unavailable.
- Document deployment, upgrades, recovery, data export and support procedures.

**Exit:** an operator can deploy and recover the website without weakening the
canonical store boundary or approval policy; a reviewed end-to-end project
workflow passes using disposable data.

## Work sequencing and coordination

B0 and B1 can proceed alongside Stream A. B2 may proceed once stable project
identity and membership contracts are reviewed. B3 depends on the relevant
versioned journal-backed operations and must coordinate contract changes with
Stream A. B4 follows a working end-to-end slice and can be developed
incrementally.

Each increment should be split into independently reviewable tasks suitable
for parallel agents: UI/read projections, project metadata and membership,
API/contract work, accessibility, and security/recovery review. Integrate
through shared contracts and the checks in `AGENTS.md`; agents must not create
competing workflow stores or write directly to target repositories outside
the approved edit transaction.

## First backlog

1. Inventory current project, access, outcomes and website-related code and
   identify reusable contracts.
2. Write the B0 interface map and resolve the deployment/auth decisions that
   can be answered from repository and local setup evidence.
3. Sketch the B1 project overview against current read-only projections.
4. Define project metadata and membership persistence separately from the
   outcomes journal, including stable project-to-intent links.
5. Add an integration contract review to changes that cross the two streams.

## Current implementation checkpoint (2026-12-04)

The B0 interface map is recorded in
[`website_project_management_b0_interface_map_2026-12-04.md`](../results/website_project_management_b0_interface_map_2026-12-04.md).
It recommends a loopback-only, single-operator first deployment and records
the then-unselected organization identity, hosting, backup and cross-project
journal-topology inputs. Authentik OIDC is now selected for the initial
single-user identity, with project-scoped RBAC in the B0 design; the actual
Authentik application and server-side enforcement remain unimplemented.

The local console now has a read-only workspace over registered repositories.
An owner-local project registry supports persistent metadata through
`ozagia project list|add|update|archive|restore|history|export|import`;
repeatable console `--project` registrations remain a process-local override.
Active registrations feed a read-only project projection over each repository's
canonical outcomes journal. The projection separates project-linked from
standalone work and retains each journal's state and cursor. It includes
bounded current-revision work items, dependency readiness and recent attempt
summaries. The console adds a Projects view for current work, blockers,
decisions and evidence. The registry contains project identity and repository metadata
with a bounded local audit history. Metadata export omits workflow history, and
import validates a reviewable bundle before requiring an explicit `--apply`;
receiving-host paths must be reviewed. The registry is not a membership or
authorization system. On 2026-12-04 the owner-local registry was initialized
with six primary main checkouts: Ozagia, Ozma, Ozma AI, OzmaConnect, Ozma
Widgets and Ozma Website. A read-only Firefox smoke rendered all six project
cards, warned on the five missing journals and confirmed no journal creation
or registry revision change from the browser. A follow-up registry audit
confirmed all six paths still exist on `main`; the five missing journals also
have no `.ozagia` state directory, so the workspace is not overlooking a
pre-existing default-path journal there. Ozagia showed 17 standalone
intents, zero project-linked intents and 16 current-revision work items at
cursor 177. A read-only review found the standalone intents span Ozagia and
other repository/study work; do not infer project ownership from the journal's
repository location. Reviewed project-link mappings are needed before these
rows can prove that the Ozagia project view accurately represents its work.
The smoke is recorded in
[`website_project_workspace_live_registry_smoke_2026-12-04.md`](../results/website_project_workspace_live_registry_smoke_2026-12-04.md).
Only Ozagia currently has outcomes data, so B1 exit remains unclaimed. The
project page supports single-operator metadata
registration, updates and archive/restore from the local registry. From a
project card, an operator can create an intent with success criteria and link
it to that project; submission and linking are separate idempotent journal
operations so a partial link can be completed from standalone intents. A first
bounded B3 slice is also available: the project view can link standalone
intents to a registered project and review/add queued work, including bounded
same-intent dependencies, against the exact current intent revision and active
project-link ID. These routes are token-authenticated, same-origin checked,
loopback-only, idempotent, and delegate to canonical `OutcomeStore`
operations; stale work revisions fail. The console permits reviewed
cancellation of queued work with a reason and atomic expected-state and
revision checks. It also queues worker-assigned attempts through the canonical
`OutcomeStore.queue_attempt` operation with worker/assignment references,
active project-link scope, exact revision fencing and idempotency; the UI makes
clear this records an assignment but does not launch a worker or model. A
queued assignment can be started from the view while preserving its references.
It also starts and finishes ordinary attempts through the
canonical operations: start retains dependency, quota, pin and study checks;
successful finish requires same-intent current-revision evidence, and
unresolved effects block success. The project view now exposes the canonical
operator-stop path for linked running/waiting work and queued worker
assignments with a required reason and exact current-revision fence. Unassigned
queued work continues to use the queued-work cancel path. It preserves the store's unresolved-effect and
protected-study refusal behavior and only signals cooperative executors; it
does not forcibly stop external workers.
Focused route regressions now verify that stopping a queued worker assignment
terminalizes both work and attempt, preserves assignment references, journals
the operator stop, and returns the same record on an idempotent retry. A
second route regression verifies that a project cannot stop work linked only
to another project. The project-workflow suite passes (11 tests), and Ruff
passes for the touched console and test modules. A disposable Firefox
rehearsal clicked the queued-assignment stop control, observed the refreshed
`work.interrupted` activity and cancelled work projection, and replayed the
journal to confirm a terminal cancelled attempt with assignment references
preserved. See
[`website_project_management_operator_stop_rehearsal_2026-12-04.md`](../results/website_project_management_operator_stop_rehearsal_2026-12-04.md).
Unresolved-effect, protected-study and stale-revision refusal still rely on
canonical store and route behavior; they were not covered by this browser run.
The disposable Firefox worker-assignment rehearsal confirmed the UI queue,
reference display and queued-to-running journal transition; it did not launch
a worker or model. Evidence is in
[`website_project_management_worker_assignment_rehearsal_2026-12-04.md`](../results/website_project_management_worker_assignment_rehearsal_2026-12-04.md).
The project view creates a required gate on the exact current intent revision
through canonical `create_gate`, requiring current passed validation evidence
and an expected base before appending; it then projects gate context and
requests a decision through `decide_gate`; the terminal still
requires the existing exact gate-specific TTY phrase, preserving the current
user-authority boundary. Current B3 interaction is still single-operator:
there is no human assignee model. The required-gate request UI and API have
focused missing-evidence refusal, revision, authorization, current-validation
and idempotency coverage. A first disposable approval-request rehearsal
incorrectly used a gate without validation evidence; follow-up found the
canonical status was stale even though the generic intent projection said
pending. That older projection is explicitly corrected in its report. A new
Firefox rehearsal exercised the full decision from valid current validation
through the exact PTY phrase and confirmed one approved journal decision with
the refreshed browser no longer showing it as pending; see
[`website_project_management_gate_decision_rehearsal_2026-12-05.md`](../results/website_project_management_gate_decision_rehearsal_2026-12-05.md).
The earlier gate-authoring interaction report is
[`website_project_management_approval_request_rehearsal_2026-12-04.md`](../results/website_project_management_approval_request_rehearsal_2026-12-04.md).
The start, finish, worker-queue and queued-cancel routes also verify that the
target work item has an active journal link to the selected project; the
project UI hides these controls for standalone or other-project intents. The
project-workflow suite verifies the worker queue's stale-revision refusal,
idempotent retry, queued-to-running reference preservation and other-project
scope refusal. Evidence recording is available for linked intents through the same
shared, digest-bound TTY confirmation used by the CLI. The evidence route test
confirms a noninteractive request appends nothing and a confirmed request
records through `OutcomeStore.record_evidence`.
The console now exposes linked-intent revision as a reviewed B3 operation. It
loads the current criteria from a project-scoped read route, submits the exact
expected revision and a required reason to `OutcomeStore.revise_intent`, and
shows the queued work made stale by the new revision. The canonical operation
remains responsible for idempotency, stale revision, terminal-state and
unresolved-effect checks; retries reuse the same request key.
Organization login is not implemented. The canonical `WorkItem` type has no
human assignee field; attempt assignment currently records worker and
assignment references, while the upstream intent-to-outcomes plan still lists
authenticated principal assignment as open. Do not add a website-only assignee
store; resolve the identity contract with Stream A before implementing team
assignment. B1 exit is **not claimed** until behavior,
no-write/isolation properties and UI access states have been verified against
representative repositories. B3 is **not claimed** until mutation security
and journal integration are verified across the complete workflow, including
human assignment and representative end-to-end review. Local HTTP tests cover
the currently exposed intent/work/attempt/evidence/approval/decision slices. A Firefox
153 headless rehearsal exercised project intent creation/linking, evidence
recording, work creation, attempt start and successful finish with evidence;
the canonical journal replay showed the completed item at cursor 6. The
automation stubbed the TTY confirmation and did not exercise a gate decision,
multiple repositories, or representative Ozma project data. Details are in
[`website_project_management_browser_rehearsal_2026-12-04.md`](../results/website_project_management_browser_rehearsal_2026-12-04.md).
Representative-repository review remains outstanding.

The console guide now documents a stop-writers filesystem backup and restore
procedure for the owner registry and per-project outcomes stores. The outcomes
CLI has a read-only recovery preview and a separate `--apply` action for
canonical torn-tail recovery. A disposable-data rehearsal copied and restored
the owner registry and a separate outcomes store together; registry state,
journal cursor and linked work reconciled after restore. The procedure remains
manual and the rehearsal does not establish a general disaster-recovery
guarantee. See
[`website_project_management_backup_restore_rehearsal_2026-12-04.md`](../results/website_project_management_backup_restore_rehearsal_2026-12-04.md).
No
direct Dev Manager importer exists: project metadata can be exported/imported,
but each legacy project-to-intent mapping must be reviewed and linked in the
canonical Ozagia journal. Legacy users, approvals and task history are not
automatically migrated. A manual mapping and acceptance worksheet is now in
[`2026-12-04_dev_manager_cutover_runbook.md`](2026-12-04_dev_manager_cutover_runbook.md).
It records the selected Authentik/RBAC direction and keeps actual membership
mapping, Authentik configuration and legacy-export inputs explicit.
A synthetic preview/apply/path-translation/intent-link rehearsal passed without
importing workflow history; details are in
[`website_project_management_cutover_rehearsal_2026-12-04.md`](../results/website_project_management_cutover_rehearsal_2026-12-04.md).
The earlier rehearsal used no Dev Manager source snapshot. A follow-up
read-only audit found local Dev Manager code and database snapshots: the
project database contains project revisions and task mappings, while the
legacy task database contains pending rows. The project/task source has no
per-project membership table. The legacy deployment guide names Authentik as
its proxy identity source, but it provides only a global username allowlist;
Ozagia has no configured Authentik integration or project-role policy. The
Ozma Controller checkout also has local-user JWT auth and an IdP prototype,
but its advertised OIDC authorization-code token endpoint currently returns
501; the separate password-to-JWT route uses controller-wide scopes, not
project membership. Both Controller auth flags default off. This leaves no
verified existing identity integration ready for Ozagia shared use. See the
[updated B0 interface map](../results/website_project_management_b0_interface_map_2026-12-04.md)
for source paths and remaining validation requirements. The source checkout
is heavily dirty and the existing Connect and Ozma paths do not line up
cleanly with the current repository registry. Exact source hashes
and project-level counts are kept in the owner-local
`.ozagia/dev_manager_cutover/source_audit_2026-12-04.json`; it contains no task
titles, descriptions or account identifiers. This improves the migration
evidence but is not a reviewed export, project mapping, membership migration
or cutover.

The operator has since confirmed that the local single-user MVP needs no
external identity provider. The B0 interface map includes an RBAC model and
optional Authentik OIDC for later authenticated/project-scoped deployments;
that optional path remains unconfigured and unimplemented.

A separate owner-local candidate list contains 57 pending rows
from four possible product-project mappings and the old Dev Manager project;
it is for owner review only and is not imported. A second owner-local context
artifact includes descriptions for those exact rows, with execution and
identity fields omitted and all mapping decisions unset. The context artifact
is digest-pinned in the owner-local audit; it is a review aid, not an import.
It also records preliminary current-source signals for six Ozma candidates:
two may already be covered, two remain explicitly excluded in CI, one has
matching `.gitignore` entries, and one requested documentation path is absent.
It now records eight Connect candidate signals as well, including the changed
health contract, current versioned refresh implementation, deferred legacy
domain schema, and unverified documentation/test coverage. These are not
completion decisions. B2 remains open.

### Follow-up workspace audit (2026-12-04)

The multi-project browser smoke confirmed all six local registrations render,
the five absent-journal projects remain explicitly empty/unknown, and the
read-only path does not create journals. The project detail UI now exposes
each intent's last journal event and timestamp, and renders a bounded 10-row
recent-activity table from those same journal-backed intent projections. This
addresses the presentation gap where recent activity was only implicit in
the intent table's update ordering. A Firefox read-only browser smoke against
the live six-project registry passed; see
[`website_project_management_activity_view_smoke_2026-12-04.md`](../results/website_project_management_activity_view_smoke_2026-12-04.md).
At a requested 500-pixel browser window (488 CSS-pixel effective viewport),
the page had no horizontal overflow. Activity and intent update timestamps
are now formatted as local date/time values after the first pass exposed raw
epoch milliseconds. A later responsive rehearsal superseded the original
viewport limit; see below.

A 2026-12-05 Projects-view rehearsal with a populated work item initially
found no page-level horizontal overflow at actual 500, 720, 768 and 1,024
CSS-pixel viewports; that session clamped narrower requests. A follow-up
Playwright-managed Firefox run exercised 320, 360, 375, 488, 500, 720 and
1,024 CSS pixels with a populated project card and work row and found no
document, body or card overflow. See
[`website_project_management_responsive_rehearsal_2026-12-05.md`](../results/website_project_management_responsive_rehearsal_2026-12-05.md).

A synthetic Firefox source-state rehearsal confirmed explicit absent-journal,
torn-tail and unavailable-project messages and unchanged disposable state;
details are in
[`website_project_management_project_states_rehearsal_2026-12-04.md`](../results/website_project_management_project_states_rehearsal_2026-12-04.md).
Stale-snapshot rendering under a concurrent writer passed in a disposable
browser rehearsal; see
[`website_project_management_stale_snapshot_rehearsal_2026-12-04.md`](../results/website_project_management_stale_snapshot_rehearsal_2026-12-04.md).
Representative active work histories in the five other Ozma projects remain
unverified.

The console now resolves omitted state paths per registration: the owner
repository retains its configured `OZAGIA_STATE_DIR`, while other registered
repositories use their own `.ozagia/outcomes` directory. Explicit outcomes paths
continue to override both defaults. This prevents a process-wide owner setting
from aliasing multiple project outcomes journals. A focused regression test
sets the owner override and verifies three distinct resolved outcomes paths
(owner, other project, and explicit override), then adds a project through the
authenticated registry HTTP route and verifies the refreshed registration
gets its own outcomes path. Registry refresh after metadata changes applies
the same resolution. The rule is documented in
[`console.md`](../console.md).

To start using the management workflow itself, a dedicated intent was
submitted to the canonical Ozagia journal and linked to the registered
`ozagia` project. It has an explicit acceptance contract for the web/ops
stream and a queued review work item for defining representative project
baselines. The 17 existing Stream A intents were left untouched. A
token-authenticated `GET /api/projects?project_id=ozagia` returned the new
intent and work item at cursor 180 with a consistent snapshot. This is the
first real management workflow record; it does not close B1 or establish
readiness across the five empty project journals. The operation and its
limits are recorded in
[`website_project_management_first_canonical_workflow_2026-12-04.md`](../results/website_project_management_first_canonical_workflow_2026-12-04.md).

B1 remains open: only Ozagia currently has representative outcomes data, so
the project overview has not yet demonstrated that active, blocked, decided
and evidenced work is presented accurately for the other Ozma repositories.
The existing Firefox workflow is disposable and stubs terminal confirmation;
it is useful interaction evidence, not representative operational acceptance.

A 2026-12-05 first-project browser rehearsal used an empty disposable
registered repository. Read-only page load kept the outcomes journal absent;
the explicit review-and-submit flow created and linked the first intent and
rendered it at cursor 2. See
[`website_project_management_first_project_intent_rehearsal_2026-12-05.md`](../results/website_project_management_first_project_intent_rehearsal_2026-12-05.md).
This validates onboarding mechanics for the five empty registrations, but it
does not establish representative project histories or legacy mappings.

A focused Firefox keyboard rehearsal on the same date verified the project
workspace's tab arrow/Home behavior, labelled project picker, keyboard project
selection and focus transfer to the chosen card. Static DOM inspection found
associated labels for the project controls present in the empty-project view.
The scope and limits are recorded in
[`website_project_management_keyboard_rehearsal_2026-12-05.md`](../results/website_project_management_keyboard_rehearsal_2026-12-05.md).
This is partial B1 accessibility evidence, not a full accessibility audit.
The page now also has a skip-to-content link and explicit focus-visible ring;
Firefox confirmed the link is the first Tab stop, Enter focuses main content,
and the target displays the 3-pixel ring.

An earlier full-repository run on 2026-12-05 passed 8,402 tests, skipped 40,
and reported six multiprocessing `fork()` deprecation warnings; repository-
wide Ruff also passed. A later run before the on-demand event-history
addition completed with 8,406 passed, 40 skipped and 8 failed: six v5 study
resumption cases, one v5 manifest pin check, and one session-profile
multiprocessing lock timeout.
Ruff still passes. The current result is summarized in the
[readiness report](../results/website_project_management_mvp_readiness_2026-12-05.md).
The latest full-suite run in the shared checkout then completed with 8,399
passed, 40 skipped and 19 failed in 14m40s on Python 3.14.8. Seventeen failures
are v5 evaluation/resumption checks in `tests/test_eval_resumption.py`; two
are v5 manifest/task-fit checks in `tests/test_stage3_v5_task_fit.py`. None is
in the project-management focused suites. Repository-wide Ruff and the
focused 39-test backup/registry/workspace/console suite pass. This replaces
the earlier broad result; it does not close B1's representative-data review,
B2 migration, or B4 shared-deployment gates.

The first usable release boundary is therefore loopback-only and
single-operator. B2 still needs an actual pinned Dev Manager export and a
reviewed project/member/role mapping; the synthetic cutover rehearsal proves
the Ozagia metadata import path only. B3 still needs a reviewed assignment
contract aligned with Stream A and representative end-to-end review; do not
invent a website-only user identity model or create a second workflow store to
fill those gaps. Authentik is optional for the local one-user mode. B4 still
needs an operator-selected hosting/TLS boundary, real human TTY confirmation,
and a recovery rehearsal against the chosen deployment before shared use.
Until those inputs are resolved, do not describe this as a
team-shared Dev Manager replacement. The practical rollout is local pilot on
the six registered checkouts, then representative-data review, followed by
role enforcement/membership and real migration decisions before shared
cutover. RBAC remains designed for future named/project-scoped use; the local
pilot has no user identities or membership enforcement.

The dated B0–B4 readiness matrix, current six-project journal state and
rollout sequence are consolidated in
[`website_project_management_mvp_readiness_2026-12-05.md`](../results/website_project_management_mvp_readiness_2026-12-05.md).

Do not claim the management stream complete until its increments meet their
exit criteria. An initial backlog or mockup is not a working website.

The owner-local candidate artifact now includes a dated, preliminary read-only
repository screening for the Ozagia, Ozma, OzmaConnect and Website task
candidates. It distinguishes apparent existing implementations, stale
contracts, missing paths and unverified behavior; none is treated as a
completion decision. The cutover worksheet now asks the operator to record
continue/split/already-covered/obsolete/out-of-scope decisions, confirm
project/path boundaries, configure identity and membership policy, and only
then prepare a reviewed registry import. This is preparation for B2 review,
not migration or acceptance.

A read-only current-source audit of six Ozma candidates is recorded in
[`ozma_pending_candidate_source_audit_2026-12-04.md`](../results/ozma_pending_candidate_source_audit_2026-12-04.md).
It finds current mesh-test API usage, partial replay-window docs, GraphQL and
Moonlight test files still excluded from CI, an absent release guide, and one
named runtime-state ignore rule. The audit intentionally
does not set reviewer decisions or claim test acceptance; the 57-row legacy
candidate set remains unimported and unmapped.

A second static audit reviews the eight Connect candidates against the current
registered [OzmaConnect checkout](../results/ozmaconnect_pending_candidate_source_audit_2026-12-04.md).
It records that several legacy paths and contracts have moved or been replaced
by the current root app and relay architecture. The report leaves dispositions
unset pending product-owner review; old task paths are not treated as current
acceptance criteria, and no legacy items are imported or mapped.

A read-only audit of five Website candidates is recorded in
[`website_pending_candidate_source_audit_2026-12-04.md`](../results/website_pending_candidate_source_audit_2026-12-04.md).
It flags current publishing gaps: draft posts are still included in generated
blog feeds and `.assetsignore` lacks the requested local/draft exclusions. The
audit does not run a build or publish; the website owner must review the
current publishing contract before those candidate tasks are rewritten or
linked as Ozagia work.

The complete 57-row migration review state is summarized in
[`dev_manager_candidate_screening_rollup_2026-12-04.md`](../results/dev_manager_candidate_screening_rollup_2026-12-04.md): 19 rows have detailed source audits, five additional Ozagia rows have only preliminary signals, and all reviewer decisions and intent mappings remain unset. The rollup keeps Dev Manager's own 11 implementation tasks separate from the four Ozma product project groups and preserves Stream A's Ozagia work as an upstream dependency.

Project metadata updates now fail closed when a repository root changes while
the outcomes directory is implicit. The operator must provide an explicit
state path or explicitly select the new repository default. This avoids a
registry edit silently switching a project view away from its prior default
journal. The rule applies through both CLI and console registry operations;
the core registry test and authenticated console-route regression both verify
that the ambiguous update is rejected without changing the registry. The
route test also verifies that the project registration remains on its original
repository after refusal.

The console now opens on Projects, with matching initial tab and panel
accessibility state, so registered Ozma projects and their source states are
the first view on launch. The Graph view remains available as a separate tab.
The console guide now lists the six Ozma checkout IDs and paths for initial
registration, explains how to inspect an existing registry, and documents
that creating the first project intent writes to that project's canonical
outcomes journal without importing legacy work.
The project view also has a journal-derived portfolio summary for source
availability, project-linked intent/work state, decisions, blockers and
evidence. Standalone work is excluded from project ownership counts, and the
individual cards continue to show each source's own cursor and warnings.
The overview also flags bounded-query omissions, scan truncation, sequence
gaps, truncated intent event/work projections, torn journals, and stale
snapshots so its aggregate counts and cross-project queues are not presented as
complete when source coverage is uncertain.
The portfolio overview also lists queued, running, and waiting work across
linked intents, including project, current intent, dependency readiness and
local journal cursor. This gives the operator a cross-project work queue while
keeping status journal-backed and making the per-project cursor boundary
visible. A second attention list surfaces linked blockers, pending decisions
and pending evidence claims across the portfolio with the same project and
cursor context. Standalone intents remain excluded until an operator reviews
their project mapping.
The registered-project page now includes a **Go to project** picker that
scrolls to and focuses the selected project card, making the portfolio easier
to navigate with pointer or keyboard. The picker and embedded console
JavaScript passed Ruff, `node --check`, and `git diff --check` on 2026-12-04;
these are syntax/patch checks, not a browser acceptance result.

### Local pilot readiness snapshot (2026-12-04)

A fresh read-only audit through the same project registry and
`project_workspace` projection used by the console found all six registered
repository paths present. No project returned an unavailable error, stale
snapshot, torn tail, or sequence gap. The current operational boundary is:

| Project | Journal | Cursor | Linked intents | Local pilot use |
| --- | --- | ---: | ---: | --- |
| `ozagia` | Current | 180 | 1 | Continue the management-stream intent; review each standalone item before linking it. |
| `ozma` | Absent | 0 | 0 | Can start reviewed new work; inspect the repository and agree a baseline before treating it as existing-work coverage. |
| `ozma-ai` | Absent | 0 | 0 | Can start reviewed new work; inspect the repository and agree a baseline before treating it as existing-work coverage. |
| `ozmaconnect` | Absent | 0 | 0 | Can start reviewed new work; inspect the repository and agree a baseline before treating it as existing-work coverage. |
| `ozma-widgets` | Absent | 0 | 0 | Can start reviewed new work; inspect the repository and agree a baseline before treating it as existing-work coverage. |
| `ozma-website` | Absent | 0 | 0 | Can start reviewed new work; inspect the repository and agree a baseline before treating it as existing-work coverage. |

This means the loopback, single-operator console can be piloted for new,
reviewed project work across the six registrations. It does not establish
coverage of current Ozma backlogs: only Ozagia has any linked workflow, and
the other five journals have not been initialized. For each project, verify
the repository and project ID, inspect existing work with the project owner,
create an intent with reviewed outcome and acceptance criteria, then add
current work through that linked intent. Do not bulk-create placeholder
journals, infer ownership from repository location, or mark an empty journal
as an empty backlog. The separate cutover worksheet remains the gate for
mapping legacy tasks.

The audit was read-only and made no journal or registry changes. It confirms
local pilot preconditions (registered path, readable current/absent source
state, and isolated project registration), not representative-history
accuracy, browser acceptance, multi-user authorization, or migration
completion. See [`console.md`](../console.md) for startup and first-use steps
and [`2026-12-04_dev_manager_cutover_runbook.md`](2026-12-04_dev_manager_cutover_runbook.md)
for the migration review gates.

### Backup snapshot hardening (2026-12-05)

`ozagia project backup --root OWNER --output DEST` now creates a private,
lock-coordinated snapshot in a pre-existing destination parent directory and
refuses a symlink destination. It
includes the owner registry and each registered outcomes store.
`ozagia project backup --verify DEST` checks the manifest inventory,
file hashes, owner-only modes, project mappings against the stored registry,
and journal metadata against stored journals before an operator follows the
documented manual
restore mapping. A disposable restore test copied the snapshot back to its
registered owner, nested cutover-review and external project-state locations,
then replayed the journal and verified the expected cursor and intent. The
copy uses no-follow file opens, refuses a destination created concurrently,
syncs each staging directory including the root before atomic publication, and
fails closed if a staging-directory sync fails or the unlocked cutover-review
tree changes during its copy. If the parent-directory sync after publication
fails, the CLI reports durability as unconfirmed and preserves the published
snapshot for verification. The cutover tree still has no cross-process lock;
restore remains manual, and host-loss, off-host retention and active-writer
recovery remain unverified.
The focused backup/registry/workspace/console suite passed 48 tests. See
[`console.md`](../console.md) and the [MVP readiness report](../results/website_project_management_mvp_readiness_2026-12-05.md).

### On-demand project intent history (2026-12-05)

The live project overview marked its compact latest-event summaries as
bounded, but the expanded intent row had no way to load the remaining events.
It now offers a **Load recent journal events** action backed by
`GET /api/project/intent-events`, with a 50-event UI default and a 100-event
API cap. The route checks the selected project, allows unlinked standalone
intents present in that project journal, and refuses intents linked only to a
different project. It returns event count, cursor and truncation state, and
does not mutate the journal. Focused tests cover authentication, cursor/event
ordering, bounded responses, cross-project refusal and no-write behavior.
Firefox loaded the live Ozagia management intent's three-event history at
cursor 180 without page errors or journal changes. The full
backup/registry/workspace/console suite passed 37 tests at that point; Ruff
and JavaScript syntax checks pass. A follow-up browser accessibility smoke activated the
history button with Enter and checked its labelled event disclosures and
column-scoped headers. The live evidence is in
[`website_project_management_live_registry_api_smoke_2026-12-05.md`](../results/website_project_management_live_registry_api_smoke_2026-12-05.md).

## Bound history reads and check client parity

Use a long synthetic project history and a delayed event. Load the project summary
first and request the evidence for one decision on demand. Bind pagination to
journal revision and audience, and require explicit refresh when that view
expires.

Compare initial bytes, render latency and event counts against full history
loading. Verify that the conversation, tracker and operator views agree on the
same goal and pending approvals after reconnect. Leave all workflow transitions
with the journal owner.
