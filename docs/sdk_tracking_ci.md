# Reconcile the SDK tracking observation

The SDK listener watches the reviewed plan, `handover-publication.json`, and
STOP and PAUSE in the supplied state directory and its parent. A portfolio
refresh temporarily removes the publication. Hosted comparison stays held
until it returns, then reopens the evidence even if SDK HEAD did not move.
Replacing either file during the comparison invalidates that observation.
When a hosted state is supplied, the listener also checks the state directory
and both levels of operator markers before requesting discovery metadata.
An unavailable or paused portfolio holds GitHub access for this SDK check.

For a single assessment, add `--wait-publication` to `--watch --once
--discover-ci --hosted-ci STATE PLAN PIN`. If the portfolio publication is
missing, the listener retains checkout ownership and releases shared capacity.
It waits up to 30 minutes for publication and capacity, then retries the
comparison once, without rerunning local jobs, advisory review or staging.
The listener rechecks the plan and checkout inputs. STOP, PAUSE or changed
inputs interrupt recovery. With this option a held hosted comparison exits
with status 2. A successful recovery reports `publication_retry: true`.

With `--ozagia CHECKOUT REVISION`, `--overview-successor COMMIT` compares
a rehearsed `REPO_SHAPE.md` repair against a pinned direct successor. A
detached replay retains the prior branch observation only when all other
environment lines match. The listener checks the complete tree, single
changed path and original and repaired bytes after a private rollback.
`repair_comparison` is separate from the original held self-check. No source
branch is updated. Changing only the successor reuses the rehearsal.

Add `--overview-bundle DIR` to retain a private repair commit for review.
Use an existing private directory outside both repositories. The listener
rechecks the generated patch against the rehearsed tree after rollback and
exports `refs/heads/overview-repair` in a Git bundle requiring the pinned
parent. The local author and fixed timestamp identify a reproducible
proposal. The listener never pushes it or changes the source branch.
Restart checks the bytes of an existing bundle and holds a conflicting
export. Inspect `ozagia.overview_bundle` separately from the original
self-check, which remains held until its source is repaired.

For shared capacity, pass `--heavy-lock FILE` to `ozagia check --sdk-roles
--watch` with an existing regular lock file. The checkout stays exclusively
owned while idle. Only assessment and verification hold the heavy lock.
A filesystem event interrupts a queued acquisition and causes a fresh input
check. A replaced lock file requires restarting the listener. Do not wrap
this mode in a second acquisition of the same lock.

Under the shared lock, run `python -IB -m ozagia.core.sdk_tracking_ci STATE CAPTURE`
using the supervised checkout interpreter. Supply the active rounds directory
and an authenticated private JSON capture of the reviewed main push runs.
`ac108f5ca5359378c2ae8ce89e7fafb1b0f5de02` and
`f314f0926f0150aeaf2ea7ad0910d1ff6b3cf18c` require four workflows.
`5fa4f82f693ab7bb29d31598eab4dfb4ad337d9b` and
`1de942920c8955a27891b2d24f04dac8a2319a7e` each require three: protocol,
controller HTTP and core conformance. They have different run IDs and capture
digests. Live projections did not run on either push. Individual role-lease
test results require separate job log inspection.
The active tracking record selects
the revision. An older successful capture cannot stand in for a newer one.
Capture each with `gh run view`
using the fields `attempt,conclusion,status,name,headBranch,headSha,event,url,databaseId,workflowDatabaseId,jobs`.
Keep the original job and step order. The module sorts only the run list by ID.

The reader checks the confirmed publication, paired handover reports, generated
tracking record and actual loose tracking ref before and after reconciliation.
The capture digest binds the complete reviewed response, including step names
and results. New commits and new attempts need independent review. The report
is separate from the watcher journal. It gives no comparison, acceptance,
deployment or dispatch credit and leaves the source queue unchanged.

For subsequent revisions the read-only CLI also accepts `--review FILE
--review-pin DIGEST`. A trusted reviewer must independently establish the
canonical `work_generation.digest` of the review document after checking the
exact push workflow set, job inventory, ordered step identities and outcomes
against authenticated provider data. Do not obtain the pin from the evidence
submission. The document contains exactly `schema` (`org.ozagia.sdk-ci-review/1`),
`revision`, `capture` (digest of the full capture sorted by run ID), and
`runs` (workflow name to unique positive run ID). Only the existing three- or
four-workflow profiles are supported. Built-in pins cannot be overridden.
Both files and the active tracking packet are reread. The CLI does not
authenticate a reviewer, promote a candidate or write the watcher journal.

Use `--diagnose-failure` with a separately reviewed failed push to show the
workflow, job ID, step number and step name for explicit failures. It uses
the same capture and current packet checks and emits `verified: false` and
`repair_authorized: false`. A successful diagnostic command means the
failure report was produced. It supplies no passing CI evidence. The default
reader still rejects the failed push. Inspect the provider logs separately
before proposing a repair; later skipped steps do not identify a cause.

For the optional Qt failure, `sdk_discovery_repair.preview` accepts a
host-selected `ozma-sdk:ci:test_program_table` review packet and a separately
pinned diagnostic. Both Python discovery jobs must have failed on the same
run. The host supplies an isolated reproduction callback for each set of
source bytes. Return `[FAILURE]` only for the confirmed module-level Qt skip,
`[]` for a clean import, and raise on infrastructure failure. The single
strategy moves the guard to Qt tests and keeps GTK independently eligible.
It produces a preview only. Discovery can run zero pytest cases, so verify
native test identities separately before considering the change for review.
No member checkout, journal or workflow is updated by this helper.

`sdk_repair_worklist.register` schedules that preview on a private Worklist
with `require_journal=True`. Re-register on each drain. The allocator must
durably record each selection before returning. Use a private state directory:
the proposal record contains source. Pin the diagnostic and base separately,
and bind `verifier_pin` to the reviewed reproduction and native test harness.
The host supplies isolated callbacks, immutable source and integration commits,
current STOP/PAUSE checks and resource limits. The verification callback must
report the candidate SHA-256 and all four sorted native case names without
skips or failures. The dependent readback compares the exact test file at
the integration commit. Reopening completed records does not rerun tests.
This checks one file; the host remains responsible for authenticating the
independent reviewer and reconciling the complete merged tree and CI.

### Local SDK workers

For one person, run `ozagia check --sdk-roles` in a supported SDK checkout.
It compares the five committed files at HEAD and runs the pinned tests in
Bubblewrap. No accounts, separate agents, watcher, CI capture or enrollment
are needed. If Bubblewrap is missing, the file comparison remains available
and the command exits 2. `--json` records self-check status. Uncommitted
files are outside this check. For ordinary Python projects use `ozagia check`
with optional test paths. Local checks do not claim independent approval.
Add `--preview-reverse` to generate, test and reverse the missing coverage
in temporary storage. The patch goes to stdout. On a checkout that already
has the new case, the command runs the suite and produces no patch.

