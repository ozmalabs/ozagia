# Unattended project pilot

**Operator guide.** Inspect the project, approved work and remaining window before interpreting a record. A journal can outlive its runner. Pause stops new admissions and requests cancellation; verification may continue to its limit. Resume reopens admission and needs a new supervised run. Inspect the candidate and verification evidence separately. A successful task leaves local changes; publication is a separate decision. See [console](console.md) and [release status](roadmap.md).

## Native OzmaDelta

Every outcome journal append also projects the validated event into the bundled
OzmaDelta ledger in `outcomes/ozmadelta.sqlite3`. Each intent has its own causal
chain. Keep this private database and its SQLite side files under the same access
controls as the journal. The JSONL journal remains the recovery authority. If a
projection fails after commit, Ozagia logs a warning; `OutcomeStore.delta_head()`
and subsequent writes catch up from the journal. Never repeat a worker effect to
repair a projection. Project dispatch requires a successful synchronization.

Both serial and split runners require the approved project graph before claiming
work. Approval pins the intent revision, work definitions, policy and dependencies.
Older approvals acquire a binding on first use. Ozagia maps the intent to an
objective, tasks and milestone to pinned requests, and native verification records
to satisfaction evidence. The milestone requires all approved tasks. A modified
receipt or parked candidate blocks synchronization even after restart. Approval,
quota, pause, workspace and verification checks still apply.

With the controller stopped, inspect or rebuild the approved projection without
launching workers:

```sh
python -m ozagia.harness.project_runner delta --root ROOT --policy POLICY
```

The JSON includes the immutable baseline, attempt and result points, native states,
queued dependency-ready work, dependency schedule and workspace comparison. The
schedule uses phase limits in seconds. It describes prerequisites; readiness does
not grant a quota reservation or authorize execution. The command takes the same
exclusive controller lock as `run` and may write derived state.

`scripts/sync_ozmadelta.py /path/to/ozma-sdk --check` compares the offline binding
against the pinned Git revision. Refresh it by updating the revision and running
the same command without `--check`. Change the shared modules upstream.

## Incident recovery

`delta` includes an `incidents` map keyed by failed attempt ID. OzmaDelta
`Operations` records failures in `incidents.sqlite3` beside the outcomes
journal. Preserve this database and its sidecars across restarts: unlike
the project projection, it holds the original repair history. A fresh
failure is `violated`; observations older than 24 hours become `unknown`
and require review. Only a later independently verified completion under
the same policy clears that attempt's failure. The `verified` field on a
requeue describes the queue transition alone.

For an eligible reserved-exit failure the existing operator-approved split
policy authorizes one requeue. The SDK binds the plan to the failed attempt,
verifier artifact, task configuration and policy, checks an exclusive local
lease and reads back the queue state. The policy decision is recorded under
`reserved-exit-policy:<policy ID>`; it records no human review. The native
runner still owns quota reservation, worker admission and independent tests.
Serial failures and failures without qualifying evidence require operator
reconciliation. No worker or verifier output can authorize a retry.

For eligible split failures on a 40-character Git baseline, `notifications`
lists SDK failure points. `incidents.signed_failure` exports one point with
a caller-supplied signing key. The project field is the intent ID, the signal
is the work ID, and `head` identifies the base commit of the failed candidate.
The incident links to the verifier evidence for the actual candidate. The
runner does not provision keys or send messages to an external service.

### Delivery and independent replay

Run these one-shot commands from the trusted installation, using separate
operator-managed accounts and configuration files outside the target repo:

```sh
python -m ozagia.integrations.ozma.incident_exchange deliver /secure/sender.json
python -m ozagia.integrations.ozma.incident_exchange review /secure/reviewer.json
```

Both JSON files must be owned by the invoking account and protected from
group and other writes. Install the `cryptography` dependency. The sender
specifies `state` (runner outcomes directory), `point` (notification ID),
`signer`, `private_key` (path to 32 raw Ed25519 bytes, mode 0600), and
`inbox` (existing shared directory with setgid and reviewer group access).
Delivery publishes `<point>.json` atomically with mode 0440; identical retries
are harmless. Conflicting content fails. Delivery confirms publication only.

