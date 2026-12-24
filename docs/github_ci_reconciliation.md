# Reconcile GitHub Actions evidence

For an open supervised Ozagia PR, use
`python -IB -m ozagia.integrations.ozma.supervised_ci PLAN PIN` with the
independently reviewed canonical plan digest. The command reads GitHub
metadata through `gh`, compares the exact ten-job profile and rechecks both
PR revisions and the workflow attempt. `ready_for_review` requires a clean
merge state and all steps passing. No push, merge or approval is performed.

Add `--save` to retain the run and attempt jobs beside the plan in a private
directory. The two filenames use the verified capture digest. A complete
attempt with failures or a non-clean merge state has a `held-` prefix and
still exits with status 2. Failed attempts cannot establish a passing merge.
Both files are checked again before returning. Existing files
must match byte for byte. After integration use `--merged RUN JOBS CAPTURE_PIN`
with those paths and the original reviewed digest. GitHub may remove the PR
association from the run once merged. The reader validates the association
from the original capture, rechecks the merged PR directly, and requires all
other run fields and the entire job inventory to match. It checks ordered
base and head parents and identical head and merge trees. Squashes and
rebases require separate reconciliation.

For one event-driven readback on Linux, use
`python -IB -m ozagia.integrations.ozma.supervised_ref CLONE PLAN PIN RUN JOBS CAPTURE_PIN HEAVY_LOCK CONTROLS`.
Use a dedicated clone with the supervised branch already fetched from the
Ozagia HTTPS origin. The reader locks the checkout directory and subscribes
before inspecting the tracking ref. The coordinator still owns the fetch.
Once the ref leaves the planned base the reader takes the shared heavy lock,
checks local parent order and tree, and compares the hosted capture and merge.
It exits on contention, STOP or PAUSE in the controls directory, or a changed
input. Restart with the original arguments to inspect an already arrived ref.
There is no write to Git or the review evidence.

Use `--wait-capacity` to queue for the shared heavy lock instead of exiting
on contention. The observer retains its checkout lock and monitors controls
while queued. It rechecks the pinned inputs and tracking ref after acquiring
capacity. STOP or PAUSE cancels queued acquisition.

To start before merge, use `supervised_ref --follow CLONE PLAN PIN HEAVY_LOCK
CONTROLS` with the reviewed plan in a private directory. The first JSON line
records the checked open PR and saved capture. A held result exits 2. On
success the reader retains checkout ownership, releases the shared heavy
lock, and waits for the coordinator's fetch. A second JSON line reports the
integration comparison. A fetch between capture and subscription is covered
by reading the ref after subscription. To resume after an interruption use
the explicit capture arguments above with the preserved files and digest.
The observer never approves or merges a PR. Packed refs are supported even
when the loose tracking directory does not exist at startup.

Use `--follow --retain-capture` to resume with the original arguments after
a STOP or restart. Before reporting a passing open PR, the observer stores
a create-only link from the reviewed plan digest to the capture digest in
the private plan directory. On restart it checks both files against the
original job inventory, emits `status: resumed`, and waits for integration.
It still checks the merged PR and hosted attempt. A corrupt link or missing
capture file stops the comparison. This option retains premerge evidence
only. Use `--replay-tests` for an already completed local test report.

Optionally supply `--merge-notice FILE` on a dedicated clone of the public
repository. Atomically publish a small JSON object containing `action: closed`,
the integer PR `number`, `repository.full_name: ozmalabs/ozagia` and
`pull_request.merged: true`. This only wakes the observer. It checks the
retained capture, merged PR, hosted commit parents and tree before fetching
the exact merge from the fixed HTTPS origin. It checks the remote tip twice,
compares local objects and advances only the supervised tracking ref from
the reviewed base. The checkout and FETCH_HEAD stay unchanged. A restart
with the original capture reads an already imported merge without fetching.
An external event source must supply the notice; no webhook is installed.

When the coordinator already receives GitHub's REST merge response, use
`--merge-response` instead of `--merge-notice`. After an independently
reviewed, head-pinned merge, the coordinator atomically publishes the raw
successful response as `PLAN_DIGEST-merge.json` next to the plan (replace
`PLAN_DIGEST` with its full digest). No second event producer is needed.
The response lacks a PR number, so the observer requires its SHA to match
the merge independently retrieved for the pinned repository and PR. All
tracking ref checks still apply. The observer never issues a merge request.
If the response is lost, reconcile the PR before using the closed event
path. Never repeat a write to obtain a missing notification.

For **trusted code only**, add `--verify-tests REPORT SHA256` to either
`supervised_ref` command. Supply the raw SHA-256 of the reviewed branch's
`ozagia check --integrated --integration-base BASE --json` report. After
the tracking ref and GitHub agree, the observer copies the exact merge and
parents from the local clone into a temporary repository, runs the merged
checkout's selected tests, and compares the changed files, selection and
passing test identities. This executes local code with the current user's
permissions. The temporary checkout isolates Git changes, not privileges.
The child uses a restricted environment without inherited credentials or
external test manifests. A skip, failure or mismatch holds `local_tests`
and exits 2 while retaining the hosted result. The temporary checkout and
raw output are discarded; the result includes both report digests. This
is a repeatable local check, not independent acceptance.