`ozagia check --sdk-roles --events` reads one `wake` line at a time from
standard input. Connect a trusted local post-checkout or CI event source;
the command installs no hook. A wake carries no repository, command, role
or approval. Ozagia checks HEAD and selects a scratch preview for the old
suite or verification for the expanded suite. Each JSON line identifies
the work record and whether it was reused. State lives under the checkout's
Ozagia state directory. Duplicate wakes and restarts reuse completed results.
Inspect held work before retrying. No changes are applied to tracked files.

On Linux with `inotifywait` and `setpriv`, `ozagia check --sdk-roles --watch` runs in the
foreground. It checks HEAD at startup and listens for checkouts, local branch
updates and packed ref changes. No hook, daemon or network fetch is installed.
Create `PAUSE` in the checkout to suspend selection and remove it to recheck;
`STOP` exits. The command follows the checked-out commit, not remote tracking
refs or uncommitted edits. An unsupported revision or failed check stops the
command for inspection. Use only in a trusted checkout.
`--watch` and `--events` take the same advisory lock on the checkout
directory for the lifetime of the listener. A second listener exits with
status 2. Exit releases the lock; a replacement rechecks HEAD and reuses
completed work. The filesystem monitor requests termination on parent death.
Use `--watch --once` for a single assessment with the same capacity and
marker checks. Once the listener prints the result, it closes the monitor
and releases checkout ownership. A waiting `--standby` listener can then
claim the checkout without an operator stop. A held follow-up remains held;
inspect each requested result. STOP can end the run without any assessment.
Use continuous watch when later input changes must wake this process.

Add `--standby` to `--watch` to wait on the kernel lock for the existing
checkout owner to exit. The standby runs no checks while waiting. It acquires
immediately if there is no listener. Close an `--events` owner's input to
release after the current job. A replacement checks directory identity,
STOP, PAUSE and HEAD before selecting work. A waiting process observes STOP
when it acquires the lock; interrupt it directly to cancel the wait sooner.
Use identical state directories for both processes to reuse completed work.
If a listener dies with a running record and no prepared result, the next
owner can start one replacement for that disposable SDK check. `interrupted`
lists the original record IDs. Each replacement has its own journal entry;
the original stays incomplete. A second interruption holds that check.
This retry applies only to local role checks, storage tests and scratch
proposals. It does not retry publication, external effects or failed tests.

With `--lease-comparison`, a verified SDK checkout also runs the pinned
G08 resource lease reference models at `242034eb` and `05ebf951`. Both
commits must be available locally. Nine cases per model check admission
after release with zero, partial or complete allocation reporting and no
reclamation. Under a three-byte ceiling, with two retained bytes and one
reported, the old model admits two additional bytes. The newer model
refuses and preserves the revision. The schema is unchanged. This is one
offline semantic rollback difference; host enforcement and broader wire
compatibility remain unassessed. Inspect `lease_comparison` separately.

`--g08` runs the lease comparison and a separate `aperture_comparison`
for the `aperture.replace` obligation. It checks the same Git trees for
the contract, schema and protocol sources across the two revisions. For
each model, it exercises all 147 combinations of two nonempty sets of
three dependencies followed by one revocation. In 36 cases the older
model still invalidates the target after a dependency was removed. For
example, replace `{grant}` with `{link}`, then revoke `grant`. The newer
model keeps the target active. The comparison only observes the reference
model's dispatch boolean. Neither result grants dispatch or acceptance.

`--schema-readers PACKAGES` checks the C0 migration fixtures for directory
IR, Zigbee IR, detection profile and interaction draft. Supply the reviewed
Python 3.12 SDK conformance site-packages directory (jsonschema 4.23.0).
The listener copies only the pinned dependencies into read-only storage
and runs validation in an isolated network namespace. An absent directory
or a STOP or PAUSE inside it holds only this comparison. Install the
directory by rename or remove the owned marker to wake the listener.

`schema_readers` retains 24 results across two historical revisions, the
downstream pin, the fixture's original current revision, the portfolio SDK
revision and #62. Nine paths have no reader. Each of the 15 present readers
accepts its fixture and rejects a missing schema discriminator. Only the
downstream directory reader rejects `uninterpreted-attribute-options`.
A failed Git read cannot stand in for an absent schema. This comparison
does not exercise runtime consumers or supply G07 observations.

Use `--portfolio-readers PORTFOLIO` with SDK watch or events to select
offline comparisons from a confirmed portfolio publication. The listener
checks graph and queue bindings, traces outstanding prerequisites and ranks
the supported C0–C3, D0.1, Q1 and G08 candidates by affected task count, breaking
ties by task ID. It reads pinned Git objects at the graph revision. Queue
descriptions never become commands. G07 and Studio are outside this scope.

Supply `--schema-readers PACKAGES` for C0–C3 and D0.1. Without the pinned
packages the listener can still run both G08 checks and the 18 Q1 matrix
validator tests. Q1 does not establish provider or native qualification.
D0.1 runs 20 storage and OzmaFS tests. Its expiry validation depends on
the pinned `rfc3339-validator` and `six` modules. Missing or changed format
dependencies hold only D0.1.
C2 requires the host Gio bindings and two pinned example files in its
read-only sandbox. A skipped test holds that suite. Inspect
`portfolio_readers.ranked`, `checks` and `held`; a changed or unconfirmed
publication holds the portfolio result. These observations never mark the
source tasks complete or authorize publication.

Pass the directory containing the numbered portfolios to follow new
publications. The listener checks the newest directory and its publication
record on each change. A partial or unrecognized successor holds selection
until it can be confirmed. Passing a numbered directory pins that version;
the listener holds it once a newer version appears. A new snapshot gets
its own journal entries even when the SDK revision is unchanged.

`ozagia check --sdk-roles --watch --media /path/to/controller` follows
both local Git checkouts. Use `--events` instead of `--watch` to send wake
lines. After SDK role and consumer verification, Ozagia compares the committed
controller test and source bytes plus the SDK transform schemas to the
reviewed media projections. Seven offline suites run in a private sandbox
with the local pytest installation. Full Git history for both projections
is required. The `media` result reports held work separately from the SDK
status. Controller STOP or PAUSE affects media only. An SDK STOP exits the
listener. This comparison neither updates the controller SDK gitlink nor
establishes compatibility with the schemas missing at that gitlink.
When the seven media suites pass, `media.delivery` checks the authenticated
HLS byte-range route and the expected 404 from a broken nested route. This
requires Python 3.13, a trusted controller `.venv`, the reviewed FFmpeg tools
and unchanged projected controller files. Missing dependencies hold delivery
separately. Results describe the isolated test server only.

