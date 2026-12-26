# Dev Manager to Ozagia project cutover worksheet

**Legacy migration reference.** Dev Manager is discontinued. Preserve the field restrictions, review criteria and rollback record for any separately approved recovery. Do not run a cutover from this worksheet. New project work starts with the [Ozagia console](../console.md) and [runner](../unattended_project_runner.md).

Status: review template for a future migration rehearsal. It is not an
automated Dev Manager importer and does not authorize a cutover. A later
read-only search found the local `internal/dev-manager` source and SQLite
snapshots under `/applications/data/ozma-review`. The checkout is far behind
its remote and heavily dirty, so it is not a clean export tool. The snapshots
contain project configuration and task mappings, but there is no
Ozagia-compatible export file or reviewed mapping yet. A metadata-only,
hash-pinned source audit is stored locally at
`.ozagia/dev_manager_cutover/source_audit_2026-12-04.json`; it contains no task
titles, descriptions or account identifiers. The detailed path and project
mapping still need operator review. The Ozagia project registry has no
membership or role authority.

The source database is a broad application store, not a migration bundle.
Read-only schema inspection found unrelated sensitive tables for secrets,
controller and node keys, agent sessions, API usage, deployment and review
operations. Do not copy the raw SQLite databases or WAL files into an Ozagia
export or backup. A future export must be generated from an explicitly
reviewed project/task scope and a field allowlist; keep account identifiers,
credentials, execution/session data and unrelated application tables out of
the management export. The existing 57-row candidate/context files are
review artifacts with `not_an_import: true`, not substitutes for that export.

The available task database snapshot is timestamped 2026-11-29 with an empty
WAL; the separate project-review database is timestamped 2026-12-03 and has a
nonempty WAL. Their hashes and sizes are in the owner-local source audit. These
are separately captured local snapshots, not evidence of one transaction-
consistent Dev Manager export. Reconcile their source versions and project
mapping revisions before producing any cutover extract; do not combine rows
from them by assumption.

A separate owner-local review file,
`.ozagia/dev_manager_cutover/pending_task_candidates_2026-12-04.json`, contains
57 pending task candidates from the legacy Ozagia, Ozma, Website, Connect and
Dev Manager project IDs. It keeps task IDs, titles, priorities and source
project/component references, but omits descriptions, execution results,
workspace paths, sessions and account identifiers. The four product-project
groups account for 46 pending rows; 11 Dev Manager rows are included only for
an explicit scope decision. This file is a review aid, not an import.

The owner-local
`.ozagia/dev_manager_cutover/pending_task_context_review_2026-12-04.json`
adds descriptions and source issue references for those same 57 rows so an
operator can review intent boundaries. Its source and candidate digests are
pinned in `source_audit_2026-12-04.json`. It still excludes execution results,
errors, timestamps, session/account identifiers, working directories and PR
URLs. Each legacy `pending` value is explicitly reference-only; mapping
decisions remain unset and no rows are importable without review.

That context artifact also records preliminary repository signals for the six
Ozma candidates 242, 257, 298, 299, 300 and 326. Current source suggests 242
and 257 may already be covered, 298 and 299 remain excluded in CI, 300 has
several explicit ignore patterns, and 326's exact requested path is absent.
These signals guide review only; they do not assert test success or mark any
candidate complete.

It now also records signals for the eight Connect candidates 293-297 and
320-322. These distinguish the deferred legacy DNS schema and changed health
contract from current refresh routes/tests, and identify unresolved source
coverage for environment documentation, migration-chain tests and changelog
scope. They remain preliminary review notes; none sets a reviewer decision or
an Ozagia intent mapping.

The legacy deployment guide documents Authentik through trusted proxy headers
and a global username allowlist. That is a candidate identity source, not a
configured Ozagia identity or project-membership policy. The local
`devmgr-review` user service was inactive when checked; this says nothing
about remote deployments. Keep the source read-only and use this worksheet
only after an operator approves the source snapshot, mapping and identity
plan.

A synthetic rehearsal of registry preview/apply, destination path translation
and current intent linking is recorded in
[`website_project_management_cutover_rehearsal_2026-12-04.md`](../results/website_project_management_cutover_rehearsal_2026-12-04.md).
It verifies the local migration mechanics only.

