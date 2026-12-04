# Ozagia website and project management stream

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
- Select the site's deployment and identity approach from repository and
  operator constraints; separate local/operator-authenticated behavior from
  organization-authenticated identity and authority. Record unresolved
  external identity inputs rather than treating them as configured.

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
the unselected organization identity, hosting, backup and cross-project
journal-topology inputs.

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
authorization system. The project page supports single-operator metadata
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
revision checks. It also starts and finishes ordinary attempts through the
canonical operations: start retains dependency, quota, pin and study checks;
successful finish requires same-intent current-revision evidence, and
unresolved effects block success. Active-attempt interruption is not exposed.
The project view now projects current gate context and can request a decision
through `decide_gate`; the terminal still requires the existing exact
gate-specific TTY phrase, preserving the current user-authority boundary.
The start, finish and queued-cancel routes also verify that the target work
item has an active journal link to the selected project; the project UI hides
these controls for standalone or other-project intents. The project-workflow
suite verifies that an other-project work item remains unchanged when a
different project's start route is used. Current B3 interaction is still
single-operator: there is no human assignee model or assignment flow, evidence
recording is now available for linked intents through the same shared,
digest-bound TTY confirmation used by the CLI, and approval-request authoring
beyond the existing gate model is not exposed in the web UI. The evidence
route test confirms a noninteractive request appends nothing and a confirmed
request records through `OutcomeStore.record_evidence`.
Organization login is not implemented. B1 exit is **not claimed** until behavior,
no-write/isolation properties and UI access states have been verified against
representative repositories. B3 is **not claimed** until mutation security
and journal integration are verified across the complete workflow, including
the remaining assignment and approval-request flows. Local HTTP tests cover
the currently exposed intent/work/attempt/evidence/decision slices. A Firefox
153 headless smoke run on disposable data rendered the absent-journal warning,
created and linked an intent through the UI, then previewed and recorded an
evidence claim; the canonical journal contained the expected evidence event.
That smoke used a stubbed terminal confirmer and did not exercise the real TTY,
attempt lifecycle, or cross-repository browser workflow. Representative-
repository review remains outstanding.

The console guide now documents a stop-writers filesystem backup and restore
procedure for the owner registry and per-project outcomes stores. The outcomes
CLI has a read-only recovery preview and a separate `--apply` action for
canonical torn-tail recovery. This is manual backup guidance, not a backup
utility or a rehearsed recovery guarantee. No
direct Dev Manager importer exists: project metadata can be exported/imported,
but each legacy project-to-intent mapping must be reviewed and linked in the
canonical Ozagia journal. Legacy users, approvals and task history are not
automatically migrated. Cutover and recovery rehearsals remain open B2/B4
exit evidence.

Do not claim the management stream complete until its increments meet their
exit criteria. An initial backlog or mockup is not a working website.
