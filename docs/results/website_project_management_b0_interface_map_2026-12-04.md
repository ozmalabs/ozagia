# Website and project management stream: B0 interface map

Date: 2026-12-04. This is the discovery artifact for Stream B in the
[website and project management plan](../plans/2026-12-04_website_project_management_stream.md).
It describes the repository interfaces and deployment constraints inspected
for the initial increment. The statements below describe the state at discovery
time; they are not a current implementation inventory. Since then, an
owner-local registry and multi-project console have shipped for a bounded
single-operator pilot. See the current [MVP readiness assessment](website_project_management_mvp_readiness_2026-12-05.md)
for implementation evidence and remaining gates. This artifact remains useful
as a record of the original interfaces and deployment decisions.

## Interfaces observed at discovery time

| Need | Existing interface | What it provides | Gap for the website |
| --- | --- | --- | --- |
| Local repository overview (at discovery time) | `ozagia-console` / `src/ozagia/console.py` | Single-repository, token-protected, loopback-first read-only HTML console. Status, graph, worktree, resources, test plan, research and action previews. Static inline UI; GET/HEAD only. | The current console has since gained the registered-project workspace and journal-backed workflow described in the readiness assessment. Remote mode still has no TLS or multi-user authorization and remains unsupported for untrusted networks. |
| Intent list and detail | `core.outcomes.view.list_view()` / `view()` | Versioned `ozagia.outcomes.view.v1`; journal-backed state, current work/attempt, pending decision, blocker, evidence references, outcome and operation proposals. MCP exposes list/show/events. | The compact list view does not include project links. Detail view is derived from `OutcomeStore.inspect()`, whose raw result includes links, but the public projection does not currently present project membership as a normalized field. |
| Workflow operations | `OutcomeStore`, `outcomes_cli.py`, MCP outcomes tools | Journal-backed intent, work, attempt, decision, evidence, scope and backend operations. Operations validate against current revision and existing policy/gates. | No web routes are wired to these projections or operations. The site must call these owners and preserve their revision checks; it must not write journal records itself. |
| Project association and authority | `OutcomeStore.link_project()`, project-scope grant/revoke, project backend mappings | Stable project IDs can be linked to intents; grants carry scoped capability and revocation records; backend bindings are explicit. | A project link is not a project catalogue. There is no project metadata/membership store or organization identity provider in this repository. Link presence alone must not be interpreted as read access. |
| Persistent and cross-project state | `config.state_path()` and `OutcomeStore(root, state_dir=...)` | By default each checkout uses its own `.ozagia/` state and outcomes journal; `OutcomeStore` can be given a separate state directory. | A multi-project site needs an explicit registry and a decision whether it reads each repository's journal or uses one registered shared journal. Sharing a state directory without a documented ownership/backup model is not a deployment decision. |
| Deployment and identity | Local console CLI and runtime/service tooling; OzmaOS has an optional Authentik service definition | Loopback token access for one operator; OzmaOS describes Authentik as a self-hosted OIDC/SAML identity provider on port 9000. | No website deployment target, TLS termination, organization login, membership authority, or user-to-principal mapping is configured for Ozagia. The Authentik service is disabled by default in OzmaOS, and its environment template contains placeholders; this is a candidate provider, not evidence of a configured or running integration. |

## B0 decisions and open inputs

1. **MVP deployment recommendation:** keep the first website local/operator-only
   and loopback-bound. Use the existing self-contained console pattern for a
   read-only project workspace. Do not expose its bearer token on a shared
   network. The local single-user MVP needs no external identity provider.
   Any remotely reachable or multi-user deployment needs an explicit trusted
   network/TLS boundary; add Authentik and enforce RBAC if named identities or
   per-project access are required.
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
   host, project migration source/export format, backup owner/location/
   retention, and whether the first pilot must be reachable from another
   device. The identity direction selected after this discovery is recorded
   below; this repository does not configure the Authentik application or
   deployment.

### Identity-provider reconnaissance (2026-12-05)

The registered Ozma checkout includes an OzmaOS Authentik service definition
(`ozma/ozmaos/firstboot/services.py`) and a placeholder environment template
(`ozma/ozmaos/services/authentik/env.template`). The service is marked
`default_enabled: False`; the template has placeholder secret and database
values and does not define an Ozagia client, claims, or project-membership
mapping. A read-only local container inventory at the time of review showed
no Authentik container running.