The receiver specifies `event` (file path), `public_key` (hex), `signer`,
`scope` (`attempt:<intent>:<revision>:<policy>:<work>:<attempt>`), `project`
(intent ID), `signal` (work ID), `root` (trusted Git mirror), `state` (private
0700 directory outside the mirror), `reviewer` (`uid:<numeric UID>`), `author`
(independently established author UID in the same format), `head` (full
descendant commit ID), and `criterion`. Pin identities and keys independently
of incoming messages. The criterion has string fields `id`, `dimension`,
`incident` (notification ID), `path`, `question`, `condition`, `bad` and
`good` (known regression and fix commits), plus positive integer `version`.
Use this criterion only for exact whole-file regressions. The receiver
compares the signed base and selected commit against those two Git blobs;
an unfamiliar file yields `hold`. Line 1 anchors the whole file. The SDK
replays the comparison and stores an observation in `reviews.sqlite3`.
It does not verify an uncommitted candidate, approve a change or start work.

An interrupted requeue blocks new claims. After confirming the old executor
has stopped, inspect `delta`, then read back the native state under the
controller lock:

```sh
python -m ozagia.harness.project_runner reconcile-requeue --root ROOT --policy POLICY --attempt ATTEMPT_ID
```

This records the observed state without repeating the operation. If work
remains failed, use the existing operator retry procedure after reconciling
the checkout. Preserve old baselines: the governed projection uses a new
`ozagia:governed:1:` namespace with pinned receipt contracts. When a previously
credited receipt fails revalidation, `delta_maintenance.monitor` opens a
corrective project (`@restore:<work ID>`) in the projection and the original
check still blocks dispatch. This check detects evidence drift; it does not
rerun tests periodically or automatically apply any restoration.

The coordinator first attempts deterministic tool recovery. A repeated
malformed call after a recovered read, repeated failed tools or a stalled
worker needing review produces a separate worker incident in the worker
directory. The worker JSON links to its observation. These observations
contain identifiers and a reason code, with no file data or prompts.

## Operation

`python -m ozagia.harness.project_runner` runs a bounded batch of pre-approved
tasks in an isolated checkout. It uses the native outcomes journal for project
links, dependency readiness, attempt generations, quota reservations, control
events and evidence. The policy file is an operator authorization input, not a
second task state store. A model report is not completion evidence.

1. Register a project and create a native intent, task dependencies, and a
   milestone whose prerequisites are all the approved tasks. Link their
   `details.milestone_id` to that milestone; each task needs a `description`.
2. Supply an owner-controlled JSON policy outside the checkout. It pins
   `root`, `intent`, `revision`, `baseline` (HEAD and binary diff SHA-256),
   `milestone`, and a `tasks` map keyed by native work ID. Each task supplies
   `paths`, `edit_seconds`, and `verify_seconds`. It also sets `max_attempts`,
   a native hard `window` using `runner-seconds`, and absolute `worker` and
   `verify` executables with their `worker_sha256` and `verify_sha256`.
   Give the runner its own owner-only `OZAGIA_STATE_DIR` outside the checkout.
3. Use `approve --root ROOT --policy POLICY`, then start `run --live` with
   `OZAGIA_EVAL_LIVE=1` under a user
   service manager. The worker executable must enforce local-only connectivity
   and workspace isolation; setting the Qwen model name is not a network
   boundary. The verifier gets the task ID as its only argument and should
   run read-only, without network access, with trusted acceptance checks
   outside the worker's writable checkout. Pin any transitive verifier inputs.
4. Use `pause --root ROOT --policy POLICY` to stop admission and request worker
   cancellation. A running verification remains bounded by its timeout, and
   a result observed while paused is not accepted. `resume` reopens admission;
   start a new `run` under the supervisor. Do not run an interactive editing
   service or edit the checkout while this runner owns it.

