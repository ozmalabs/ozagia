# Ozagia web and project-management MVP readiness

Date: 2026-12-05. This is a current-state assessment for replacing the
defunct Dev Manager across the registered Ozma repositories. It distinguishes
using Ozagia for new, explicitly reviewed work from migrating existing Dev
Manager work or opening the service to a team.

## Readiness decision

The loopback console has working paths for a **single-operator pilot to track
new, reviewed work** in the six registered repositories, with disposable
browser/API evidence. The latest read-only project projection now replays
Ozagia successfully at cursor 267, with one project-linked and 44 standalone
intents. The other five journals remain absent; an absent journal can be
initialized by the operator's explicit review-and-submit action, while merely
opening Projects leaves it absent. Representative project-owner acceptance
and migration review are still open.

It is **not ready to claim complete replacement of Dev Manager**. Five of the
six repositories have no canonical Ozagia outcomes history, none of the 57
legacy candidates has a reviewer decision or Ozagia intent mapping. The
local single-user MVP does not require external authentication. The B0
interface map records optional Authentik and RBAC for future named or
multi-user access; neither is implemented or needed for the local pilot.
Existing legacy status must not be represented as journal history.

## Requirement matrix

| Area | Current evidence | State | Remaining for MVP / cutover |
| --- | --- | --- | --- |
| B0: product and authority boundary | Local loopback single-user use needs no external identity provider. The console's generated bearer URL is an HTTP access guard, not a user identity or role system. Workflow remains canonical in outcomes journals; the existing registry is project metadata only. The B0 interface map defines optional Authentik OIDC, principal, membership, role and route-enforcement contracts for future named or multi-user access. | **Local pilot supported; optional Authentik/RBAC design recorded** | No identity work is needed for the local MVP. Before multi-user/project-scoped access, configure Authentik if chosen; implement OIDC session and `(issuer, sub)` validation, an audited project access registry, default-deny role checks on every read/write, backup/export/restore coverage, and role-denial tests. |
| B1: project discovery and overview | Six primary repositories are registered. Projects defaults as home; cards show source state/cursor, work, dependencies, decisions/evidence, activity and incomplete/unavailable state. Intent details can load bounded, project-scoped canonical event history on demand. Firefox exercised onboarding, keyboard navigation, responsive widths from 320–1,024 CSS pixels, a two-journal synthetic portfolio with running, blocked, pending-decision and evidenced work, and the live six-project registry with explicit absent states. Axe reported no violations; Orca emitted speech for page landmarks, headings, tab and scrollable table group. A targeted live check activated the new history control by keyboard and verified table/disclosure semantics. | **Usable, not representative-accepted** | Review real linked histories for active, blocked, decided and evidenced work across the relevant projects. Five journals are absent; standalone Ozagia intents remain unmapped. Complete manual screen-reader review of all views and project-owner acceptance of representative histories. |
| B2: project administration and migration | Local registry supports add/update/archive/restore/history and review-before-apply metadata import/export. Six paths and journal locations resolve independently. A synthetic cutover rehearsal passed. Route regression confirms that changing a repository with an implicit outcomes path is refused without altering metadata. | **Local metadata admin works; migration open** | Pin an actual Dev Manager export, review project/path scope and all 57 task decisions, map continuing work to canonical intents, and reconcile project-link IDs. Membership mapping is N/A for the no-identity single-user mode; only complete identity/role mappings if named or multiple users are in scope. No workflow history is imported. |
| B3: work, decision and evidence operations | UI/API creates and revises intents, links projects, adds work/dependencies, queues/starts/finishes attempts, cancels or interrupts work, records evidence, requests gates and records decisions through canonical operations. Gate requests use canonical `create_gate`, require expected-base and current passed validation evidence, and fence the exact reviewed revision atomically. Route regressions cover missing evidence, success/idempotency and a revision racing gate creation. A Firefox run completed approval after the exact PTY phrase. | **Single-operator workflow is functional; not a team workflow** | The canonical `WorkItem` has no assignee field. Attempts carry `worker_ref` and `assignment_ref`, not an authenticated human principal; upstream Stage 2 explicitly leaves authenticated principal assignment open. This does not block the local single-operator MVP. If named/multiple users are added, coordinate principal attribution with the optional Authentik/RBAC layer and assignment fields upstream. Queueing does not dispatch a worker. |
| B4: operations and recovery | Disposable restore rehearsal reconciled registry and journal. Torn-tail recovery has preview and explicit apply. Loopback token and browser stop behavior were exercised. `project backup` creates lock-coordinated snapshots; `project backup --verify` checks manifest hashes, file modes, missing/unindexed files and unsafe paths. A disposable restore from the generated layout recovered the registry, owner-local cutover review file and outcomes journal. | **Local snapshot and disposable recovery path; deployment hardening open** | Rehearse recovery on the intended deployment; define backup cadence, off-host retention, monitoring, upgrade and support procedures before shared or remote use. Authentik/RBAC configuration is needed only if the selected deployment requires named users or project-isolated access. |

