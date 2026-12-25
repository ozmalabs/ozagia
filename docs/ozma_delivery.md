# Running the reviewed SDK delivery locally

This Linux workflow is scoped to the SDK storage series through #72, the
interaction replay in #73, console subjects in #74–75 and TypeScript
stream argument snapshots in #76–77. The first example uses #74.
It requires a current portfolio publication, a pinned source checkout and
separately reviewed CI inputs. It can build a private integration and check
the result. A coordinator still handles remote publication.

Use the Python environment belonging to the selected Ozagia checkout.
Create an empty, private reservation directory under the workspace. Set
`D` to the **absent** `delivery` child of that directory. The object source
must contain the merged SDK commit and each reviewed pull request head.
The incoming directory contains `proposed.json`, `premerge.json` and the
main run file named by the proposal. Use absolute paths throughout.

```sh
python -IB -m ozagia.integrations.ozma.delivery_checkout \
  --initialize "$OBJECTS" "$INCOMING" "$WATCHER_REVISION" \
  --folder "$D/operation" --sdk "$D/sdk" --history "$D/paired/history.json" \
  --history-pin "$HISTORY72_PIN" --candidate "$CANDIDATE72" --evidence-pin "$EVIDENCE72" \
  --extend-history "$HISTORY71" "$HISTORY71_PIN" "$PROPOSED72" "$PLAN72" "$BRANCH72" \
  --interaction "$CANDIDATE73" "$CAPTURES73" "$EVIDENCE73" "$BRANCH73" "$PLAN73" \
  --web-subject "$CANDIDATE74" "$D/captures" "$EVIDENCE74" "$BRANCH74" "$PLAN74" \
  --source "$OZAGIA" --revision "$SOURCE_REVISION" --base "$INTEGRATION_BASE" \
  --controls "$CONTROLS" --lock "$CAPACITY" --packages "$SCHEMA_PACKAGES" \
  --controller "$CONTROLLER" --system "$OS" --route "$ROUTE_MANIFEST" \
  --private-merge --gateway-packet "$GATEWAY_PACKET"
```

The source must be clean and include the reviewed changes relative to the
integration base. The current path expects a stale repository overview
with the two known failing checks. An already current overview needs no
repair and cannot provide a private repair merge. `--gateway-packet` adds
the private media and gateway rebuilds and the Linux provider comparison.
Contributor certification remains a separate prerequisite for publication.

The coordinator checks the watcher lock and current SDK tracking observation,
imports the exact local objects, and transfers directory ownership. The
successor launches a read-only GitHub check and a listener. The listener
checks the live ranking, prior receipts and dependent journal before testing
the overview repair. The private merge has two ordered parents and a single
local ref. The observer compares its result to the eventual hosted merge.

## Recovery and evidence

- Keep `STOP` and `PAUSE` in force until the responsible operator clears
  them. Preserve the reservation on errors. Inspect any start lacking its
  completed result before authorizing replacement work.
- Repeat the identical invocation after completion to check replay. The
  transfer receipt and completed suites should remain unchanged. A new
  directory represents a new execution. Never use one to recover uncertain
  publication effects.
- Check `owner-transfer.json`, `operation/intake.json`, `operation/audit.json`,
  `operation/maintenance/private/local.json` and each product's start,
  result and completion files. A comparison records no approval. Local
  role separation and directory exclusion establish process behavior on
  this host only. The worker shares the host account and home directory.
- `review_required` preserves the publication boundary. Verify the exact
  staged revision, CI plan, hosted readback and contributor requirements
  independently. The supervised observer requires `--products-pin` for
  workloads with gateway evidence.

## Reusing a reviewed SDK #75 request

`delivery_cycle` runs the private workload, starts a second checkout process
to verify replay and reconstructs the review packet. It requires a pinned
request with the storage, interaction, web subject and decoded snapshot
inputs. The `--pin` value is the canonical digest of that request. Verify
the template paths, project bindings and reviewed captures before use.
The command replaces the old source, base, output and current capture paths.
The new reservation must be private and empty. The object repository must
contain the SDK #75 merge and all sixteen proposal heads from #60 to #75.

