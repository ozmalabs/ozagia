# Organisation, project type and ownership in Ozagia's relationship graph

**Status:** design extension to the [adaptive process library](2026-12-10_adaptive_development_release_process_library.md). The [manifest resolver](../../src/ozagia/core/process_organisation.py)
now reads explicitly supplied TOML. See [process commands](../processes.md) and
the [bounded implementation](2026-12-10_process_library_implementation.md).
This advisory projection does not authenticate the manifest author, confer
membership or enforce a platform gate.

## Model

Use one relationship surface with separate **organisational**, **technical dependency**, and **policy** views. A project is a unit of ownership and intent; a repository is a source of code. Projects may span several repositories and a monorepo may serve several projects. A planned project can exist before any repository does.

| Node | Relationships and meaning |
| --- | --- |
| `Organisation` | `contains_unit` to optional nested `OrgUnit`s (e.g., division or portfolio); `offers_profile` to its versioned defaults and `declares_policy` to explicitly required rules. Stable namespaced ID, distinct from a forge account or domain. |
| `Project` | `member_of` one primary policy-bearing organisation/unit, or none for a personal project; additional `affiliated_with` edges are descriptive. `classified_as` a primary `ProjectType`, optionally with capabilities such as `published` or `multi-package`; `uses_repository` has repository role and optional package/path scope. |
| `ProjectType` | Examples: `personal-script`, `library`, `cli`, `web-service`, `research`, `documentation`. A stable type reference selects defaults; classification alone grants nothing. Stack, distribution channel and lifecycle (planned, maintained, archived) are separate fields, not extra project types. |
| `Repository` / component | Existing federation member/package identity; repository roles include primary source, documentation, build infra and deploy infra. Keep package dependency, API integration, lineage and grouping semantics unchanged. |
| `Team` or `Principal` | A typed `responsible_for` edge to an organisation, project, repository/component or lifecycle stage, with role (e.g. owner, maintainer, release steward, service operator), source, scope, optional validity and visibility. Multiple maintainers are fine; unclear responsibility is reported, not guessed. |
| `Profile` / `Process` / `Policy` | Separate versioned references for style, development, release, ownership defaults and required gates. `recommends` is advisory, `applies_profile` is an explicit selection, and `requires_policy` has an explicit trusted authority and scope. Keep full policy files outside the cached graph; project provenance points to their pinned contents. |

Composition and responsibility edges must not appear in dependency cycles, build order, reverse dependencies or search boosts by default. Record source locator and digest, asserted/observed/inferred status, scope and freshness on every relationship. Git `origin`, forge team, `CODEOWNERS`, and package author fields can provide **observations**; none alone establishes membership, legal ownership or permission. Do not infer personal identity from Git email, expose private identity evidence across tenants, or turn a project role into a credential.

## Inheritance and authority

1. **Declare the scope.** New-project planning accepts `organisation`, optional `unit`, project type, intent, and optional owner/team. A missing organisation or type is valid; show generic defaults or labeled suggestions. Duplicate primaries, conflicting owners of an exclusive stage, unknown references, parent cycles and equally ranked conflicting settings are diagnostics. Never choose a primary membership because repos share strings or a technical dependency.
2. **Resolve unpinned defaults; keep policy separate.** For a new project, use built-in defaults → organisation baseline → ancestor units outermost to innermost → the most-specific applicable project-type profile → explicit project/component choices. For an existing project, observed config remains the evidence of what currently happens, not proof of compliance or an override of required policy. Compose process stages by stable ID; explicit removal of advisory stages is allowed and explained. An authorised exception to required policy must be scoped, explicit, time-bound where appropriate, and recorded separately. Rules that conflict without a declared resolution block the affected plan; they do not stop unrelated advisory work.
3. **Reuse style and ownership sensibly.** Resolve project-type defaults for formatter/linter/build tools, naming, tests, version and changelog conventions, CI checks and release steps. Suggest the right team/roles from declared defaults; don't assign a user or copy an unrelated sibling project's credentials. Detect existing local formatter and workflow choices and provide a minimal diff or leave-as-is option, not mass normalization. Required organisation rules may call for changes but the planner never applies them silently.
4. **Pin and explain.** Show the effective value, provider profile and digest, overridden alternatives, unresolved conflicts and requirements. Pin the membership/profile/policy/intent snapshot in the proposal; later organisation updates yield a reviewable upgrade diff, not retroactive workflow replacement. If required policy data is stale, missing, or unavailable, show the gap and withhold affected readiness claims. No default can grant CI, repository creation, deployment or publish authority.