To retain a successful report, add `--save-tests`. The plan directory must
be private to the current user. The raw report can include paths, test
output and failure diagnostics. Keep it private. Use `local_tests.report_file`
and the independently retained `local_tests.after` digest with
`--replay-tests MERGE_REPORT SHA256` instead of `--save-tests` on restart.
Keep the original `--verify-tests` branch report and digest. Replay rechecks
the hosted and local merge, both byte pins and both test inventories without
running tests. `local_tests.reused` distinguishes replay from a fresh run.
A missing or altered replay report holds the comparison without rerunning it.

For a fresh inventory containing `test_bootstrap_b4_mr1_cli`, add
`--route-manifest /absolute/path/to/route-policy/Cargo.toml`. The observer
checks a fixed digest of ten reviewed route-policy and portfolio-queue files,
copies them to temporary storage, and checks the locked crate archives in
the local crates.io cache. It uses the stable rustup toolchain with a private
offline Cargo home and one build job. Missing inputs or changed sources hold
the comparison. Omit this option on replay.

For a reviewed merge that selects both the G07 lifecycle tests and the
local authority SDK round trip, use `--native-fixtures BRIDGE SHA256 V74 SDK`
on a fresh run. Supply the trusted `g07_fixture` executable, its separately
reviewed SHA-256, the historical `portfolio-v74` directory and a local SDK
repository. The observer stages the pinned graph, queue, executable and SDK
revision privately and checks them again after the tests. It runs the merged
suite with a private `/tmp` and isolated network namespace. The observer's
parent directory must be writable and outside `/tmp`. The historical fixture
provides no consumer attestation, operational identity or dispatch authority.

To continue to local SDK checks in the same observer, use `--dependent-sdk
SDK_CHECKOUT FULL_COMMIT` with `--verify-tests`. Optionally add
`--dependent-media CONTROLLER_CHECKOUT FULL_COMMIT` and `--dependent-ozmaos
OS_CHECKOUT FULL_COMMIT`. Use dedicated trusted checkouts. Only a matching
merge test comparison enters this stage. The observer holds shared capacity,
claims the SDK checkout non-blockingly, and uses the SDK journal to run or
reuse role, local mock consumer, storage and requested dependent checks.
The media check includes controller HLS. Unavailable media or OS inputs
hold their own comparison while eligible checks continue. Inspect
`dependents.checks` and `dependents.holds`; a held dependency exits 2.
No SDK publication, hosted retry, operational lease or acceptance is issued.

For a reviewed SDK revision eligible for a storage test change, also pass
`--prepare-storage`. The observer retains checkout ownership while the
existing SDK worker prepares one private candidate, checks it with the
separate storage verifier and rehearses rollback in private Git state.
Inspect `dependents.checks.prepared` for the commit, assessment, rollback
revision and reuse flag. No eligible proposal or a verification failure
holds `dependents.holds.preparation`. No source branch is moved and the
candidate still requires independent review before publication.

Built-in private preparation uses the SDK role ledger inside each candidate
directory. The verifier process claims and releases `mock.review` for its
tests. The parent claims `mock.writer` for the private Git change and releases
it before retaining the result. Readback checks both receipts, process IDs,
the four ordered transitions and the absence of active leases. Reopening
the same candidate does not claim either role again. These local identities
share an account and confer no external authority. Custom review callbacks
remain separate from the built-in candidate cache.

For historical reconciliation add `--sdk-integration FULL_COMMIT` to
`--prepare-storage`. The SDK checkout stays at the reviewed base. The
integration commit must already be available locally, differ from the
private commit and have just the base as its parent. The observer compares
the complete tree, changed path and exact product with the retained private
commit and verifier assessment. Inspect `dependents.checks.sdk_integration`.
A mismatch holds the comparison and preserves the prepared work. This
local comparison does not establish remote publication or SDK CI status.

To verify the associated SDK push, add `--sdk-hosted STATE PLAN PIN`
with the portfolio state and separately reviewed SDK CI plan and digest.
The reader only requests hosted metadata after matching the local SDK
integration. It checks the portfolio tracking revision, reviewed workflow
attempts and ordered step results. `dependents.checks.sdk_hosted` records
the SDK push separately from the Ozagia pull request. If unavailable,
`dependents.holds.sdk_hosted` retains the reason while the local results
remain available. Replay rechecks hosted metadata. It never reruns CI.

With `--dependent-ozmaos`, supply `--os-ci BRANCH EVENT RUN ATTEMPT`
once per requested event (`push` or `pull_request`). Both must match the
local OS revision. Each event is reported separately in `dependents.checks.os_runs`.
A cancelled PR job holds `os_pull_request` even if the push passed. The
observer still checks the other event and retains all completed work.

`--wait-publication` with `--sdk-hosted` emits an intermediate held result
when the portfolio evidence pair is temporarily absent or replaced. The
observer retains the tracking checkout and releases shared capacity while
waiting up to 30 minutes for a filesystem event. It then reacquires capacity and SDK ownership,
checks the private candidate again and retries only the hosted comparison
once. Other holds remain in the final result. A wrong plan pin does not
trigger this wait. STOP or PAUSE interrupts the wait.