```sh
python -IB -m ozagia.integrations.ozma.delivery_cycle \
  --template "$PREVIOUS/operation/request.json" --pin "$REQUEST_PIN" \
  --objects "$OBJECTS" --incoming "$INCOMING" --runtime "$WATCHER_REVISION" \
  --reservation "$RESERVATION" --revision "$SOURCE_REVISION" --base "$INTEGRATION_BASE"
```

This invocation can start before the watcher publishes the expected SDK
revision. It waits for the matching publication for up to an hour. The
successor releases the private directory after reconciling the work. The
incumbent reacquires it, checks successor exclusion, and records the return.
The review process checks that receipt against the product reports and
repair ledger. The completed cycle stores `first.json`, `restart.json` and
`cycle.json` inside `delivery`. Repeating the same command verifies the
retained inventory without creating workers. A partial delivery needs
inspection. A held result never triggers an automatic replacement.

After supervised submission, `delivery_observer` accepts the delivery
scope, plan and separate review and plan pins. It compares hosted CI in
a separate process, waits for a coordinator's merge result, replays the
merged suite and reports the local and governed results in `lanes.json`.
The supervised coordinator retains responsibility for remote writes.

## Ranked admission and hosted failures

Run `delivery_selection` with the `delivery_cycle` inputs above, replacing
`--reservation` with `--journal "$JOURNAL"`. Use one durable private journal
for the scope. Add `--proposal-branch dev/stream-subject-delivery` to prepare
a local submission. The SDK #76 request adds `stream_subject` to the #75
groups and retains the #75 capture directory in `decoded_snapshot`. Supply
all seventeen reviewed heads, the #76 merge and its TypeScript captures.
The snapshot version check is skipped on both non-tag builds.
For #77, preserve all five #76 inputs including the original capture path,
add `stream_query` with the same five fields, and supply all eighteen heads.
For #78, preserve `stream_query` and add `json_response` with the same
five fields. Use all nineteen heads, including the reviewed pre-squash
head. Each capture directory must have a distinct plan digest.
Before admission, the listener owns an empty `.waiting-<key>` directory.
If a read fails there, restart with the same journal and arguments. The
selector creates the delivery reservation only after a matching publication.

The selector records the ranked task and watcher publication in `start.json`
before checkout. The SDK and source revisions determine the journal key.
Repeat the original arguments, including the branch, to compare the completed
cycle and `submission.json`. If the selector stopped after writing `cycle.json`,
it verifies the completed cycle in replay-only mode before retaining the missing
result. A lost proposal can be reconstructed from a completed result. A held
receipt prevents recovery. Preserve incomplete reservations for inspection. Changing
the journal to bypass a held admission can duplicate work.

For a completed supervised run, `delivery_ci_event` accepts the same flags
as `delivery_observer`. It first checks the current PR, run attempt, jobs
and steps. A failed comparison writes `ci-hold.json` and exits with status 2.
Replay compares the retained run and jobs without another hosted read. A
passing comparison proceeds to the separate observer. Neither outcome grants
repair or publication authority. Preserve the failure before pushing any
repair because GitHub can update the PR association on an earlier run.
`--diagnose` optionally compares the failed test identities when both Python
versions fail the Test step. This Linux reader limits each job log to 16 MiB
and retains only the digest, test names and monitor startup indicator. A
missing or inconsistent log leaves the original hold in place. The report
cannot authorize a retry.

## Supervised integration

After a separate coordinator has submitted the reviewed head, run
`delivery_plan --folder "$JOURNAL/$KEY" --submission-pin "$SUBMISSION_PIN"`
with `--controls`, `--lock`, the earlier reviewed workflow `--template`
and `--template-pin`, `--number` for the new pull request and `--output`
for a private plan directory. Inspect `discovery.json` and `plan.json`.
Reopening a saved plan checks its binding without rediscovering a different
workflow. The plan does not attest to current hosted outcomes.

Run `delivery_ci_event` and a separate `delivery_readback --follow` process
with the same `--folder`, `--scope`, `--controls`, `--lock`, `--plan`,
`--plan-pin` and `--review-pin`. Here `--folder` is the private observer
directory with `observer`, `comparison`, `output` and `output/suite` children.
The `--scope` is the completed `work/delivery` directory. To start the CI
reader before completion, add `--await-completion` to `delivery_ci_event`.
The reader waits for an atomic `workflow-run.json` in the observer directory
and checks the repository, attempt, workflow, branch and revision. The event
is a wakeup only. Hosted reads supply the evidence. No webhook is installed.

