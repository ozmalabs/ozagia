# Ozagia website and project management stream

Status: approved direction; B0 interface discovery is recorded and B1 local
read-only workspace implementation is in progress. This is Stream B of the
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
standalone work and retains each journal's state and cursor. The console adds a
Projects view for current work, dependencies, attempts, blockers, decisions
and evidence. The registry contains project identity and repository metadata
with a bounded local audit history. Metadata export omits workflow history, and
import validates a reviewable bundle before requiring an explicit `--apply`;
receiving-host paths must be reviewed. The registry is not a membership or
authorization system. The project page now supports single-operator metadata
registration, updates and archive/restore from the local registry. A first
bounded B3 operation is also available: the project view can review and append one queued work item against the exact
current intent revision and active project-link ID. The route is
token-authenticated, same-origin checked, loopback-only, idempotent, and
delegates to `OutcomeStore.add_work`; stale revisions fail. Decision recording
still uses the existing gate-specific TTY confirmation, and organization login
is not implemented. B1 exit is **not claimed** until behavior,
no-write/isolation properties and UI access states have been verified against
representative repositories. B3 is **not claimed** until mutation security and
journal integration are verified and the remaining work lifecycle and
decision flows are covered.

Do not claim the management stream complete until its increments meet their
exit criteria. An initial backlog or mockup is not a working website.