The runner advances automatically only after independently verified success.
It leaves successful candidates as uncommitted diffs and neither pushes nor
merges. A failed check stops dependent tasks and retains the candidate and
test artifact for inspection. After interruption, a new controller reconciles
its outstanding reservation and fails the unfinished attempt rather than
replaying a potentially applied edit. To retry, preserve or archive that diff,
restore the exact last verified candidate, then use `retry --work WORK_ID`
with the same root and policy. `--note` can supply a journaled operator
clarification without reopening admission or modifying the task scope. Retry
is bounded by the same attempt and quota
limits. Reservations charge the full bounded phase allowance, not estimated
model usage. This pilot does not grant remote access, publish changes, or
claim that passing the supplied verifier qualifies an entire project.

## Split inference and verification

### Intent and independent assurance

An optional task `assurance` object adds a condition on dependent claims and
the milestone. Policies without it keep their existing behavior. Example:

```json
{
  "why": "An interrupted change must not execute twice",
  "level": 2,
  "implementer": "engineering-worker-1",
  "delegation": "project-owner:engineering",
  "requirements": [
    {"id":"restart","why":"Preserve completed effects","capability":"restart-test","external":false}
  ]
}
```

The worker receives the purpose. The runner reconstructs candidate identity
from native verification, approved project definition, request, policy and
revision. Run `python -m ozagia.harness.project_runner assurance --root ROOT
--policy POLICY` to inspect summaries for completed tasks. Summaries omit raw
evidence and reviewer IDs. The host API `project_assurance.inspect` returns
the full graph. The CLI synchronizes
the existing local projection. Keep the output private. It never approves a
task. A fresh distinct reviewer meets I1; I2 requires adversarial review and
reproduction, including on the same model. I3–I5 add model and environment
separation, operational quorum and external accountability, respectively.

Set top-level `assurance_directory` to an absolute private host directory
outside the checkout. For each subject the trusted host supplies a private
`<subject>.json` with `subject`, `valid_from_ms`, `expires_ms`, and `facts`.
`facts` contains exactly `delegation_current`, `capabilities`, `observations`
and `reviews` as defined by the SDK `intent_assurance.evaluate` interface.
An embedded runner can instead set `runner.assurance_provider` to a trusted
read-only callback `(contract, subject) -> facts`. It must support repeated
reads. Never let the implementer, model, or repository supply these claims.
The host must authenticate identities, independence, evidence, delegation and
revocations and isolate its files from workers. Local file permissions alone
cannot establish who signed a review. Use atomic replacement and protect the
authority through execution. The runner rechecks facts during admission;
it does not continuously monitor the files while a worker is running.

Missing facts hold affected dependents. `project.runner.assurance` journal
events retain stable follow-up IDs, rationale and evidence hashes. Identical
decisions are not appended again. The host can use those events to route
verification or repair proposals, then supply fresh facts and resume the
controller. A proposal is never a command, grant, lease or completion receipt.
With `assurance_directory`, the optional top-level `assurance_wait_seconds`
sets a cumulative wait budget of 1–60 seconds per `run`. When assurance is
blocking progress, the controller watches the relevant host files and the
pause journal. A changed file requests another full admission pass. Even a
change arriving during the initial check is detected. Each wake consumes
at least 100 ms of budget. Timeout retains the hold. Without this option the
controller exits on a hold as before.
Native execution, independent verification, repair limits and pause checks
remain mandatory. A change to the policy changes the review subject.

The split controller waits for worker completion, journal changes and verifier
receipt publication between scheduling passes. Linux file notifications are
armed before rechecking receipt existence. A one-second maximum wait bounds
missed events and deadline checks; unsupported file watches fall back to a
200 ms timeout. Wake signals only request another pass. The existing admission,
pause, candidate and evidence checks still determine what that pass can do.

For a one-shot, model-free recovery pass, run
`reconcile-pending --root ROOT --policy POLICY` with the approved split policy.
It takes the exclusive controller lock and calls the split runner's pending
reconciliation; its JSON reports `status`, `paused`, `reconciled`,
`requires_review`, `still_running`, and `awaiting_dispatch`. It does not launch
models or verifiers, approve work, or require worker capabilities. Serial
policies are rejected. The command does not change the existing `run --live`
opt-in. A paused pass returns before inspecting jobs. Inspection does not
publish timeout receipts. Missing claims after dispatch and uncertain outcomes
remain open for review. Only successful terminal attempts with current native
verification evidence appear in `reconciled`. Inspect `status` in the JSON
before scheduling more work; a zero exit code means the pass returned a report.