The follow-up source audit found 10 legacy project configurations, 354
project-task mappings and 93 tasks marked pending in the local read-only
snapshots. The existing `task_queue` is not the only source of planned work:
the legacy feature table also contains planned and partial entries. A mapped
task status is reference data, not an Ozagia intent state. Exact snapshot
hashes, per-project aggregate counts and candidate path reconciliation are
kept in the owner-local audit artifact above rather than this versioned
worksheet. `app/work_import.py` in Dev Manager imports legacy planning tables
into that application's review work model; it is not an Ozagia importer.

The candidate project path review found exact current-root resolution for
Ozagia and the website, an unavailable old Ozma path that needs translation,
and a Connect project still rooted in the internal monorepo while current
OzmaConnect is a separate checkout. Do not apply these as mappings until an
operator confirms the intended project boundary. The other legacy projects
and the current Ozma AI and Widgets registrations also need an explicit
in-scope / out-of-scope decision.

The 57-row pending-candidate file contains 46 product rows grouped under
legacy Ozagia (27), Ozma (6), Website (5) and Connect (8), plus 11
Dev Manager implementation rows. It contains no Ozma AI or Ozma Widgets
candidates. That is a limit of this candidate extract, not evidence that
those repositories have no work; their baselines need separate owner review
and source coverage confirmation.

## Migration boundary

Ozagia's `ozagia.project_registry_export.v1` bundle imports project metadata
only: stable ID, name, repository path, optional outcomes state path and
archived/active state. It does not import users, tasks, attempt history,
reviews, approvals or evidence. Workflow status remains authoritative in each
Ozagia outcomes journal. Never translate a legacy `done`, `approved` or
`validated` flag into an Ozagia journal event. Preserve the original export
and its digest as migration provenance; explicitly map the work that should
continue as current Ozagia intents and link those intents in the canonical
journal.

## Reviewed project mapping

Create one row per legacy project. Allocate a stable `ozagia_project_id`
before importing it. Paths below are destination-host paths and must be
reviewed on that host.

| Legacy project ID | Legacy name | Legacy repository ref | Ozagia project ID | Display name | Destination repository | Outcomes state path | Action | Reviewer / status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `<legacy-id>` | `<name>` | `<url-or-path>` | `<stable-id>` | `<name>` | `<absolute-path>` | `<absolute-path-or-default>` | `import / archive / omit` | `<operator; pending>` |

For existing Ozagia projects, record `reuse` as the action and verify that the
repository and state path resolve to the intended data. Do not reuse a project
ID for a different product merely because repository names match.

## Reviewed work-to-intent mapping

Create one row per legacy task that should continue as current work. Completed
or historical tasks remain in the preserved legacy export; do not recreate
them as active work items. A linked intent describes the outcome and
acceptance criteria; its journal starts with Ozagia's own history.

| Legacy project / task ID | Legacy title / source export ref | Legacy state (reference only) | Ozagia project ID | Ozagia intent ID | Requested outcome | Success criteria reviewed | Project-link record ID | Current action | Reviewer / status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `<project>/<task>` | `<title; immutable export ref>` | `<snapshot label>` | `<stable-id>` | `<new intent ID>` | `<outcome>` | `<criteria>` | `<filled after link>` | `create / reuse / omit` | `<operator; pending>` |

If an old item groups work with different outcomes, split it into separate
intents and record the mapping for each. Keep the legacy ID and source-export
digest in migration notes or context references; do not claim old attempts or
reviews as Ozagia evidence.

## Membership and role mapping

| Legacy account ID | Identity-provider subject | Authoritative group | Requested project role | Source / reviewer decision |
| --- | --- | --- | --- | --- |
| `<legacy account / operator>` | `<Authentik issuer + subject after first verified login>` | `<optional Authentik group reference>` | `<reader / contributor / reviewer / project_admin / platform_admin>` | `pending` |

For a local single-user pilot with no identity provider, mark this table
`not applicable`; do not create placeholder users or roles. Complete it only
for a deployment that will use named or multiple users.

No external identity provider is required for the local single-user pilot.
Authentik OIDC is an optional future login; the project-scoped roles and
permission boundaries are defined in the
[B0 interface map](../results/website_project_management_b0_interface_map_2026-12-04.md).
For remote or multi-user use, Authentik group references are optional
provenance; the application-owned access registry is the authorization source.
Once implemented, record project membership there, separate from outcomes
journals; do not treat Authentik login or a project-link record as project
membership. The current code has not implemented Authentik sessions or role
checks. Local single-user operation remains available; a team-shared cutover
must wait for the access-control implementation and review.

## Cutover procedure

1. Capture the legacy project/work export, source version or timestamp, and a
   cryptographic digest. Freeze legacy writes for the projects in scope.
