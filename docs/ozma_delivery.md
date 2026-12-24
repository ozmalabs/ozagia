# Running the reviewed SDK delivery locally

This Linux workflow is scoped to the SDK storage series through #72, the
interaction replay in #73, and the console subject comparison in #74.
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