## Current registered data

The newest read-only inventory is in
[`ozma_project_baseline_inventory_2026-12-05.md`](ozma_project_baseline_inventory_2026-12-05.md):
registry revision 6, Ozagia current at cursor 267 with one linked and 44
standalone intents, and five absent project journals. The cursor-253 and
earlier observations below are historical browser/API evidence.

The current read-only `project_workspace` projection found six registered
projects and registry revision 6. All six repository paths were available.
In a follow-up CLI observation on 2026-12-05, `ozagia` had a current journal
at cursor 253 with one project-linked
management intent and 37 standalone intents; the other five projects have no
journal and cursor 0. None of the standalone intents is mapped here by
inference. A first live projection reported a stale snapshot; four immediate
repeat reads were consistent at cursor 226. The authenticated API then
returned a consistent snapshot at cursor 231 with no omitted intents, torn
tail or sequence gap. A subsequent Firefox run rendered the live six-project
registry at cursor 236, showed the linked queued review task, and displayed an
explicit absent-journal warning for the other five projects. It found no
horizontal overflow at a 1,268-pixel viewport. All six journal files remained
byte-for-byte unchanged during the API and browser reads. A before/after
SHA-256 comparison also confirmed that all six expected journal paths were
unchanged during the follow-up CLI projection. Cursor movement between
observations is recorded in the live smoke report; no work ownership was
inferred. The first-use browser rehearsal independently confirms an operator
can start reviewed work in an empty registered project without implicit
journal creation. The newer CLI cursor is not browser evidence and does not
establish that the project owner's review history is representative.
The follow-up Firefox console-surface check also rendered all six cards, with
Ozagia at cursor 253 and the other five journals absent at cursor 0; it
exercised Projects/Graph/Status tab-to-panel switching, found no horizontal
overflow, and confirmed the journal hashes stayed unchanged. It is recorded in
the [live registry/API smoke](website_project_management_live_registry_api_smoke_2026-12-05.md)
and remains a UI smoke rather than representative-history or screen-reader
acceptance.
That same smoke now covers all seven console tabs: each selected tab matched
its active panel, and the visible buttons and form controls had accessible
names or labels in the DOM-level check. WebDriver key input also traversed
the seven tabs with ArrowRight and verified backward wrap and Home behavior.
Firefox computed accessibility properties confirmed all seven tab roles and
names plus non-empty accessible names for all 49 visible controls across the
views.
An Orca 46.1 keyboard follow-up emitted all seven tab names while real
ArrowRight input moved focus and selection through the console. It does not
replace a screen-reader user's review of the complete content and controls.
Keyboard activation of the live intent-history control also caused Orca's
speech log to include its “Showing … intent events” status; history-table
header navigation and user assessment remain open. See the
[accessibility rehearsal](website_project_management_accessibility_rehearsal_2026-12-05.md).
The API and rendered project card were also compared at cursor 253: the single
linked intent, 37 standalone intents, queued work, portfolio counts, bounded
history warning and incomplete-source count matched. All six journal hashes
remained unchanged. See the [live smoke report](website_project_management_live_registry_api_smoke_2026-12-05.md);
this is current Ozagia projection consistency, not acceptance of histories in
the other five projects.
The all-view responsive sweep also found and fixed a Graph notice wrapping
defect: an unbroken JSON aperture-cap diagnostic caused page overflow at 360
and 375 CSS pixels. The repeated Playwright sweep covered all seven views at
seven widths from 320 to 1,024 CSS pixels with no document or body overflow;
table overflow remained in labelled, keyboard-focusable regions. Details are
in the [responsive rehearsal](website_project_management_responsive_rehearsal_2026-12-05.md).

