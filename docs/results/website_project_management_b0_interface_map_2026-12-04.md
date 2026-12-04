# Website and project management stream: B0 interface map

Date: 2026-12-04. This is the discovery artifact for Stream B in the
[website and project management plan](../plans/2026-12-04_website_project_management_stream.md).
It describes the repository interfaces and deployment constraints inspected
for this increment. It does not claim that a project website or multi-project
workspace has shipped.

## Current interfaces

| Need | Existing interface | What it provides | Gap for the website |
| --- | --- | --- | --- |
| Local repository overview | `ozagia-console` / `src/ozagia/console.py` | Single-repository, token-protected, loopback-first read-only HTML console. Status, graph, worktree, resources, test plan, research and action previews. Static inline UI; GET/HEAD only. | It has no registered-project catalogue, outcomes projection, project navigation or authenticated users/roles. Remote mode has no TLS or multi-user authorization and is explicitly unsupported for untrusted networks. |
| Intent list and detail | `core.outcomes.view.list_view()` / `view()` | Versioned `ozagia.outcomes.view.v1`; journal-backed state, current work/attempt, pending decision, blocker, evidence references, outcome and operation proposals. MCP exposes list/show/events. | The compact list view does not include project links. Detail view is derived from `OutcomeStore.inspect()`, whose raw result includes links, but the public projection does not currently present project membership as a normalized field. |
| Workflow operations | `OutcomeStore`, `outcomes_cli.py`, MCP outcomes tools | Journal-backed intent, work, attempt, decision, evidence, scope and backend operations. Operations validate against current revision and existing policy/gates. | No web routes are wired to these projections or operations. The site must call these owners and preserve their revision checks; it must not write journal records itself. |
| Project association and authority | `OutcomeStore.link_project()`, project-scope grant/revoke, project backend mappings | Stable project IDs can be linked to intents; grants carry scoped capability and revocation records; backend bindings are explicit. | A project link is not a project catalogue. There is no project metadata/membership store or organization identity provider in this repository. Link presence alone must not be interpreted as read access. |
| Persistent and cross-project state | `config.state_path()` and `OutcomeStore(root, state_dir=...)` | By default each checkout uses its own `.ozagia/` state and outcomes journal; `OutcomeStore` can be given a separate state directory. | A multi-project site needs an explicit registry and a decision whether it reads each repository's journal or uses one registered shared journal. Sharing a state directory without a documented ownership/backup model is not a deployment decision. |
| Deployment and identity | Local console CLI and runtime/service tooling | Loopback token access for one operator; process/service primitives exist for local operation. | No website deployment target, TLS termination, organization login, membership authority, or user-to-principal mapping is configured by this repository. |

## B0 decisions and open inputs

1. **MVP deployment recommendation:** keep the first website local/operator-only
   and loopback-bound. Use the existing self-contained console pattern for a
   read-only project workspace. Do not expose its bearer token on a shared
   network. Add production hosting only after an Ozma-controlled identity,
   TLS/reverse-proxy boundary, and authorization contract are named.
2. **Project identity:** use an Ozagia-generated stable `project_id`; treat a
   repository path/URL as a replaceable project attribute, not its identity.
   Store project metadata and membership separately from workflow state, as the
   Stream B plan requires. Project-to-intent relationships must be derived
   from canonical journal project-link records, with source and freshness
   visible.
3. **Workflow authority:** the journal remains canonical. UI reads are
   disposable projections; any later write UI calls a versioned Ozagia
   operation and displays its journal reference. Project membership filters
   visibility, while backend operation checks remain independently enforced.
4. **Journal topology remains an explicit decision:** default state is
   repository-local, while multi-project UI needs a stable way to discover
   journal locations. The first read-only slice should support registered
   repositories and their existing journals without copying or merging event
   history. Decide later whether newly created cross-repository work belongs
   in a central Ozagia journal or a selected repository journal.
5. **External inputs not established here:** the intended Ozma deployment
   host, source of organization identities, authoritative membership source,
   project migration source/export format, backup owner/location/retention,
   and whether the first pilot must be reachable from another device. These
   require operator/organization choices; this repository does not configure
   them.

## B1 interface contract

The first useful web slice should be read-only and local. A project overview
needs to show:

- registered project name, stable ID, repository location and last successful
  journal read;
- linked intents, including standalone/unlinked intents in a separate view;
- current work and attempts, dependencies, blockers and pending decisions;
- verified versus pending/stale evidence, last activity and journal cursor;
- missing journal, malformed/torn journal, permission failure, stale source,
  and truncated results as explicit states.

The existing console's bounded query parsing, token/cookie handling, no-CORS
policy, no-static-file serving and read-only HTTP method boundary are suitable
starting constraints. Add a versioned projection in `core.outcomes` for
project-level aggregation rather than constructing an independent status
model in HTML. The projection must retain source journal and cursor/freshness
per repository, because separate default journals cannot safely be presented
as one globally ordered event stream.

## Initial implementation backlog

1. Define the project registry schema and storage location, including stable ID,
   display name, repository root, optional state-directory override, status,
   and provenance. Keep membership/roles out until their authority source is
   selected; local mode can explicitly be single-operator.
2. Add a bounded, read-only project aggregation projection over registered
   repositories. It should use public journal views, report per-source errors,
   and never create state or refresh a graph as a side effect.
3. Add project list/detail routes and accessible navigation to the local
   console. Keep the current console pages available.
4. Add representative fixtures for multiple repositories, linked and
   standalone intents, stale/torn journals, missing journals and unavailable
   roots; verify no-write and isolation properties.
5. Review remote identity, TLS, membership authorization, backup/restore and
   migration before adding project administration or mutation routes.

## B0 exit assessment

The interface inventory and local-first deployment recommendation are now
recorded. The production identity/deployment inputs and journal topology for
new cross-project work remain open, so B0 is **partially complete**. B1 can
start against read-only registered-repository projections without resolving
those production choices, provided the local-only boundary remains explicit.