The readback process separately fetches the checks and retains the comparison
in `comparison/review.json`. A coordinator can inspect that file before
issuing the supervised merge. Publish the actual successful GitHub response
atomically as `comparison/response.json`. The reader verifies the hosted
merge, exact parents, tree and CI capture before notifying the observer.
An uncertain write needs inspection; never resend it just to obtain a receipt.
The reader can restart with `--follow` and the saved response. It performs
no remote writes. Inspect `comparison/readback.json` and `lanes.json` for
the hosted result and the independent local reconciliation respectively.

## Separate local reader

`delivery_chain` can be armed after private comparison and before supervised
submission. Point `--notice` at the coordinator's per-submission file. Its
only fields are `url` (the GitHub pull request URL) and `head` (the exact
submitted commit). Supply the admission `--folder`, comparison directory
`--private`, earlier CI `--template` and `--template-pin`, `--submission-pin`,
`--controls`, `--lock` and private `--output`. The listener discovers the
workflow, creates the isolated observer and starts the reader group. A
separate coordinator still submits the PR and supplies the merge response.

### Optional SDK console comparison

With the shared capacity slot held, run `tests/test_console_wire.py` with
`OZAGIA_CONSOLE_WIRE_SDK` pointing at a local object repository containing
SDK #78 and `OZAGIA_CONSOLE_WIRE_CONTROLS` pointing at the controls directory.
Both paths must be absolute and canonical. This uses the local npm cache,
an offline TypeScript build and a temporary HTTP console backed by the
test Unix socket service. The transport adapter supplies the disposable
console's local credentials. The model workflow is simulated. The console
instance is reopened between identical submissions while the service stays
up. The test expects one turn, an exact replay, a scoped snapshot and a
terminal event. Without these inputs, the ordinary Python test exercises
the HTTP service directly and provides no cross-language evidence.

`delivery_pipeline` accepts the `delivery_launch` arguments plus
`--ci-template`, `--ci-pin`, `--notice` and `--hosted`. Use distinct private
directories for journal, comparison, hosted observation and the optional
`--wire-output`. The launch receipt alone covers only the private run.
When selecting the SDK #78 console check, wait for `wire.complete` and
verify its start binding and result digest before considering publication.
The reader requires the explicit SDK test property, six ordered HTTP
responses, two submissions and one service turn. A Python-only result,
skipped test or partial start cannot satisfy this comparison. A completed
replay reopens the receipt without submitting another disposable run.
The comparison is supplementary; it cannot grant acceptance or authority.

### Triggering a successor

`delivery_event` accepts the required pipeline arguments and two additional
paths: `--state` for the wakeup journal and `--event` for an absent
`wake.json` in a separate private directory. A second process runs
`delivery_trigger` with the same arguments plus `--previous` (the prior
comparison directory) and `--previous-submission` (its independently
checked digest). Both commands use the successor checkout. Its source
must already contain the verified predecessor merge. The trigger checks
the ordered parents, tree, SDK and predecessor receipts. It cannot select
another checkout, change the configured scope or grant permission.

An interrupted start without a complete private submission requires
inspection. Completed runs compare the retained result and reopen the
readers. Neither command pushes a branch, opens a PR or performs a merge.
`delivery_ready` separately reports the private or hosted comparison to
the supervising coordinator. For the hosted check, supply both the
`--notice` and `--hosted` paths. The reader waits for the observer before
watching its comparison directory.

For a source preflight failure, `delivery_pipeline --repair-output` accepts
only a single extra final newline on one new Python integration module.
It uses an empty private directory, separate local producer and checker
leases, three observable edits (apply, roll back, restore), and a syntax
tree comparison. It stops at `repair_review_required`. The source checkout
and remote refs remain unchanged. A corrected revision requires a new
reviewed input. Other diagnostics remain held.