The owner-local candidate review contains 57 rows: 46 product-project
candidates and 11 Dev Manager implementation candidates. Decisions and intent
mappings are all unset. Detailed current-source screening exists for 19 rows
and preliminary signals for five more; the other Ozagia rows still need
review. See the [screening rollup](dev_manager_candidate_screening_rollup_2026-12-04.md)
and [cutover worksheet](../plans/2026-12-04_dev_manager_cutover_runbook.md).
The pinned candidate extract's 46 product rows cover Ozagia, Ozma, Website
and Connect only; it has no Ozma AI or Ozma Widgets candidates. Those two
registered projects therefore need separate owner baseline/source review,
and the absence of candidate rows must not be read as an empty backlog. The
57-row digest and unset-decision state were rechecked against the owner-local
source audit on 2026-12-05. A read-only source baseline for those projects is
in [ozma_ai_widgets_source_baseline_2026-12-05.md](ozma_ai_widgets_source_baseline_2026-12-05.md);
it records documented scope, the Ozma AI checkout's concurrent local edits,
and owner review steps without creating or mapping work.

## Practical rollout

1. **Local pilot now:** run the loopback console over the six registered
   repositories. For each new outcome, create an intent and criteria from its
   project card, review, submit, then add linked work. Review existing work
   before linking; do not treat an empty journal as “no work”.
2. **Baseline review:** have each product owner define the project boundary
   and representative active/blocked/decision/evidence examples. Record those
   as new Ozagia history only after review; keep old status in the preserved
   legacy export. Use the [six-project owner review worksheet](ozma_project_owner_baseline_review_2026-12-05.md)
   to capture the boundary, source references and decision for each registered
   repository.
3. **Migration rehearsal:** capture and pin an actual legacy export, complete
   project/member/task mappings, then rehearse registry import and journal
   reconciliation. Keep every candidate decision reviewable.
4. **Beyond the local pilot:** the single-operator loopback workflow needs no
   Authentik login; an SSH tunnel can provide remote browser access while
   retaining the loopback server boundary. Before direct network exposure,
   define the network/TLS boundary. Before multi-user/project-scoped access,
   configure an identity/session mode and enforce the designed roles
   server-side. Verify backup/recovery and rollback for the chosen deployment.

## Verification evidence

- Latest full repository suite in the current shared checkout: **8,399 passed,
  40 skipped, 19 failed** in 14m40s on Python 3.14.8. Seventeen failures are
  v5 evaluation/resumption checks in `tests/test_eval_resumption.py`; two are
  v5 manifest/task-fit checks in `tests/test_stage3_v5_task_fit.py`. These are
  outside the website/project-management stream and were left untouched. The
  focused backup/registry/workspace/console suite passes 48 tests, and
  repository-wide Ruff passes. Eight multiprocessing fork deprecation
  warnings were reported.
- First project intent, operator stop, worker assignment, approval-request,
  project-state and existing end-to-end browser rehearsals are indexed in
  [`2026-12-04_website_project_management_stream.md`](../plans/2026-12-04_website_project_management_stream.md).
- Focused first-use, keyboard, operator-stop and responsive reports are in
  `docs/results/website_project_management_*_rehearsal_*.md`.
- The current Projects view accessibility rehearsal is in
  [`website_project_management_accessibility_rehearsal_2026-12-05.md`](website_project_management_accessibility_rehearsal_2026-12-05.md).
- The two-project synthetic journal and browser rehearsal is in
  [`website_project_management_multi_project_rehearsal_2026-12-05.md`](website_project_management_multi_project_rehearsal_2026-12-05.md).
- A current Firefox smoke loaded all six live registrations, fetched the
  Ozagia intent's complete three-event history on demand and confirmed those
  reads did not create or alter journals in
  [`website_project_management_live_registry_api_smoke_2026-12-05.md`](website_project_management_live_registry_api_smoke_2026-12-05.md).

The evidence supports a bounded local pilot. It does not satisfy B1's
representative-history exit or B2/B4 shared-cutover exits; those remain open.
Neither existing identity candidate is ready for Ozagia shared use: the
OzmaOS Authentik service is disabled and unconfigured, and the Ozma Controller
IdP prototype has an unimplemented OIDC token exchange. The controller's
separate username/password JWT endpoint does not by itself establish an
Ozagia browser session, project membership or operation roles.
This does not block the loopback single-operator pilot; Authentik/RBAC is an
optional future path for named or multi-user access.