If the wait expires, preserve the original report. After publication, run
`python -IB -m ozagia.integrations.ozma.retained_publication REPORT SHA256
SDK BASE STATE PLAN PIN LOCK` with the single held JSON result, its reviewed
byte digest, the original SDK checkout and base, the same SDK hosted inputs
and shared heavy lock. The reader rechecks the private assessment, role
history, rollback and integrated tree before and after the hosted comparison.
It emits only the SDK result and source digest. It does not rerun the merge
tests, invoke a writer, change the original report or clear unrelated holds.

For a trusted self-check with a verified `--overview-bundle`, use
`python -IB -m ozagia.integrations.ozma.overview_integration ROOT REPORT
SHA256 BUNDLE_DIR LOCK CONTROLS`. Supply the original source checkout,
the complete SDK listener JSON result and its independently checked byte
digest. The command verifies the sole changed path, repaired bytes, parent,
tree and rollback evidence. It runs the integration range in a disposable
clone and requires the same passing inventory with no skips. The resulting
report is retained in the private bundle directory. Use `--replay REPORT
SHA256` to check that report again without rerunning the tests. The source
checkout stays on its original revision. Publication requires separate review.

For the same comparison on an SDK wake, add `--verify-overview-bundle` to
`--watch --heavy-lock LOCK --ozagia ROOT HEAD --integration-base BASE
--overview-bundle BUNDLE_DIR`. The listener reserves one check for a given
source range, test inventory, bundle and verifier. A completed reservation
replays the saved test report; an interrupted reservation stays held for
inspection. The original checkout still has drift, so its self-check remains
held even when `overview_integration.status` is `matched`.
If the original range skipped only `test_bootstrap_b4_mr1_cli`, supply
`--overview-route-manifest PATH` on watch or `--route-manifest PATH` on
the standalone verifier. The repaired run must pass the entire original
inventory, including B4, using the reviewed offline inputs described above.

For a local transfer drill add `--overview-transfer CONTROLS` to that watch
command. The listener checks the controls directory for STOP and PAUSE and
retains the heavy lock through the drill. A private bare repository receives
the exact repair. The first writer stages it, a concurrent claim is refused,
and the successor claims only after release. The previous lease is checked
for rejection before rollback and restoration. A separate local checker
compares the private ref. Six role transitions and three ref changes are
required, with both roles vacant at the end. Replay checks the saved ledger
and reflog. A partial transfer requires inspection and cannot start over in
the same directory. The identities are local mocks under one account. This
drill grants no operational authority and never updates a remote branch.

For a separately reviewed listener report use `python -IB -m
ozagia.integrations.ozma.overview_transfer --transfer ROOT BUNDLE_DIR REPORT
SHA256 CONTROLS LOCK`. The original checkout must still be clean at the
rehearsed base. The report must include the matching private integration.

Supply `--overview-evidence SOURCE FOLDER REPORT SHA256` alongside
`--verify-tests` on the merge observer to compare the transfer with the
actual integration. Preserve a clean checkout at the pre-repair source and
pin the listener report containing `overview_transfer`. The observer checks
the merged inventory, original repair, branch head, tree, lease history and
private reflog. A missing transfer stays held; reconciliation cannot start
one. Unrelated dependent results remain visible. A supplied offline B4
manifest is used by the listener only when B4 was the sole skipped test.

For an overview drift failure, run `python -IB -m
ozagia.integrations.ozma.overview_repair CHECKOUT FULL_COMMIT` against a
clean trusted checkout named `ozagia`. This read-only command proposes one
`REPO_SHAPE.md` refresh only when the stable hash differs. A second render
must match the temporary candidate. Environment-only changes produce no
patch. Review the returned diff and verify the affected tests independently
on a disposable checkout before integration.

Run `python -m ozagia.integrations.github_ci plan.json run.json jobs.json`
on an authenticated GitHub REST capture. Supply the workflow run object and
its **attempt-specific** jobs response with `per_page=100`. Only complete
single-page inventories are supported. No network calls are made.

The host provides a trusted plan with `repository` (`owner/name`), `revision`
(full commit SHA), `branch`, `event` (`push` or `pull_request`), `workflow_id`,
`path`, `run_id`, `attempt` and `jobs`. For a same-repository pull request,
also supply `pull_request` (number), `base_branch` and `base_revision`.
Pin each job name to the SHA-256 of its reviewed ordered list of step pairs
`[[number,name],...]` encoded with Python `json.dumps` using separators
`(',', ':')`, default ASCII escaping and UTF-8. Derive this inventory from a
separately reviewed workflow run. Recheck identities after workflow changes.

Exit zero requires successful completion of every expected job and step.
Failures and skips produce a negative report. Malformed, incomplete or stale
captures raise an error. Keep the plan and capture digests with the report.
The caller must authenticate the source and check the latest attempt and
remote refs. A PR result does not establish a merge. Capture the separate
push run for the actual integration revision. No report grants approval,
renews a receipt, or authorizes dispatch.