If a controller marker interrupts a running media or HLS comparison, the
listener records the hold. After the marker clears, one replacement may run
on the next event. The same limit applies to an interrupted disposable
comparison after process exit. Both selections remain in the journal. A
second interruption holds the check; ordinary verification errors never
trigger this retry. This recovery does not replay any publication.

If a dependent checkout is missing, `--watch` monitors its nearest existing
parent directory. Moving a ready checkout into place triggers another check
without an SDK change. Removing it holds only that dependency. Returning the
same checkout and revision can reuse previous successful results.

`--ozmaos /path/to/ozmaos` adds offline lease checks to `--watch` or
`--events`, independently of `--media`. For example, in the SDK checkout:

```sh
ozagia check --sdk-roles --watch --media ../ozma --ozmaos ../ozmaos
```

The OS check recognizes the reviewed `110e4f1b`, `abce6d22`, `1da5b9de`
`0d879871` and `68034c11` archives.
It uses the local stable Rust toolchain, cached Cargo registry and one build
job in a network-isolated sandbox. It verifies all 14 test identities and
the complete test summary. OS STOP, PAUSE or a different revision holds the
`ozmaos` result separately. These tests do not acquire a host lease.
If the listener exits during this disposable check, the next owner may run
one replacement with the same SDK prerequisite and OS archive. The original
record remains intact and appears in `ozmaos.interrupted`. A second
interruption or a recorded failure holds the result. This recovery applies
only to local checks and never triggers a hosted workflow retry.

To check Ozagia itself, add `--ozagia CHECKOUT FULL_COMMIT` to an SDK
listener. Use only a trusted, clean Ozagia checkout: this runs its selected
Python tests locally with the invoking interpreter. It requires an explicit
40-character commit ID. A different revision, a dirty checkout or a local
STOP/PAUSE holds the `ozagia` result. After a successful SDK consumer check,
the job runs `check --integrated` and records the base, selected test files,
warnings and counts. It provides a self-check, with no independent approval.
The recorded job also identifies the invoking test planner. A changed
planner requires a new selection even when the checkout and CLI are unchanged.
Changing planner bytes during a check holds that result.
The `skipped` list names tests that received no execution credit. A passing
self-check with skips still needs separate evidence for those tests.

For a branch with multiple commits, add `--integration-base FULL_COMMIT`
to `--ozagia CHECKOUT REVISION` to select tests from a reviewed ancestor
through the pinned tip. By default the listener checks the first-parent
change. Different bases have separate journal entries. Use the same base
when producing a separate report with `check --integrated`.

Add `--ozagia-comparison REPORT SHA256` to compare a separately supplied
`check --integrated --json` result (regular file up to 4 MiB) against the
listener's original test inventory. Pin the exact report bytes. The base,
revision, selection, reported files and all test identities must match;
every test must pass in the comparison. `comparison.separately_passed`
lists the original skips without changing their status. This is still a
self-check. A missing or mismatched report holds only the comparison. In
watch mode replacing the file triggers a new comparison using cached work.

For a checkout named `ozagia` with a tracked `REPO_SHAPE.md`, the same
self-check runs the overview comparison even when the selected tests pass.
Stable drift holds this self-check and returns one `overview` repair diff
for review. No files are changed. The journal retains that proposal across
restarts. Other checkout names report `unassessed` because the directory
name contributes to the overview hash. SDK and media work remain separate.
For drift in a trusted Ozagia checkout, `overview_verification` also records
a disposable rehearsal. Two fresh pytest processes must reproduce the two
stable-hash assertion failures and pass both cases after applying the diff.
The verifier reverses the patch and checks the original bytes and clean
status. A different failure, missing case or incomplete rollback holds the
rehearsal. A successful rehearsal still requires independent review.

When verification follows a single-parent commit and the checkout retains
one preview for its parent, `readback` links that record to the tested
revision. Ozagia replays the saved patch against the parent, compares the
committed bytes and test identities, and reports whether any other paths
changed. `null` means there is no unique direct preview to compare. No
local comparison establishes remote publication, hosted CI or acceptance.
Preview also applies the patch to a temporary Git index using a private
object store, verifies the staged bytes and path, records the candidate tree
ID, and reverses the patch to the original tree. The source checkout's
index and working files stay untouched. `candidate_tree_match` compares the
integrated tree with that ID; older previews without a tree return `null`.

For a trusted checkout already at the single-file reviewer-first change,
`ozagia check --sdk-roles --rehearse` reconstructs the prior proposal from
the direct parent. Only an exact tree match advances a private detached HEAD
under `.ozagia/sdk-rehearsals`. The command rechecks the resulting revision
and rolls a separate scratch ref back to the parent. Reruns reuse saved jobs.
The original checkout must retain both commits. The rehearsal requires the
default local state directory and never publishes or modifies a source ref.
The same command recognizes the single-file storage supplement addition.
It reconstructs the seven tests from the original Ozagia proposal, applies
the reviewed header and failure messages, and checks the complete Git tree
before advancing private HEAD. It then requires the dependent storage checks.

After the expanded SDK suite passes, Ozagia compares its bundled lease and
ledger sources with the verified revision. Six short local processes use the
same temporary database: a writer records a result, an overlapping claim is
denied, the writer releases, a successor claims and records a result, the
old writer is fenced, and the successor releases. `consumer` identifies this
as a local mock self-check. It confers no operating authority.

On SDK revisions containing the storage supplement, a successful role and
consumer event unlocks a separate storage check. It verifies the three Git
blobs, runs nine tests in a read-only projection, and exercises seven
comparison mutations. A changed projection holds the storage result and
preserves the role result. Older revisions report `storage: null`.
When the storage supplement passes, a separate scratch check aliases two
callers' commit keys. If the seven cases miss the collision, Ozagia previews
one regression and checks that only the added case detects it. The expanded
suite runs ten cases including receipt recovery. The proposal remains local
and requires review. `--rehearse` also recognizes the isolated addition to
the supplement and checks the parent proposal against the integrated tree.
The proposal runs the six supplement controls before staging. An unexpected
conflict on exact retry or a missing receipt leaking a key error can trigger
one correction when the control, test, exception and both source locations
match. Ozagia repeats the controls, reruns normal tests and checks the caller
collision. `proposal.attempts` records each candidate digest and failures.
Unrecognized exceptions hold the proposal.

For a live read of the reviewed SDK push, replace the capture filename in
`python -m ozagia.core.sdk_tracking_ci STATE CAPTURE` with `--hosted`.
This option uses an authenticated `gh` to fetch the exact run IDs for the
tracking revision, checks the saved review digest and reconciles a temporary
capture against the watcher. Keep `--review` and `--review-pin` for revisions
without a built-in profile. It never creates a review from fetched results.
Offline reconciliation still works without network access or credentials.