## Follow-up verification (2026-12-05)

The approval-request route now passes the browser-reviewed `revision_hash` to
canonical `create_gate`; that helper checks it before evidence validation and
passes the resolved hash to the journal's atomic `record_gate` fence. A route
regression forces an intent revision between the route's initial read and
canonical gate creation and verifies a stale response with no gate appended.
A project-registry route regression verifies that changing a repository while
leaving its implicit outcomes path unresolved returns an error and preserves
the registry. The focused outcomes/effects, end-to-end and project workflow
suite passed **32 tests**; Ruff, Python compilation and `git diff --check`
passed. This closes those two code-level regressions; it does not close
representative-history review, migration decisions, identity or shared-use
readiness.

The responsive rehearsal now also covers true sub-500 CSS widths in a
Playwright-managed Firefox session: one populated project card and current
work row showed no document, body, or card horizontal overflow at 320, 360,
375, 488, 500, 720 and 1,024 CSS pixels. This closes the narrow-width gap for
that Projects view scenario; it does not establish screen-reader, zoom, other
tab, or representative-history acceptance.

The populated multi-project rehearsal exercised independent Alpha and Beta
journals at cursors 6 and 5. The browser showed Alpha's running and dependency-
blocked work, Beta's pending gate and current evidence, distinct per-project
cursors, bounded-event detail and a correctly scoped portfolio queue. A new
projection regression verifies the same states and confirms the read-only
projection leaves both journal trees unchanged. The six project-workspace
tests passed; Ruff, Python compilation and `git diff --check` passed. This is
synthetic acceptance and does not close review of the real project histories.

The same populated view then passed axe-core 4.14.1's WCAG A/AA and
best-practice checks with no violations at 320 and 1,024 CSS pixels. A single
one-character journal cursor was reported as an incomplete contrast check;
manual computed-color review found a 15.1:1 ratio. The audit also verified
the first-Tab skip link, tablist keyboard behavior, and focus for overflowing
tables. This is automated DOM and keyboard evidence, not manual screen-reader
acceptance. See the accessibility rehearsal report for exact scope.

The local backup command writes a private, hash-indexed snapshot without
creating missing project stores. A disposable restore copies back the
registry, a nested owner-local cutover review file and a registered project's
outcomes journal; it verifies the review-file bytes, registry entry and
recovered journal cursor. `project backup --verify` checks that snapshot files
and recorded modes match the manifest and rejects missing, unindexed, changed
or unsafe files. Journal replay returned the expected cursor with no
truncation. Tests also cover CLI creation/verification, absent and archived
stores, symlink refusal, unsafe destinations and a busy outcomes lock that
must fail cleanly without publishing a snapshot. The backup command requires
an existing destination parent directory and refuses a symlink destination.
Snapshot payloads and the manifest are synced with owner-only modes already
applied, and every staging directory including the root is set to owner-only
and synced before publication; a pre-publication directory-sync failure
removes the staging tree and publishes nothing. The verifier checks owner-only
permissions on the snapshot root, all nested directories and the manifest. It
also binds project IDs, names, state paths, repository paths and journal
metadata to the registry and journal copied into the snapshot. If
syncing the parent after rename fails, the CLI reports unconfirmed durability
and leaves the published snapshot intact for verification. The combined
project backup, registry, project-workspace and console-workflow suite passed
**48 tests**.
Ruff, Python compilation and `git diff --check` passed. Host-loss recovery,
off-host retention and recovery while writers are active remain unverified.
The cutover review tree has no cross-process lock; a simulated artifact change
during snapshot makes backup fail closed and discard its staging directory.

The backup verifier no longer resolves a Git owner root, so it can verify a
snapshot from outside an Ozagia checkout. A CLI regression replaces owner-root
discovery with a failing sentinel and confirms verification still succeeds.
The focused suite remains at **48 passing tests**; Ruff, compilation and diff
checks pass.