**Example:** A new internal CLI in an existing organisation inherits its standard formatting and pull-request checks plus the CLI type's packaging profile. Its `release: none` intent makes registry publication not applicable; it doesn't inherit the organisation's web service rollout. If the CLI will distribute bundles, it can opt into the organisation's draft release profile and add an install-smoke check. A project with no organisation gets a small local default and no implied release. A project that already publishes through a different system is reported as such; any required organisation policy conflict is shown for review.

### Worked resolution record (illustrative, not configuration)

For a proposed `example/tools/ledger-cli` project, the plan should explain its decisions in terms a maintainer can verify:

| Effective item | Source and status | Why |
| --- | --- | --- |
| Owner: Developer Tools team (suggested) | Organisation directory, unit ownership default | A named role has been suggested, not assigned at the forge; if no team is recorded, keep the owner unknown. |
| Lint and test on proposed changes | Organisation baseline plus CLI profile (inherited) | Use the organisation's check conventions and the CLI's package test command; no service rollout steps apply. |
| Local install smoke on release plans | CLI profile (conditional) | This checks package users' installation path; regular documentation changes need not build a release. |
| No publication for this request | Project intent: internal, no distribution | A dormant draft-release recommendation is not a publish destination or authority. |
| Published bundles need integrity evidence | Organisation policy, scoped to distributed bundles (currently not applicable) | If distribution is later requested, record artifact digests and the prescribed release steward before planning publication. |

The exported plan pins the manifest and profile digests and reports `recommendation`, `requirement`, `observed practice`, or `unknown` separately. For example, updating this team's formatter recommendation changes a subsequent proposal, not a previously approved plan. Transferring the project to another unit requires explicit selection and a new plan; references to old owners or profiles remain historical, not inherited authority.

## Integration and acceptance

- Keep [repository relationships](2026-11-27_repo_relationships.md) and their existing federation manifest/cache semantics. Add an explicitly configured, versioned organisation/project profile manifest (initial proposed format TOML) as a source; the local `core/project_registry.py` still maps project IDs to workspace/journal locations. Project policy sources come from trusted organisation configuration or a locally approved pinned export, not arbitrary repos. `core/supergraph.py` can project this as an optional typed section with source hashes and stale/unknown reporting; cache format changes need compatibility handling and must not rebuild on read.
- Start with read-only effective-profile previews for `process discover`, `process plan`, and new-project planning, plus organisation/project/type/ownership filters in the relationship view. Only expose policy and owner details the caller may see. A proposed scaffold lists files and inherited profile pins; creating repositories, applying files, changing permissions, and enabling release workflows are separate operations.
- Fixture acceptance: a new CLI inherits style and type defaults but no unwanted publisher; a new service gets its distinct promotion requirements; a project with two repos and a scoped monorepo component keeps ownership and dependencies separate; existing repo divergence and missing or conflicting authoritative policies are explicit; no-org projects work unchanged; archived membership grants nothing; inherited profiles resolve deterministically and graph cache staleness cannot silently change an approved plan. Assert organisational edges never affect dependency topology or confer permission.

## Explain every effective setting

Build a fixture with two teams sharing a repository, a project override, a missing
parent and a policy cycle. Show the value, source revision, inheritance path and
unresolved conflict for each setting. Distinguish organizational ownership from
technical dependencies and execution grants.

Change a parent profile and compare incremental recomputation with a complete
rebuild. Verify unrelated projects remain unchanged. Cache by profile digest and
explicit membership revision and measure invalidated descendants per edit.