Add `--rehearse SDK_CHECKOUT` to the hosted command to run a private
integration rehearsal first. This takes the checkout listener lock, checks
that HEAD matches the tracked SDK revision before each hosted read and
returns `local` and `hosted` evidence together. If hosted evidence is
unavailable or mismatched, exit 2 preserves the local result with a held
status. A retry reuses completed local jobs and reads hosted state afresh.
The rehearsal writes only to the checkout's default `.ozagia` directory.

For the caller-isolation rehearsal, a trusted Python host may supply
`joined(..., review=callback)`. The callback receives the SDK checkout,
parent revision, proposal, candidate tree and a stop guard. It must verify
the parent, product digest and tree and return those as `base`, `product`
and `tree` with `verified=True` before the private ref can advance. On
resume after advancement it receives `None` for the proposal and must reopen
the previous assessment. The host supplies the verifier and is responsible
for its independence. An assessment is technical evidence only. No callback
is loaded from checkout data, and the CLI never grants publication rights.

After verifying caller isolation, the storage worker checks whether the
supplement detects omission of media type from the retry comparison. When
the existing tests miss it, `proposal.followup` contains a test-only diff.
The test changes only the media type and repeats the original request after
the conflict. On the matching successor, the worker reruns the control and
compares the file, Git tree and parent evidence with the saved proposal.

`sdk_integration.prepare_storage(root, review=callback, stopped=predicate)`
lets a trusted host turn a pending event proposal into a private commit.
The callback independently checks the proposed patch before the commit is
created. The worker checks the parent, file and tree, stages the result in a
private repository under `.ozagia/sdk-candidates`, then runs the integration
and rollback rehearsal there. The repository has no remote and borrows the
source object database. Restart checks the stored assessment and reuses the
same commit. Keep this local state private and trusted. The callback supplies
technical evidence only. Publication remains a separate coordinator action.

For a local run without a host callback, in a trusted SDK checkout use:

```sh
ozagia check --sdk-roles --watch --prepare-storage
```

`--events` supports the same option. For a pending caller-isolation or
media-type proposal a separate Python process reconstructs the candidate,
checks the reviewed file identities, runs the receipt and supplement tests,
and compares the old and new suites against its own fault. Only the new
test may fail under that fault. The listener creates a private commit and
rehearses integration and rollback. `prepared` includes the commit and
technical assessment. A checkout already containing both changes needs no
media-type candidate. The next check isolates `expectedRevision`: after a
successful create, changing only the expected revision to the current one
must conflict. The original retry must still replay its first result. This
appears under `proposal.revision_check`. The built-in verifier independently
omits that field from tuple comparison and requires only the new test to fail.
Built-in verification is cached separately from custom callbacks.
Both processes use the same local account; neither supplies project approval.

After the terminal rejection checks, `proposal.lookup_check` exercises
request-level receipt authorization. The listener checks the pinned
`lookupReceipt` guarantee and tests whether the supplement distinguishes
denied lookup from an authorized missing ID. The verifier independently
checks both existing and missing IDs. The proposed test restores access
and confirms the original outcome and `not_found` response.

When that same checkout advances directly to the integrated change, the
event readback and joined hosted comparison look for the private commit
created by this verifier version. `private_candidate` reports its ID,
assessment digest, test count and detected fault after checking the parent,
tree, product, patch and test identities. A missing candidate gives no
attribution. An inconsistent stored candidate prevents a successful match.

On the reviewed revision-retry supplement, `proposal.contract_scan` reads
the pinned item-store commit contract. It omits each comparison field in
turn in the scratch model and records which supplement tests detect the
omission. Encoding is covered by the separately reviewed reference suite;
the worker checks its blob before excluding that gap. It takes the first
remaining field in contract order. Only the reviewed item-only change is
implemented here. `proposal.item_check` reports the candidate or its
verification. This measures reference-test coverage, not provider behavior.

With `--prepare-storage`, use `--review-dir DIR` to transfer the verified
commit to a separate checkout for coordinator review. Supply an existing
private directory outside the source checkout. The listener exports a
detached shallow checkout containing the candidate and its parent, with
no remote or borrowed objects. The child directory is named by commit ID.
Restart reuses a clean matching checkout and refuses to replace edits.
`STOP` or `PAUSE` in the destination prevents transfer. The export does
not authorize publication.

The `review_packet` in the prepared result binds the exported commit and
tree to its fixture, test addition, contract excerpt, reference model,
separate verifier measurements and rollback revision. A local reviewer can
inspect these without receiving credentials or an entire checkout. The
packet gives no approval. `proposal.effect_check` extends the existing item
conflict test to catch unintended writes. One control publishes a rejected
item; the separate verifier stores an orphan value without a visible head.
The test checks the page and next revision, so the test count stays the same.

`proposal.revocation_check` tests an exact replay after access is revoked.
The original 40 storage cases allowed a model that returned a matching
receipt before checking access. The worker tests that early return, and
the separate verifier skips the authorization check on matching content.
The new test requires denial and then the original outcome once access is
restored. Both this increment and the preceding side-effect check start
with 13 verifier cases. The parent blob and test identity distinguish them.
Before export, the revocation proposal also runs the existing comparison
control at model line 31. Only the observed `Refused` at the restored replay
and its exact three frames permit a second strategy. This converts the
unexpected exception into an explicit test failure. The repaired case must
still pass the normal model and detect both faults. Other diagnostics hold.

A trusted Python host may pass `reviewer=callback` to `sdk_events.listen`
or `watch` with `prepare=True` and a private `review_dir`. The callback
receives a copy of the measured packet and returns bounded advisory text.
Set `callback.reviewer_id` to a stable local identifier for this reviewer.
The host chooses the independent local reviewer and enforces provider and
resource limits. The listener reserves the request before invoking it,
stores the result outside the checkout and reuses it for an identical packet.
A reservation with no result holds for reconciliation. No response text is
executed or interpreted as approval. No callback is loaded from the SDK.

For the local Glimmer gateway, add `--local-review` to `--prepare-storage
--review-dir DIR` in event or watch mode. Supply `OZAGIA_LOCAL_REVIEW_KEY`
through the host environment. The listener removes it before starting SDK
jobs. Only the fixed loopback endpoint `127.0.0.1:18024` receives the bearer
header. There is no redirect, fallback or retry. The request has a 2,048
token output budget and 120-second socket timeout. Missing credentials hold
only new reviews; an existing report can be read offline. Incomplete answers
leave the reservation held. Keep the private review directory across restarts.

With `--watch --discover-ci --hosted-ci STATE PLAN PIN`, the listener also
wakes when the plan arrives, disappears or is replaced. A changed plan must
still match the independently supplied pin. Replacement during a hosted
comparison holds that observation. A new review pin requires a new invocation.