The Ozma Controller checkout at revision `6f9d9aed0` also contains local-user
JWT authentication and an IdP prototype. `OZMA_AUTH` and `OZMA_IDP` both
default off, and the IdP starts only when both are enabled. The controller's
`POST /api/v1/auth/token` accepts username/password and returns a controller
JWT with global controller scopes; this is not an OIDC browser-login flow or
a project-membership assertion. The separate IdP discovery document advertises
an authorization-code flow, but `IdentityProvider.token_endpoint()` currently
returns HTTP 501 (`controller/idp.py`). The controller source therefore does
not yet provide a verified OIDC relying-party path for Ozagia. Authentik and
the Controller remain candidates to evaluate, not configured or ready
integration at the time of this reconnaissance. Authentik is optional and not
required for the local single-operator MVP; see the design below.

### Optional Authentik and RBAC design (2026-12-05)

The operator may use Ozagia without an external identity provider for local
single-user work; that is sufficient for the MVP. Authentik is the preferred
optional login if named identity is later wanted, initially for one human.
The current loopback console still uses a generated bearer URL as an HTTP
access guard; it has no user accounts, Authentik login or per-project RBAC.
That URL guard is not a user identity system. The inspected OzmaOS Authentik
service remains disabled by default and its environment template contains
placeholders. Do not invent an issuer, client secret, redirect URI or TLS
endpoint.

**Optional authentication contract:** if Authentik login is enabled, use
OpenID Connect Authorization Code with PKCE.
Validate the configured issuer, signature and allowed algorithm, audience,
expiry, not-before, state and nonce. Use the immutable `(issuer, sub)` pair as
the principal key; email, username and display name are labels, not keys or
authorization grants. Establish a server-side session in a secure,
HttpOnly, SameSite cookie; protect state-changing requests against CSRF. Do not
trust user or role headers unless a specifically configured trusted proxy
removes client-supplied copies and signs or overwrites them.

**Future RBAC contract:** when named principals, multiple users or
project-scoped access are needed, Authentik can authenticate the person and an
Ozagia-owned project access registry stores principal-to-project role assignments and an
append-only administrative audit trail, separate from canonical outcomes
journals. Project-link records do not grant membership. The registry must be
included in backup, verification, restore and reviewed metadata export before
it is used for real access decisions. Unknown principals, projects and roles
are denied by default.

| Role | Scope and capabilities |
| --- | --- |
| `reader` | Read the authorized project's overview, linked intents, work, decisions, evidence references and journal history. |
| `contributor` | `reader` plus create/revise/link intents, add work and dependencies, operate attempts through canonical routes, and submit evidence claims. Cannot decide approval gates or change memberships. |
| `reviewer` | `reader` plus record decisions on eligible gates through the canonical operation and its existing exact typed confirmation. Cannot grant memberships. |
| `project_admin` | `reader`, `contributor` and `reviewer` capabilities for assigned projects; manage that project's metadata and grant/revoke `reader`, `contributor` and `reviewer` roles. |
| `platform_admin` | Full cross-project administration: register/archive projects, manage all memberships and policy, and use project capabilities. Global scope is explicit; it is not implied by successful login. |

Role grants are additive; the API computes effective capabilities and checks
them server-side on every project read and mutation. The UI only reflects
those decisions and is not an enforcement boundary. The initial user is
first authenticated principal is provisioned out of band as `platform_admin`
with an audited bootstrap record; first login never grants administrator by
default. When one person holds both `contributor` and `reviewer`, the existing
typed gate confirmation remains required and the audit records that one
principal performed both actions; deployments needing separation of duties
must enable a distinct-approver policy before adding other users. Journal
actor attribution uses the authenticated principal, while `(issuer, sub)` is
the stable identity reference.

This RBAC design is not a prerequisite for local single-operator use. Before
enabling Authentik login or multi-user/project-scoped access, configure an
OIDC application and issuer/client/redirect/TLS settings; verify the first
principal; implement server-side session validation and capability checks;
add the audited project access registry and include it in backup/export/
restore; then test project filtering, role denials and every mutation route.
The loopback token console remains the supported local pilot mode.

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

## B0 exit assessment (discovery-time status)

At discovery time, the interface inventory and local-first deployment
recommendation were recorded, while production identity/deployment inputs and
journal topology for new cross-project work remained open. B0 was therefore
**partially complete** then. Current Stream B status and outstanding B0/B1/B2/
B3/B4 gates are tracked in the [MVP readiness assessment](website_project_management_mvp_readiness_2026-12-05.md).