Set both `inference_slots` and `verifier_slots` (1–8) in the approved
policy to enable split scheduling. Set the inference limit to the local
backend capacity reserved for this runner; the policy does not allocate slots
on the model server or change its context limit. Inference has its existing bounded time
limit; verification may run for up to 3600 seconds. A parked candidate uses
no inference slot. More approved work can run while candidates queue for
verification; parked candidates remain bounded by the approved task list and
native quota. An operator pause
stops new admissions and defers accepting outstanding verifier receipts;
already launched independent verifiers may finish.

Candidate worktrees live under the owner-owned outcomes state directory.
They start at the clean approved base plus the verified transitive prerequisites
of the task, not unrelated candidates. The worker launcher must isolate the
candidate passed as its working directory and must not expose other worktrees
or state. With multiple inference slots, give each worker its own writable
home and cache as well, so concurrent workers do not share session databases.
The verifier must mount that candidate read-only. The native
journal records the pinned delta, raw checkout hash, verifier dispatch (keyed
by the attempt ID), a waiting work transition, and independent evidence.
The evidence separates model-turn wall time, inference-slot occupancy
(including checkout preparation and sealing), verifier queue wait, verifier
runtime, and elapsed time from first dispatch through the verifier receipt
(including any retry). A verifier is not a model turn.

The detached supervisor checks the executable digest from the durable launch
claim before running it. A missing claim after a recorded dispatch, executable
drift, or a missing or invalid terminal receipt cannot produce a pass.

Restart the controller under the same policy and state directory to reattach.
Do not remove job claims or artifacts. Unparked interrupted inference fails
closed; a launched verifier is not replayed. Deploy the controller so killing
it does not kill the independent verifier supervisor (e.g. restart only its
main process, not its full service control group); if a process does not
survive, no result is inferred. Keep candidate worktrees and patches for
operator review. To authorize one automatic diagnosis-and-repair attempt per
task, set `repair_exit_code` (a reserved code from 10–63) in the approved split
policy and set `max_attempts` to at least 2. The operator verifier must use
that code only for a definite candidate defect, with a diagnostic explaining
the failed check, and different codes for setup errors, crashes and timeouts.
The runner requeues only a receipt with that code and intact candidate and log
pins. The repair starts in a fresh candidate with the verified prerequisites
and receives the failed delta and verification log as context. It must pass
verification before any dependent can start. Missing or ambiguous receipts,
interrupted edits, and a second failure are not retried automatically.
For class-level repair, add a `repair_contract` to a task in the approved split
policy. For example:

```json
{
  "class": "optional-field-validation",
  "rule": "An absent outcome is allowed; a supplied outcome must be completed.",
  "cases": [
    {"id": "absent", "input": "No outcome key", "expected": "Accept"},
    {"id": "null", "input": "Outcome key with null value", "expected": "Raise ValueError"},
    {"id": "valid", "input": "Outcome is completed", "expected": "Accept"},
    {"id": "invalid", "input": "Outcome is any other value", "expected": "Raise ValueError"}
  ]
}
```

The contract is included before the first edit and again during repair. The
verifier should exercise the rule across representative accepted and rejected
cases, not just the example that originally failed. To trigger automatic repair
for a task with a contract, use the reserved candidate-failure exit code and
emit one or more lines such as
`OZAGIA_CHECK_FAILURE {"case":"absent","actual":"Raised ValueError"}`.
Case IDs must match the contract. The observation is data only; expected
behavior comes from the approved policy. The runner stops a repair that
reproduces an already failed checkout instead of running verification again.

Completing a milestone verifies its individual candidates,
not their untested integration or publication.

When the split runner stops without eligible work, its journal status lists
unfinished task IDs alongside unmet prerequisites, exhausted attempt budgets,
or their recorded state. This status does not authorize retries.