The latest full repository suite completed with **8,399 passed, 40 skipped
and 19 failed** in 14m40s on Python 3.14.8. Seventeen failures are in v5
evaluation/resumption checks and two are in v5 manifest/task-fit checks. None
is in the project backup, registry, workspace or console workflow suites.
Repository-wide Ruff passed, and the focused 39-test project suite passed at
that verification point. The current focused suite now passes 48 tests. This
replaces the earlier 8,406/8/8 run as the current broad result; it does not
close the upstream v5 failures.

## Replay recovery and current source health

The earlier replay failure at record 231 (`attempt.finished`) reported an
invalid v5 native dispatch receipt schema or outcome. The shared outcomes
source now accepts the legacy `ozagia.study_native_dispatch_receipt.v1` receipt
for protocol v5 while supporting the versioned v5/v6 receipt forms. The Ozagia
journal was not rewritten or truncated by this stream: its first 253 lines
match the pre-replay snapshot byte-for-byte, and 14 subsequent records were
appended by the concurrent outcomes stream. A fresh read-only projection
replays the current 267-record journal successfully, returning one
project-linked intent and 44 standalone intents. Its current SHA-256 is
`8f5dc819117b466707130cd3a072777e4e389ba0c7ac3e6eaf833f5bf72dae4d`.
The other five registered project journals remain absent.

Before any upstream recovery work, an owner-only snapshot was created at
`/home/matt/.local/state/ozagia-project-backups/2026-12-05-pre-replay` using
`ozagia project backup`. `ozagia project backup --verify` returned
`verified: true` for all six registrations at registry revision 6, including
the owner-local cutover review files. The backup retains the 253-record
Ozagia journal with the same SHA-256 shown above and records the other five
stores as absent without creating them. The backup directory and snapshot
root are mode `0700`; the verifier also checked file contents and private
modes from the manifest.

After replay recovered, a second owner-only snapshot was created at
`/home/matt/.local/state/ozagia-project-backups/2026-12-05-recovered-267`.
Manifest verification returned `verified: true` for all six registrations
and registry revision 6, with the recovered Ozagia journal at cursor 267.

A current headless Firefox session also rendered the six project cards at
cursor 267, navigated all seven tabs with matching panels, and loaded the
linked management intent's three-event history. It found no horizontal page
overflow at 1,280 CSS pixels, and the journal hash was unchanged. This browser
evidence is recorded in the [live registry/API smoke report](website_project_management_live_registry_api_smoke_2026-12-05.md);
project-owner and manual screen-reader acceptance remain open.

As a follow-up, standalone intents are now collapsed under a disclosure labeled
“Standalone work (not linked to this project)” with a count, so opening a
project card foregrounds only its linked work. The existing table and detail
controls remain available when expanded. Python compilation and
`git diff --check` passed. A Firefox 153.0.3 / geckodriver 0.37.0 follow-up
rendered all six registered cards, showed the Ozagia standalone disclosure
closed with count 44, and found no horizontal overflow. A read-only API
projection confirmed Ozagia at cursor 267 and five absent journals; SHA-256
hashes for all six journal paths were identical before and after the request.
See the [live registry/API smoke report](website_project_management_live_registry_api_smoke_2026-12-05.md).
The card's Recent activity table was then scoped to project-linked intents;
Firefox showed one Ozagia row for its one linked intent and explicit empty
activity messages for the five projects with no linked intents. A second
read-only API/hash check again confirmed cursor 267 and unchanged journals.

## Focused web-boundary review (2026-12-05)

Read-only inspection of `src/ozagia/console.py` confirmed that workflow and
registry `POST` routes are explicitly allowlisted, disabled for non-loopback
listeners, token/cookie authenticated, and require an exact same-origin
`Origin`. Bodies require bounded `Content-Length`, JSON content type and
UTF-8 JSON. Mutation handlers delegate to canonical `OutcomeStore` operations
or the owner-local registry. The inline UI builds text through DOM text nodes;
no `innerHTML`, `document.write` or `eval` sink was found. This is a focused
source inspection, not a penetration test, remote-deployment authorization, or
multi-user access-control review. Remote writes remain disabled and shared
deployment remains unresolved.

The current migration inputs remain review aids rather than a cutover export:
the owner-local 57-row candidate and context files are hash-pinned, explicitly
marked `not_an_import`, and retain no reviewer decisions or intent mappings.
The read-only source audit describes local database snapshots, but no
Ozagia-compatible full export or reviewed project/work mapping has been
accepted. The cutover runbook remains the procedure; it does not authorize
import or migration by itself.