`--coordinator-checkout DIR` with `--local-review` imports the exact reported
candidate into a separate, trusted, private clone at the base with no remotes
or object alternates. The listener takes the destination checkout lock and
creates only `refs/ozagia/review/<base>` using Git's create-only update.
Restart rechecks the same ref. A conflicting ref holds intake. The coordinator
still decides publication; neither the advisory text nor this local ref is
approval. HEAD and the working tree stay at the base.

When the worker observes a matching integration, `coordinator_readback`
checks the coordinator ref and both parent/tree pairs under the checkout
lock. A mismatched ref holds this comparison independently of CI. A matched
report includes `hosted_capture` only for verified CI at the same revision.

Portfolio readback selects the confirmed v79 or v80 snapshot before opening
the SDK tracking observation and rechecks that selection after comparison.
The v79 reader can reopen the original e655cc71 tracking profile by its
exact source digests. The v80 reader requires the new snapshot and tracking
inputs. Registration always measures current sources. A private rehearsal
or staged receipt directory cannot select the active portfolio.

## Historical storage deliveries

For a bounded two-process run use `python -IB -m
ozagia.integrations.ozma.portfolio_handoff --help`. Use fresh private SDK
and offline coordinator clones at the reviewed parent, an empty private
output directory, a separate private overview bundle directory and a
reviewed main-push plan. Supply the local review credential to the first
listener only. The command requires a known storage increment and an Ozagia
checkout needing an overview repair. It waits for the active listener to
claim the checkout, starts standby, checks exclusion and releases the
first barrier. The successor obtains ownership after release and waits
while the supervisor captures the two journals, SDK receipt and leases,
overview phases, role ledger and reflog. After replay the seven files must
match. A missing publication allows one bounded wait. An interrupted
reservation requires inspection; never overwrite a previous run. This is
a supervised local comparison with a previously integrated SDK change.
It does not merge a PR or qualify the OS PR workflow.

To start on a capture event, give the handoff `--capture-dir INCOMING`
and a separately reviewed plan and pin. The listener watches for the exact
`CAPTURE_DIGEST-runs.json` array written by `sdk_premerge --merged` into
that private directory. It holds the SDK checkout while waiting, releases
shared capacity, and stops on STOP, PAUSE or a 30-minute deadline. A
matching existing file also works on startup. It checks the pinned jobs,
the portfolio tracking tip, snapshot and ranked candidates before work
and compares them with the completed report. The event cannot select a
different target, change the plan or authorize a remote write.

For a single supervised launch, add `--capture-merged HISTORY PR HEAD TREE
BRANCH_CAPTURE BRANCH_PIN` alongside `--capture-dir`. After subscribing,
Ozagia can fetch the merged SDK evidence itself using a separate history
checkout and the retained premerge capture. The independently pinned plan
still selects the only acceptable merge and run inventory. Existing captures
skip the fetch and must pass the same checks. The completed restart path
never invokes this producer.

For a completed supervisor restart, supply the same arguments plus
`--completed-pin SHA256` using the independently retained digest of
`comparison.json`. This path needs no review key. It checks both pinned
listener reports, optional wake, private refs and seven retained files
under the output, checkout and capacity locks. It does not start workers
or contact GitHub. It compares historical evidence, so it cannot establish
the current state of the remote. A missing summary or a nonempty role
ledger WAL requires inspection; never restart the operation to infer a
missing result.

For a combined local run and a complete restart, use `python -IB -m
ozagia.integrations.ozma.portfolio_replay FIRST SHA256 REPLAY SHA256 CONTROLS`
under the shared capacity lock. Supply the original listener reports, including
all eight ranked comparisons, the SDK candidate and coordinator, media, OS
push and private overview transfer. When both reports match but lack the
portfolio publication, add `--returned REPORT SHA256` from a later replay.
Only the missing hosted comparison and coordinator readback can change.
This validates retained reports. Verify the actual Git refs and journal
separately; no OS pull request, task acceptance or operational handover is
implied.

Use `python -IB -m ozagia.integrations.ozma.sdk_premerge SDK NUMBER BASE HEAD TREE CONTROLS FOLDER LOCK`
to collect a clean open SDK PR's four checks. The command acquires the shared
capacity lock and retains the run array inside the private folder.
Add `--wait-capacity` to wait up to five minutes for a busy lock while
monitoring STOP and PAUSE in the controls and output directories.
The local SDK object store must contain the exact single-parent storage test
change. Independently pin the `capture` digest of the retained `run_file`.
After integration, pass `--merged REVISION BRANCH_CAPTURE BRANCH_PIN` with
the retained array and digest. The checkout must also contain the squash
commit with the same parent and tree. The resulting main-push plan and pin
are proposals; obtain an independent readback before supplying a reviewed
plan to the listener. Neither mode publishes a change or grants approval.

Run `python -IB -m ozagia.integrations.ozma.sdk_history_check SDK MANIFEST PIN`
to reopen up to 32 contiguous single-parent storage changes without moving
HEAD or contacting a provider. Independently check the GitHub PR metadata,
including the head commit's tree, before pinning the manifest with
`ozagia.core.work_generation.digest`. The manifest schema is
`org.ozagia.sdk-storage-history/1`; its `rows` array contains `number`,
`state`, `baseRefName`, `baseRefOid`, `headRefOid`, `headTree`, `mergeCommit`
with its `oid`, and `review_pin` for each prior CI plan. Place the reviewed
`sdk-<first eight merge hex digits>-review.json` and matching `-ci.json`
files beside it. The offline check compares the supplied head tree to the
local merge, checks the exact changed path and revalidates the three main
push workflows. It does not authenticate PR metadata, establish the current
tracking tip, or confer acceptance.

For `org.ozagia.sdk-storage-history/2`, retain each original PR head object
and include `headRefName` and `branch_pin` in every row. Pin the parsed
`sdk<PR number>-premerge.json` array of four `gh run view` captures with
the same digest function. Check the run IDs against the open PR before
pinning. The observer requires a common parent and tree for the branch and
squash commit. It checks both branch push and pull request inventories
against the reviewed workflow IDs and step sequences, then includes those
jobs in the totals. This check relies on the supplied PR-to-run binding;
the captured run fields alone do not authenticate a PR number.

`python -IB -m ozagia.core.sdk_tracking_ci STATE --discover` lists SDK
`main` push metadata for the current tracking revision. It checks workflow
IDs, repository URLs, branch, event and attempt before reporting pending,
failed or missing runs. A complete successful inventory is `review_required`.
Discovery never fetches job evidence, creates a review pin or changes the
watcher. Use the separately reviewed plan and pin for `--hosted`.

Add `--discover-ci` to the SDK listener to request that metadata on an
event. The local `origin` must name the Ozma SDK on GitHub and HEAD must
match `refs/remotes/origin/main`. The listener never fetches Git refs.
`--watch` notices changes to the tracking ref. A missing credential, changed
revision or unavailable network holds `ci_discovery` separately. A later
`wake` can refresh the metadata while reusing completed local checks.

