# N4 · interactive inference inspection

`ozagia.native_inference.demo_controller(stack)` creates a temporary repository,
fixture receipt and SQLite assignment ledger. Closing the caller's `ExitStack`
removes them. `local_controller(root, project_id, socket)` uses the trusted
local operator registry and an existing agent service. Both expose `view()`,
`open(row_id)` and `back()`. Back restores focus to the parent entry and returns
`None` at the top. The original snapshot and service view functions remain available.

## Disposable walkthrough

1. Start with an automatic question. Revision 7 requires host-only routing, so
   the faster cloud deployment loses to `edge/code`. Toggle `evidence` to see
   reuse, then toggle it off. Cycle `task` through change and unavailable review
   to return to question. Toggle `revision` to reject a stale catalog and again
   to refresh. These actions use `resolve_shadow` and make zero model calls.
2. In `catalog`, open a deployment to simulate a mandatory pin. Remote,
   unpriced and unavailable deployments block with the resolver's reason.
   `automatic` clears the simulation override. Back returns to the same task.
3. In `settings`, `preview` displays the exact repository diff for
   `models.tasks.question`. `apply` reviews the diff and preimage through
   `intent_settings` and writes the typed setting. Routing rereads the disposable
   TOML, independently of user settings. `rollback` restores the prior bytes
   while the revision still matches. Rollback evidence lives in the controller.
   An external `OZAGIA_STATE_DIR` disables these writes to keep the lock local.
4. With the default unpinned question, open `budget` and select `reserve` once.
   The `LocalAssignmentOwner` driver reads a temporary text fixture and returns
   no acknowledgement. The 0.60 hold leaves 0.40 under a 1.00 cap and blocks
   another 0.60 candidate. `missing` preserves the hold. `recover` asks the
   owner to validate the simulated receipt from a separate file by assignment,
   task, principal, revision and spend. The actual becomes 0.20 and the route
    is eligible again. No read is replayed. Amounts are illustrative budget units.

## One confirmed loopback read

Run `.venv/bin/python -m ozagia.native_workspace --demo --section inference --terminal`
or omit `--terminal` for the native window. **Loopback inference read** follows
**Compare routing scenarios**. Start each sequence in a fresh demo:

* Normal reply: **Loopback inference read → Review loopback read → Confirm one
  loopback read** (`read → review → confirm`, terminal `10 → 5 → 4`). The answer
  is Atlas. The endpoint reports 9 input and 1 output tokens, settling 0.20
  fixture units at 0.02 per token and releasing the remaining 0.40.
* Lost reply: **Loopback inference read → Return reply** (changes to **Drop
  reply**) **→ Review loopback read → Confirm one loopback read → Check endpoint
  receipt** (`read → reply → review → confirm → lookup`, terminal `10 → 4 → 5 →
  4 → 3`). The endpoint saves its receipt and closes without an HTTP reply.
  The 0.60 hold blocks another candidate until receipt validation succeeds.
  Missing or mismatched evidence leaves the hold intact. Lookup never resends.

Only an automatic, current `edge/code` question with sufficient shared Atlas
budget and no reusable evidence can enter review. Cancel or Back discards it.
On confirmation `LocalAssignmentOwner.assign` routes the question and commits
the reservation before the driver opens a single-request `127.0.0.1` listener
on an ephemeral port. It sends one fixed `POST /v1/chat/completions` with a
four-token output limit and two-second client socket timeout. The transport
uses no provider settings, credentials, proxy or redirects. The answer and
token counts are synthetic. No model weights run. The driver leaves the charge
uncertain because the owner's direct completion path books the maximum. A
validated HTTP response triggers immediate `LocalAssignmentOwner.reconcile`
using the endpoint receipt; a lost response requires manual lookup. The ledger
and receipt survive controller recreation only within the temporary demo.

## Compare routing scenarios

Open `compare` on the disposable demo screen. The board shows two columns on
one page. A starts with the current task, effective pin and evidence. B changes
only the pin: it tries `cloud/fast` for an automatic route or removes an exact
pin. Activate **Task**, **Pin** or **Evidence** in either column to cycle that
input independently. Automatic here means no pin, including no repository pin.
Back returns focus to `compare`; reopening starts from the main demo again.

Both columns use the same host-only policy, catalog and ledger read. The route
shows the candidate or pin's maximum price in fixture units when known. A
blocked pin's price is illustrative. Exclusions test each deployment as an
exact pin, even when the automatic route can reuse evidence. For an eligible
automatic route, fallback reruns the simulation without the selected deployment.
An exact pin cannot silently switch. A stale revision suppresses both checks.
Try `B:pin` twice from the default comparison to see an unknown price, then
once more for automatic routing and `B:evidence` for reuse. The comparison
does not reserve funds, write settings, switch profiles or call a model.

## Disposable service drill

Open `service` in the demo. The controller creates an in-process `AgentService`
with two validated local profiles, no executable and no listener. A restricted
`RunBridge` transport passes protocol requests directly to `AgentService.handle`.
The health row reports service state. Capacity counts the single turn slot;
draining or busy means zero accepting. Provider quota and endpoint health are
unknown. The mesh totals aggregate fixture receipts and holds through the service.

1. `drain`, then `preview`. Inspect the current model, target and revision.
   `confirm` submits the reviewed plan with the original selection epoch. A
   stale binding fails closed. `cancel`, Back and `resume` discard the review.
2. While drained and idle, `restart` stops the instance and creates a fresh one
   at `primary`. Runtime profile switches are volatile. The demo controller
   remembers the last confirmed profile across this service restart only.
3. `drain`, `recover`, `confirm` reviews and restores `standby` against the new
   binding. `rollback`, `confirm` returns to `primary`. `resume` ends the drain.
4. `fallback` simulates an outage of the active model in a separate question
   snapshot. The shadow resolver rejects the remote pin under host-only policy
   and evaluates the alternate local candidate. The last five simulations stay
   in controller memory across service restarts. This history records no provider
   traffic. The exercise neither changes selection nor spends the Atlas budget.

## Local operator

`profiles` reads service state and listed profile revisions. `usage` checks
service protocol and workspace root before requesting principal-scoped mesh
totals. The controller rechecks the active registration and operator grants on
each service view. Missing or ambiguous registrations fail at construction;
failed service reads show an unavailable view. Only `status` and `mesh_usage`
are requested. There is no service launch, profile switch, drain, model call,
production settings write or production reconciliation. Mesh micro-USD totals
stay separate from the demo budget. Capacity, quota and fallback history are
outside these readbacks.

## Checks

```sh
.venv/bin/python -m pytest -q tests/test_native_inference*.py
.venv/bin/ruff check src/ozagia/native_inference*.py tests/test_native_inference*.py
```

The tests reopen settings and the uncertain ledger within the temporary
repository, exercise service restart and rollback, reject stale reviews and
check simulated fallback history. The socket integration uses `AgentService` and its request handler
with a fixture mesh usage source, including a second principal excluded from
the totals. No deployed service or live provider was contacted.