### Bigville restart exercise (2026-12-09)

The live pilot used one inference slot and one verifier slot. A validated
completion outcomes; independent B validated source names; C validated
completion turns and depended on A. Only the pinned local Qwen endpoint
handled model requests. The operator held A's pytest session open after its
first test to make the restart reproducible. B started inference 966 ms after
A's verifier started, parked its candidate, and did not start verification
while A held the verifier slot. The controller was killed with `SIGKILL`.
The replacement observed the same running verifier, the same two generation-1
attempts, and no C attempt. C was admitted 210 ms after A's pass was recorded.

| Task / generation | Model turn | Inference slot | Verifier queue | Verifier | Attempt elapsed | Result |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| A / 1 | 7.989 s | 9.144 s | 0.180 s | 16.096 s | 25.420 s | Pass |
| B / 1 | 11.689 s | 13.351 s | 3.038 s | 0.255 s | 16.644 s | Fail: embedded newline accepted |
| C / 1 | 9.271 s | 11.023 s | 0.314 s | 3.244 s | 14.582 s | Pass |
| B / 2 | 7.515 s | 8.863 s | 0.399 s | 3.229 s | 12.491 s | Pass after explicit retry |

A, C, and the retried B each passed 102 focused Bigville tests and their
operator acceptance cases. B took 56.191 s from first dispatch to its passing
receipt, including the explicit retry. There was one verifier launch per
generation (including exactly one for A), no replay after the restart, and
the native milestone completed. Candidate bytes, delta hashes, and log hashes
were checked against the journal. The pre-existing pilot patch and Bigville
`main` were unchanged. Local artifacts:
`/tmp/opencode/bigville-split.ZaU55C/verified-timeline.json`,
`verified-native-project.json`, `at-kill.json`, and `after-restart.json` in the
same directory. The candidate worktrees remain uncommitted.

The restart check is also reproducible without a model or Bigville:
`python -m pytest -q tests/test_split_project_runner.py::test_native_split_recovery_across_controller_sigkill`.
It uses the real detached verifier and native journal, kills the controller
process after both candidates park, then checks that each edit and verifier
ran exactly once and that the dependent started only after the first receipt
was accepted. The live artifact directory also contains `SHA256SUMS.txt` for
checking the saved timeline, journal export, restart snapshots, relay trace,
and Ozagia test output.

For changes to the scheduler, run the split runner, detached verifier, and
legacy runner tests together. The split tests exercise a full verifier queue
with inference still dispatching, independently sized pools, operator pause,
candidate drift, claim loss, and controller restart. The detached verifier
tests exercise concurrent launches, a lost launch, invalid receipts, a changed
executable, and process-group teardown at the deadline.

### Final replay with executable pinning

A fresh one-slot/one-slot live run on the current implementation completed
all three tasks in generation 1, without a retry. B began inference 1.814 s
after A's verifier started and parked before the controller was killed. C
was absent from both restart snapshots and started 0.395 s after A's pass
was recorded. There were exactly three verifier launches and 21 successful
requests to the pinned local Qwen model. Each candidate passed 102 focused
tests plus its operator acceptance checks. The evidence checker also matched
each verifier executable claim to the approved digest.

| Task | Model turn | Inference slot | Verifier queue | Verifier | Task elapsed |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 52.168 s | 54.477 s | 0.417 s | 38.255 s | 93.150 s |
| B | 28.947 s | 31.913 s | 6.992 s | 8.393 s | 47.298 s |
| C | 29.169 s | 46.367 s | 0.551 s | 7.932 s | 54.850 s |

The final artifacts are under `/tmp/opencode/bigville-split-final.J3gN0P/`.
See the [qualification record](results/2026-12-09_split_scheduler_qualification.md)
for the restart event sequence, attempt IDs, and candidate hashes.
`check.py` rebuilds `verified-timeline.json` from the native journal and launch
artifacts; `sha256sum -c SHA256SUMS.txt` checks the saved evidence. This run
also passed 103 targeted Ozagia tests and Ruff on the changed Python files.