With `--discover-ci`, add `--hosted-ci STATE PLAN PIN` to compare the
discovered inventory with separately reviewed evidence on the same event.
The listener checks the tracking revision, watcher record, complete run
IDs and pinned results. A missing or incorrect plan holds `hosted_ci`
without discarding the local result. The pin must come from independent
review. No pins are derived from discovery. Send another `wake` after CI
finishes; a foreground Git watch does not poll the hosted service.

Alternatively add `--workflow-event FILE` to `--watch --discover-ci`.
A trusted local receiver can atomically replace this file in a private
directory with a GitHub `workflow_run` completion payload. Only a completed
SDK main push at the checked-out revision for a recognized workflow and
first attempt wakes discovery. Duplicate notices and removal do not wake it.
The listener remembers at most 16 distinct notices per HEAD per process;
restart rechecks HEAD once. The file is a wake signal only. Run IDs used to
fetch evidence still come from the separate review plan. This option does
not install a webhook or authenticate the sender.

For a prepared SDK candidate, add `--compare-tracking` to `--watch
--prepare-storage --discover-ci --hosted-ci STATE PLAN PIN`. The worker
stays on the base. When a coordinator fetches `origin/main`, the listener
checks the reviewed successor against the retained private candidate,
rollback, verifier, single changed path and complete tree. It then checks
the pinned push with the portfolio record. See `tracking_comparison` for
the separate result. A held comparison preserves the local work. The
listener watches for publication changes and accepts workflow notices for
the tracking revision in this mode. It never moves HEAD, fetches or pushes.
The canonical origin for this mode is `https://github.com/ozmalabs/ozma-sdk.git`.

Add `--portfolio-tracking` to read the SDK tracking ref from the portfolio
checkout associated with `STATE`. This avoids fetching a second copy of
the integration into the worker clone. Both origins must be canonical.
The listener checks the portfolio's loose ref and Git revision, reads the
successor objects there, and checks the candidate and leases in the private
worker clone. Both checkouts remain at their original HEAD. A missing,
changed or paused portfolio source holds the comparison. The coordinator
still supplies the portfolio fetch and a separately reviewed CI plan.

When `--coordinator-checkout` is also configured, a verified tracking
comparison reopens the private review ref for the worker base. The
listener compares its commit, parent and tree with the staged candidate and
the successor, and reports `coordinator_readback` with the hosted capture.
The review ref stays private. A changed ref holds coordinator readback.

Run the listener from a stable checkout. A change to the monitored Python
sources during a watch invalidates the process on its next check. It releases
ownership so a fresh process can load the new version. Earlier evidence is
retained. A new worker version may select new checks for the same SDK base.

## OzmaOS hosted inventory

For the Rust Core workflow at `68034c11`, check a complete GitHub run
capture separately from local lease checks. A successful `gh pr checks`
exit can omit a cancelled job. Use independently selected run coordinates:

```sh
gh run view "$RUN" -R ozmalabs/ozmaos --json attempt,conclusion,databaseId,event,headBranch,headSha,jobs,name,status,url,workflowDatabaseId > run.json
python -IB -m ozagia.integrations.ozma.os_ci "$REV" "$BRANCH" "$EVENT" "$RUN" "$ATTEMPT" < run.json
```

Use the complete current inventory after a partial rerun. A single attempt
containing only retried jobs cannot stand in for all 17 jobs. This checks
the nine StatusRead cases and aggregate, job counts and expected platform
and diagnostic skips. It reports cancelled jobs separately and grants no
approval. By default it checks job metadata only.

Add `--matrix CHECKOUT` with a trusted OzmaOS checkout at the stated commit
to fetch the actual development reports. Budget about 590 MB of downloads
and up to 4.5 GB of disposable disk. The reader requires all nine artifact
names exactly once, validates run and revision, checks sizes and SHA-256,
then runs the pinned strict validators from a temporary source projection.
Missing, duplicate, expired and changed evidence holds the comparison.
Incomplete-attempt diagnostics are excluded. Report validation does not
qualify a deployment or issue a lease.

For a listener already using `--ozmaos CHECKOUT`, add
`--os-ci BRANCH EVENT RUN ATTEMPT` to read the complete current job
inventory on an SDK event. It must match the locally checked OS revision.
An unavailable or cancelled run holds `os_ci` separately. This option
does not download the artifact matrix or start a retry.
When the checkout advances directly from the original supplement to the
caller-isolation revision, `proposal.readback` reopens the saved proposal
and its two parent records, verifies the dependency digests, and replays the
patch against the prior commit. It compares integrated bytes, test names,
the changed path and the Git tree. Without a unique saved proposal the
comparison is `null`; local verification still runs.

Under the shared heavy lock, run `python -IB -m
ozagia.integrations.ozma.local_sdk_workers PRIVATE_DIR STATE CAPTURE PLAN PIN`
using absolute paths. Use an empty mode-0700 directory outside watcher state
for the first run; reuse it on restart. The local mock registry assigns each
worker one role. Separate processes use SDK leases to project reviewed Git
paths, run the pinned role tests in a network-isolated Linux sandbox, then
compare the saved push capture. The Worklist records selections and parent
results. Reopening rechecks the inputs without repeating completed jobs.
STOP or PAUSE in either directory holds work. Inspect interrupted records
before retrying. The mock registry is only for local evidence; controller
labels are simulated. No portfolio acceptance, membership grant, production
identity, network access or SDK checkout write is required.

Append `--reverse-case` with a fresh private directory for the original
12-test SDK tree. The writer derives the reviewer-first case from the
existing author-first case. The reviewer runs the baseline and candidate,
then requires the new case to fail against a disposable negative control.
The final worker checks patch application and byte-identical rollback in
scratch space and leaves `sdk-review.patch` for supervised integration.
The normal read-only mode also recognizes the exact reviewed 13-test blob.
The candidate never inherits the base revision's CI result.

For later tracking revisions, `python -IB -m ozagia.core.sdk_role_retention STATE`
checks ancestry from the reviewed renewal merge and compares exact Git blob
IDs and modes for the role lease, ledger, lease tests, schema and specification.
The reader reopens the current v79 packet and loose tracking ref. It does not
execute the new SDK revision. Unchanged paths do not establish compatibility
of other files, passing CI or authority for a new revision.


### Checks on the private SDK candidate

When the handoff requests both media and OS checks, Ozagia also runs them
against the verified candidate in its private rehearsal. It checks the
candidate tree, the rollback ref and the completed consumer record before
starting. Media, controller delivery and edition, and OS checks must have
distinct journal records from their baseline counterparts. The storage-test
change must leave their observed outcomes identical. OS checks exercise the
pinned OS archive; this does not establish a native SDK link or host lease.
A standby must reuse those records. An occupied checkout holds that comparison.