For a new private workload, `delivery_launch` accepts the `delivery_selection`
arguments, requires `--proposal-branch`, and adds `--output` for a separate
private reader directory. It starts one admission, then runs the reader and
completed replay in separate processes with an empty credential environment.
The admission still needs access to the reviewed SDK workflow runs. Keep
the same journal and output paths on restart. A completed launch rechecks
all receipts; a partial admission remains held for inspection. A successful
`launch.json` is a request for review and cannot authorize publication.

Start `delivery_follow` in a separate process with a private empty output
directory and no GitHub credentials. It waits for a single scope's submission,
reopens the returned ownership and repair records, checks the staged tree,
and saves `comparison.json` outside the writer's journal. It holds no heavy
capacity while waiting. Reopening compares the existing receipt.
For an additional `delivery_selection` check, use `--replay-only` with the
original arguments. Both readers wait up to 120 seconds for exclusive use
of the completed admission before taking capacity. Missing receipts stop
replay. Normal admission still refuses a concurrent owner immediately.

```sh
python -IB -m ozagia.integrations.ozma.delivery_follow \
  --journal "$JOURNAL" --controls "$CONTROLS" --lock "$LOCK" --output "$PRIVATE" \
  --sdk "$SDK_REVISION" --revision "$SOURCE_REVISION" --base "$INTEGRATION_BASE" --branch "$BRANCH"
```

Once the CI plan is independently pinned and the observer directories exist,
the same reader can wait for `lanes.json` and `comparison/readback.json`.
Use the scoped admission folder under `$JOURNAL` for `$FOLDER`.

```sh
python -IB -m ozagia.integrations.ozma.delivery_close \
  --folder "$FOLDER" --private "$PRIVATE" --observer "$OBSERVER" --controls "$CONTROLS" \
  --lock "$LOCK" --submission-pin "$SUBMISSION_PIN" --plan-pin "$PLAN_PIN"
```

The reader verifies the saved test report and joins the two integration
identities, product comparisons and ownership return in `reconciled.json`.
It reads local evidence only. The hosted reader remains responsible for
checking GitHub. Partial, changed or conflicting receipts require inspection.

On Linux, `delivery_watch` takes the same arguments as `delivery_close`
and starts all three readers. Use it in place of separate launches of
`delivery_ci_event --await-completion --diagnose`, `delivery_readback --follow`
and `delivery_close`. Keep `plan.json` and `discovery.json` in the observer's
parent directory. Supply a workflow completion event and, after separate
review, the actual merge response as described above. Only the two hosted
readers inherit the GitHub environment by default. With `--watch-run` a
third GitHub reader watches only the specified run for up to 55 minutes,
checks the resulting run identity and publishes a minimal completion hint.
Use this option when a webhook is unavailable. The group performs no remote writes.

## Read-only outcome preview for D5 and D6

The local pilot uses `ozagia.integrations.ozma.effect_preview.preview` for one
existing UTF-8 file. The caller selects an `OutcomeStore` for a known project,
checks read access to that journal and target, and supplies a checkpoint that
raises when policy, ownership or controls change. Keep the result inside that
project: target names and receipt identifiers can disclose project details.

The journal supplies the intent revision, running attempt, lease generation,
revocations and effect records. The edit transaction supplies the exact byte
encoding, including a UTF-8 BOM. The preview returns hashes and identifiers,
omitting source text, proposed contents and backup paths. A torn journal,
changed inputs, linked file or active control invalidates the preview.

| Status | Operator interpretation |
| --- | --- |
| `new` | No receipt for the computed or supplied key. Check blockers, including stale base or lease. |
| `recorded` | The receipt, requested edit and current bytes agree. Do not repeat the edit. |
| `drift` | The applied receipt does not match current or proposed bytes. Inspect subsequent changes. |
| `conflict` | The key belongs to another target, attempt, base or action. Resolve the conflict. |
| `reconcile` | An intended or uncertain effect needs explicit readback before another decision. |
| `terminal_failure` | The recorded effect failed or was reconciled as failed. Preserve its receipt. |

Even an empty blocker list grants no capability. This preview does not check
the operational issuer or authorize commit, recovery or dispatch. It does
not append, reconcile or repair a journal. G2 remains pending. A production
implementation still needs a Rust projection, authenticated source and
policy bindings, and a writer that enforces a fresh fence at the target.