2. Complete the project and work mapping tables. Have a second operator review
   project IDs, repository paths, destination state paths, intent boundaries
   and every `create / reuse / omit` decision.
3. Export the current Ozagia registry before changes. Prepare a separate
   `ozagia.project_registry_export.v1` bundle with destination paths. Run
   `ozagia project import --input projects.json --root OWNER_ROOT` without
   `--apply`; inspect the preview and re-run with `--apply` only after the
   paths and IDs match the reviewed table.
4. For each mapped current task, create or identify its Ozagia intent, review
   its current revision and criteria, and link it to the selected project in
   that project's canonical outcomes journal. Record the resulting intent and
   project-link IDs in the mapping. Retry only with the original idempotency
   keys if an operation response is lost.
5. Refresh the project workspace. Reconcile active project IDs, repository
   roots, selected current intents and links against the worksheet. Confirm
   the per-project journal state and cursor. The old project/task state remains
   only in the archived source export; do not present old history as
   journal-verified evidence.
6. For a team deployment, verify login, membership filtering and backend
   operation authorization separately before inviting users. The current
   local single-operator console cannot satisfy this step.
7. Have the project owner sign off the mapping and choose a cutover time. Keep
   the source export and registry/outcomes backups through the agreed rollback
   window. Do not keep two writable task systems during migration.

## Acceptance record

| Check | Expected | Evidence / reviewer | Result |
| --- | --- | --- | --- |
| Project identity | Every in-scope legacy project maps to one reviewed stable Ozagia ID | `<record>` | `pending` |
| Repository and state path | Each destination resolves and its journal is inspected | `<record>` | `pending` |
| Current work | Every in-scope continuing task maps to a reviewed current intent | `<record>` | `pending` |
| Journal links | Each mapped intent has a canonical active project link | `<record IDs>` | `pending` |
| Legacy history | Preserved in read-only export; no legacy status is asserted as Ozagia evidence | `<digest/location>` | `pending` |
| Membership and roles | `N/A` for local single-user use; otherwise identity and access checks pass for the chosen deployment | `<local mode or identity plan>` | `pending / N/A` |
| Backup and rollback | Restore rehearsal passes for the migration checkpoint | `<rehearsal>` | `pending` |

Do not mark the cutover complete while any in-scope project, current intent,
link, membership decision, or rollback check is unresolved. A metadata import
preview is not a cutover rehearsal.

## Operator review checklist before any import

1. Review the owner-local `pending_task_candidates_2026-12-04.json` and its
   `preliminary_repository_screening` section. Treat every signal as a prompt
   for investigation, never as proof that work is complete or incomplete.
2. For each candidate, record an explicit `continue / split / already covered /
   obsolete / out of scope` decision, reviewer, date, and source evidence. For
   continuing work, define an outcome and acceptance criteria in an Ozagia
   intent; never copy the legacy status into the journal.
3. Confirm project boundaries and destination paths on the deployment host.
   In particular, resolve old Ozma path translation, Website ID reuse,
   Connect's former monorepo boundary versus current OzmaConnect, and whether
   the legacy Dev Manager itself is in scope. Decide separately whether
   Bigville, Equilibrium, Graphic Equalisation, Ocelot, sandbox, Ozma AI and
   Widgets are in scope.
4. The local single-operator cutover may continue without external login. For
   remote or multi-user access, configure Authentik if selected, establish the
   first stable `(issuer, sub)` subject, implement the Ozagia access registry
   using the B0 role matrix, and verify project filtering and operation
   authorization as separate checks. Do not invite multiple operators while
   the current loopback token mode grants global access.
5. Only after review, prepare a metadata-only registry bundle and inspect its
   dry-run preview. Back up the legacy source snapshot and Ozagia registry and
   outcomes state, then execute the cutover using the procedure above. Record
   journal cursors and link IDs and rehearse rollback before declaring success.

The screening signals were recorded on 2026-12-04 from read-only repository
inspection. They do not update the private candidate rows' reviewer decisions
and do not create Ozagia intents or project links.

## Rehearse migration without assuming ownership

Start with an anonymized minimal export containing duplicate external IDs, missing
owners, closed tasks and a renamed project. Record a field allowlist, source
digest and explicit mapping. Quarantine unresolved records for review. Do not
import unrelated application tables.

Run the import twice into disposable state. Compare counts, references, unresolved
ownership and duplicate effects. Restore the prior state and compare digests. Keep
real export access, destination membership and cutover approval independent of
this rehearsal.