### Prepare new work from a reviewed push

Use `--prepare-next --capture-dir DIR` with a fresh SDK checkout at the
reviewed push revision. The capture verifies the input revision only.
When combined with `--capture-merged`, the input push must have one parent.
Ozagia reads that parent from the SDK checkout and checks the reviewed PR
and push history before preparing any new work.
The listener checks the ranked publication and runs its bounded storage
strategy. A separate process checks the proposed test with an alternate
fault before the writer stages a private commit. Candidate comparisons,
rollback, standby replay and completed readback still apply. The result
is `review_required`; it has no SDK integration revision or candidate CI.
Use the retained coordinator ref for supervised review. Neither a capture
nor a replay approves publication. A private run needs its original
`--prepare-next` flag on completed readback.


After supervised publication, add `--reconcile-sdk MERGE_PLAN MERGE_PIN` to
the completed private readback. Keep the original input plan, pin and
`--completed-pin`. The second reviewed plan must match the actual successor
on the portfolio tracking ref. This additional step reads hosted evidence,
checks the sole changed path, parent, tree, private assessment and coordinator
ref, then rechecks the original file hashes. It returns a separate comparison
on stdout. The original `review_required` record remains intact. A held
comparison supplies no approval and never launches the writer again.


With `--prepare-next --follow-review DIRECTORY`, the supervisor reports the
private candidate and its completed pin and retains checkout ownership for
up to one hour without holding shared capacity. Use a separate trusted,
private coordinator directory. After supervised publication and independent
verification, the coordinator writes `CANDIDATE.plan.json` with the reviewed
push plan and atomically installs `CANDIDATE.review.json` containing exactly
`candidate` and `pin`. The listener consumes no commands or grants. It
rechecks the completed work and compares the successor, returning a second
JSON line. A restart with the same arguments and `--completed-pin` can
consume an already delivered review without invoking the writer. This is a
local, same-account delivery mechanism. It does not authenticate a separate
organization or confer approval.


When a supervised merge replays an older SDK delivery, pass `--sdk-history
CHECKOUT MANIFEST PIN` alongside `--sdk-integration`. The observer checks the
paired branch and push history, then matches the private comparison by base,
revision and tree. `sdk_history` is a separate result. If `--sdk-hosted` is
also requested and the portfolio tip has advanced, its hold remains visible.


For a fresh capture, `--initialize` reserves an existing empty 0700
`--review` directory. Supply its exact children `sdk`, `coordinator`,
`results`, `bundle`, `incoming` for `--sdk`, `--coordinator`, `--output`,
`--bundle`, `--capture-dir` respectively. Ozagia imports the pinned local
tracking revision with file transport and hooks disabled. It checks out the
single parent for comparison, or the reviewed revision for `--prepare-next`.
The coordinator has no remote. Partial setup stays reserved for inspection.
Omit `--initialize` for completed readback.


`--reviewed-history CHECKOUT MANIFEST PIN` replaces `--plan`, `--pin` and
`--capture-merged` for a fresh handoff with `--capture-dir`. It checks the
paired history and takes the final delivery only when it matches the local
portfolio tracking tip. The manifest supplies no commands. To replay a
completed run after tracking moves, use the original plan and its review
pin with `--completed-pin`; no new capture is required.


Use `--on-publication RUNTIME` with `--initialize` and `--reviewed-history`
to subscribe before the offline watcher finishes a drain. The one-shot
listener reserves the empty directory without occupying shared capacity.
It accepts a current idle publication for the exact runtime, checking the
watcher's exclusive lock, the paired queue and review, the tracking tip,
and the next wake deadline. The receipt is part of the retained wake.
STOP or PAUSE ends this wait. A completed readback omits `--on-publication`.
This is a local input trigger only; the pinned workload remains fixed.


For comparison work use `--operation-dir DIR` with `--on-publication` and a
separate private directory retained by the coordinator. Keep the exact
launch arguments and both directories for restart. Admission reserves the
runtime, history pin, Ozagia range, state and OS check before any work.
A second invocation with the same arguments rechecks a completed comparison
without a gateway credential, a hosted request or a writer. A different
work directory for the same reservation is refused. An interrupted request
without a completion record stays held, including after a lost response.
This same-account ledger is local to the configured directory.


For private work combine `--operation-dir` and `--prepare-next` with
`--follow-review` pointing to a third private sibling directory. The
completion record covers only the private comparison. It is installed
before announcing the candidate. If the supervisor stops during review,
repeat the identical command without the gateway credential. The supervisor
rechecks the private result and resumes waiting for the separate review;
it cannot repeat implementation. A returned `held` is still a hold. The
published successor is compared anew on each readback.


`--after-operation DIRECTORY OPERATION REQUEST_SHA256` gates a new private
workload on an independently selected comparison. Pin the SHA-256 of the
exact predecessor request file, including the paths. Use a separate
operation directory for the dependent. Ozagia waits up to one hour for the
completion record without holding shared capacity. It checks the predecessor
revision against the new base, verifies the completed work and reviewed SDK
input, and records the dependency in the wake report. The event carries no
commands or authority. Missing or changed proof stops admission. An already
completed private workload continues to use its recorded restart path.


`python -IB -m ozagia.integrations.ozma.sdk_history_check CHECKOUT MANIFEST PIN
--extend PROPOSED REVIEW_PIN BRANCH_CAPTURE DESTINATION --controls STATE`
verifies and stages the next paired delivery under a private parent. Run
under the host capacity lock. Supply the independently checked push plan
pin, original branch capture and merged `sdk_premerge` report. The command
checks the old and extended histories and publishes a new directory without
overwriting any destination. It never advances a Git ref or grants approval.


To relay a separately reviewed successor to a private supervisor, use the
same command with the **new** manifest and independently supplied digest,
`--controls STATE --deliver RESERVATION COMPLETED_PIN` in place of `--extend`.
The reservation contains `work`, `operations` and `inbox`. Pin the original
private comparison before publication. The relay compares the reviewed PR
head, parent and tree with that comparison, reopens live tracking and publishes
the plan followed by a create-only review notice. An identical restart can
finish a partial delivery or confirm an existing notice. Delivery supplies
technical evidence only. The recipient checks integration separately.


With `--deliver`, add `--await-history CAPACITY_LOCK` to subscribe before
another process atomically installs the independently pinned history. The
parent of the new directory must already exist and be private. This mode
acquires capacity internally after publication. It waits up to 30 minutes
for publication, then up to five minutes for capacity. Never wrap this
mode in an outer capacity lock.


For a durable comparison, `--native-follow GATEWAY_PACKET OUTPUT SDK` runs
additional isolated checks after the completion record is durable. Use a
private empty output sibling of the work and operation directories. Supply
the reviewed controller `review.patch` and `report.json`, and a separate
SDK checkout at the integrated revision. The gateway rehearsal reconstructs
five edits, checks ownership and callback reports and executes nine gateway
and eleven codec cases before restoring every file. It cannot sign a DCO.
The Linux provider check links the OzmaOS read-only provider against the
pinned SDK boot crate and builds a session fixture with the SDK Python
package. It grants no operational lease. Inspect `native` and its `provider`
separately: the comparison can succeed with a held dependent. A completed
restart reopens the private worklist without launching the SDK writer.


For an interrupted OS build with Cargo exit 101 and zero reported outcomes,
`python -IB -m ozagia.integrations.ozma.sdk_os CHECKOUT SDK GENERATED CONTROLS
REPORT SHA256 LOCK --os-ci BRANCH EVENT RUN ATTEMPT` checks the original
observation, SDK parent and start markers before one disposable replacement.
Use the original observer SDK checkout and its generated record directory.
Supply each original CI event separately. The command acquires capacity,
keeps a separate recovery journal beside the SDK checkout and prints the
reconciled report. Original evidence and all unrelated holds are retained.
A missing result after replacement requires inspection. A recorded test
failure is ineligible. No hosted workflow is retried.


`supervised_ref --recover-os` opts into the same bounded recovery after a
matched merge, local tests and vacant overview transfer. It retains the
original report in the dedicated observer directory, releases the initial
capacity slot and checks out no new SDK work. A subsequent replay compares
the original and replacement journals; a conflicting or incomplete source
stays held. Inspect `dependents.os_recovery` for both record identities.


`supervised_ref --native-records COMPLETED_PIN OUTPUT SDK` compares the
original native worklist with the merged tree. Use the same output and linked
SDK checkout supplied to `--native-follow`. This checks the parent and two
child selections, their start fences, the original runner sources and the
native results without executing the archived code. It requires a matched
overview transfer, pinned controller and OS checkouts and SDK integration.
The native result does not remove a hosted CI hold or confer publication rights.


`portfolio_handoff --stage-review DIR` uses a private empty sibling of the
operation and work directories. After completed comparison it verifies the
vacant transfer ledger, opens the repair bundle against the source history
and atomically stages `DIR/ozagia` with detached HEAD and no remotes. Source
HEAD remains unchanged. Replay checks the staged tree, clean checkout, parent,
ref and retained report. Unexpected files or a changed checkout hold staging.
Only the separate supervised coordinator can publish the candidate.


Supply `--media-patch SHA256` with `--native-follow` and again with
`--native-records` to include the five media test proposals from the
published portfolio. The private job checks ten proposal and verification
records, reproduces the reviewed index and compares 139 baseline tests with
148 patched tests. The resulting fourth record remains bound to the SDK
comparison. Missing contributor certification keeps publication held.


After supervised publication, `supervised_ci TEMPLATE TEMPLATE_PIN
--discover-staged CHECKOUT REPORT FIRST_PIN PR DESTINATION CONTROLS` reads
GitHub PR metadata and the workflow run for the staged commit. It checks the
pinned transfer report, detached checkout, source parent, tree, PR base and
unchanged workflow files. A single first attempt can produce a create-only
plan using the template job inventory. Review the proposed pin separately;
discovery neither evaluates job results nor authorizes integration.


`portfolio_handoff --detached-storage` checks the exported SDK commit after
standby replay and before announcing completion. It projects the pinned query,
reference and supplement modules, the model and two pinned RFC 8785 Python
sources into an offline sandbox. The 13 query and reference identifiers and
the supplement identifiers from the separate assessment must match exactly.
The completion digest covers the ordered inventory. Replay reopens it without
executing tests. For the catalog cursor addition the advisory packet includes
the item-catalog search guarantee. Publication and acceptance remain separate.


`portfolio_handoff --await-inventory` allows a durable listener to subscribe
before installation of the independently pinned `--reviewed-history` directory.
Use a private parent and install the complete directory by atomic rename.
The listener waits up to 30 minutes without occupying the heavy slot. It checks
scope controls, directory identities, tracking, the manifest digest and the
paired CI inventory before initializing either checkout. A proposed pin alone
cannot authorize this operation.


Add `--stage-suite DIR` alongside `--stage-review` to check the staged
repair from a new disposable clone. Supply an empty private sibling directory.
The check compares the selected and reported files, changed paths and every
test identifier to the pinned integration report. Its start marker precedes
execution; an interrupted run stays held. Replay checks saved results without
launching tests. Inspect `stage_suite.status` separately from native results
and the original SDK comparison. This self-check cannot grant approval.


`supervised_ref --portfolio-operation RESERVATION OPERATION REQUEST_PIN
COMPLETED_PIN` resolves the pinned overview, SDK branch and push history,
controller, OS push and native evidence from a completed staged comparison.
The caller supplies the independently reviewed PR plan, tests, dedicated
observer and dependent SDK checkout, plus any OS PR run. The request pin must
come from the trusted launch configuration. The request, completion and
staged head must agree. The observer checks their stability throughout the
run. A private proposal is ineligible. External publication remains separate.


`supervised_ref --suite-dir DIR` uses an empty private directory to retain
the reviewed plan digest, CI capture, merged tree, branch report pin and
verifier profile before running the merged suite. On identical restart the
observer verifies the stored results without executing the suite. A partial
start, changed inputs or extra files hold the check. Use this option with
`--verify-tests` in place of `--save-tests` or `--replay-tests`.


With `--portfolio-operation`, supply `--staged-tests-pin SHA256` in place of
`--verify-tests` to select a reviewed report from the operation's `suite`
directory. The observer reads the committed staging verifier as data, compares
the start marker, report and inventory with the original overview check, and
checks that the evidence stays unchanged while observing the merge. This mode
requires the standard `stage` and `suite` sibling directories.

### Catalog delivery and local maintenance

`python -IB -m ozagia.integrations.ozma.catalog_follow --help` lists the
inputs for one local run. Use a private empty operation directory, a fresh
SDK checkout at the reviewed #72 merge with the paired history objects,
the retained local candidate and its separately checked evidence digest.
Supply the exact Ozagia source revision and integration base. The history
directory may arrive by atomic rename after subscription. Its parent must
already exist. The listener releases heavy capacity while awaiting history.

The comparison verifies the candidate, local role transitions, branch and
main checks. The SDK listener runs its consumer, storage, media, controller,
OS and ranked reader checks. The audit checks the ordered journal and
parent records before overview maintenance. Its initial record digest is
computed locally and reused for readback. It carries no independent approval.
An incomplete SDK start requires inspection. Repeating the command with
identical inputs reopens completed evidence. The final staged checkout is
for separate review. This command does not publish or activate a runtime.
