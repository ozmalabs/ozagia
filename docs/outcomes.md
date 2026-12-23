# Durable outcome journal

Use `from ozagia.core.outcomes import OutcomeStore` for the public projection
interface. The internal `ozagia.core.outcomes.store` module retains the
original bootstrap writer and does not provide the projection method.
`OutcomeStore.delta_head(intent_id)` projects the validated journal into a
private `ozmadelta.sqlite3` under the journal lock. The supervised branch
uses the same point identities as Ozagia main `554b3aea` with its existing
SDK ledger. This explicit call rebuilds the derived index from all records;
it is intended for qualification boundaries, not per-step scheduling.
It refuses a torn journal. If SDK `tools/qualify_program.py` completed the
outcome before a projection failure, inspect the existing evidence and call
`delta_head('qualification')` on that store without executing the cases again.
The head identifies local history. It does not confer acceptance or dispatch.

For a closed, private SDK qualification directory, call
`ozagia.core.sdk_qualification.reconcile(directory, expected, pin=pin)`
with the absolute directory and a separately retained digest of `expected`.
Pin `app`, `revision`, `initial` and `cases` before execution. This reader
checks the journal's exact scenario and attempt sequence, case digests,
evidence references, receipt versions, commands, actor and before/after
states, and final state for each item. It requires full retained history
for single-item transitions or two-item transfer cases. For transfers also
pin `balances` (initial values and bounds) and `adjust` (per-command deltas).
The reader checks conservation, both item histories, final balances and
the absence of extra receipts after rejection. A successful batch produces
two receipts. The rejection reason is a declared expectation; the journal
does not retain the owner's error. Compacted histories need separate
verification. The result covers the supplied cases only; it does
not prove the generator is exhaustive or authenticate the fixture actor.

Status: Stage 1 complete for the local slice (S1-A store, S1-B
effects/validation/gates, S1-C view/CLI, S1-D integration). This documents the
library contract and the disposable-Git exit proof of
`ozagia.core.outcomes`. It is not the product specification; the governing
documents remain [`intent_to_outcomes_spec.md`](intent_to_outcomes_spec.md)
and the [Stage 1 plan](plans/2026-11-27_intent_to_outcomes_stage1.md).

The journal is the canonical, durable record of intent revisions, work,
attempts, gates, decisions, effect receipts, evidence references, outcomes and
events for the Stage 1 slice. It is deliberately separate from:

- `core/memory.py` / `graph.json`, which is a rebuildable code index;
- `core/session.py`, which is a presentation receipt graph;
- `core/evidence_store.py`, which owns goal/run/test evidence;
- `core/goals.py`, which owns criterion evaluation.

The journal itself never runs a task, edits a file, evaluates a gate or calls a
model. Effects go through `EffectAdapter` and `ozagia.edit.txn`; the only
target write is the requested one, and all other durable files stay under the
state directory.

## Tracking ongoing work

`ozagia outcomes show INTENT` reports current-revision work counts, including
which queued items have satisfied dependencies. This is not a worker
reservation. The headline prefers running work to queued work.
`ozagia outcomes return-to-work INTENT --after CURSOR` shows what changed
since a checkpoint, which attempts are still active, and recorded failures or
uncertainty. Current journal evidence can include logs and reported results;
inspect its source and method before treating it as independent verification.

## Location

`OutcomeStore(root)` uses `config.state_path(root, "outcomes")` by default, so
the store is `<state>/outcomes/` (`<root>/.ozagia/outcomes/` unless
`OZAGIA_STATE_DIR` or an explicit `state_dir=` overrides it).

```
<state>/outcomes/
  journal.jsonl   append-only canonical JSON lines
  .lock           fcntl lock shared by writers
```

`OutcomeStore(root, state_dir=...)` accepts an explicit directory. Reads do not
create the directory; the first successful append or `recover()` does.

## Journal envelope

Every line is the canonical JSON form of one record. The envelope schema is
`ozagia.outcomes.record.v1`:

| Field | Meaning |
| --- | --- |
| `schema` | `ozagia.outcomes.record.v1` |
| `seq` | Contiguous sequence starting at 1 |
| `record_id` | Deterministic `or-<seq>-<hash-prefix>` |
| `event` | Typed event, for example `intent.revised` |
| `intent_id` | Stable intent identity |
| `actor` | Bounded actor label |
| `timestamp` | Integer Unix milliseconds |
| `correlation_id` | Optional caller correlation reference |
| `causation_id` | Optional causal record reference |
| `payload` | Typed payload; includes its own `schema` and a `request_hash` |
| `idempotency_key` | Explicit caller key, or an `auto-` content key |
| `prev_hash` | Previous record's `record_hash`; `null` at sequence 1 |
| `record_hash` | SHA-256 of every field except `record_hash` |

`record_hash` uses `core.contracts.content_hash`, which hashes
`core.contracts.canonical_json`. The chain binds sequence, payload, actor,
timestamp, correlation/causation and the idempotency key. Replay rejects a
non-canonical line, a malformed interior line, a record-hash mismatch, a
sequence gap or a broken `prev_hash`. A line that is not terminated by `\n` is
a torn tail; it is reported but never served.

## Operations

The class is the primary API. Module-level functions with the same names except
`inspect_intent` construct a default store and delegate.

| Operation | Result |
| --- | --- |
| `submit_intent(requested_outcome, ...)` | Intent in `accepted`, revision 1 |
| `revise_intent(intent_id, requested_outcome, ...)` | New immutable revision; queued work staled |
| `add_work(intent_id, title, ...)` | `WorkItem` bound to the current revision |
| `queue_attempt(intent_id, work_id, ...)` | Attempt in `queued` |
| `start_attempt(intent_id, work_id, ...)` | Attempt in `running`; a newly created attempt starts in one record |
| `finish_attempt(intent_id, attempt_id, outcome, ...)` | Attempt in `terminal`; work follows |
| `transition_intent(intent_id, state, ...)` | Explicit intent transition |
| `transition_work(intent_id, work_id, state, ...)` | Explicit work transition |
| `cancel_intent(intent_id, ...)` | Intent in `cancelled` |
| `mark_queued_work_stale(intent_id, ...)` | Appends `work.stale`; never deletes |
| `append_event(intent_id, event_type, payload, ...)` | Generic event with a cursor |
| `record_gate(...)`, `record_decision(...)` | Gate and exact decision records (`gates.py`) |
| `record_evidence(...)` | Validation evidence reference (`validation.py`) |
| `record_effect(...)` | Effect receipt (`effects.py`) |
| `record_outcome(...)` | Outcome record (`gates.py`) |
| `follow(after_seq, intent_id=None, limit=...)` | Ordered, bounded cursor page |
| `inspect(intent_id, events_limit=...)` | Materialized intent, revisions, work, attempts, recent events and typed records |
| `list_active(limit=...)` | Bounded, deterministic active-intent rows |
| `recover()` | Truncate a torn tail and validate the complete journal |
| `materialize()` | Return the validated `OutcomeState` |

`follow` is exclusive of `after_seq`. It returns `records`, `cursor` /
`next_cursor`, `more`, `truncated` (limit cut), `gap` (a missing leading prefix,
when discovered), `tail_truncated` and `torn_bytes`. A malformed interior is
not a gap: it fails closed.

`inspect` returns the current intent summary, every immutable revision, work,
attempts, the most recent `events` (bounded by `events_limit`), `event_count`,
`events_truncated`, and the gate/decision/evidence/effect/outcome records.
`outcome` is the latest outcome bound to the current revision;
`latest_outcome` is the latest record for any revision.

`list_active` includes `accepted`, `running` and `waiting_decision` intents,
ordered by `last_seq` descending then `intent_id`, and reports `count`,
`total` and `truncated`.

## Lifecycle

### Intent

Allowed states:

```
accepted -> running | waiting_decision | satisfied | partial | failed | cancelled
running -> waiting_decision | satisfied | partial | failed | cancelled
waiting_decision -> running | satisfied | partial | failed | cancelled
satisfied | partial | failed | cancelled -> (terminal)
```

`start_attempt` moves `accepted` to `running`. `waiting_decision`, terminal
states and cancellation are explicit. A `satisfied` transition is refused unless
the store holds:

1. an `Outcome` for the **current** revision with status `satisfied` and at
   least one evidence reference; and
2. the outcome's `decision_ref` resolves to an `approved` `Decision` for the
   same intent and revision.

`record_outcome`, `record_gate` and `record_decision` write these records;
`finalize_outcome` records the outcome and then calls
`transition_intent(..., "satisfied", outcome_ref=...)`. The decision must be
recorded before the outcome that references it, because a decision reference is
an immutable journal record id. Gate binding, base/action drift checks and
evidence freshness are implemented by `gates.py` and `validation.py`.

### Revisions and steering

Submitting creates revision 1. Every `revise_intent` appends a new immutable
revision with:

- contiguous `revision`;
- `parent` = the previous revision hash;
- `revision_hash` = canonical hash of the requested outcome, criteria, context
  references, optional project, interpretation, principal, conversation, parent
  and reason;
- a new `request_hash` for idempotency.

Prior revision records are never rewritten. `revise_intent` marks every
`queued` WorkItem at an older revision as `stale` by appending a `work.stale`
record with a reason and the new revision reference. Running work and attempts
keep their original revision for audit; they are not deleted or silently
retargeted. `mark_queued_work_stale` exposes the same append-only helper
directly. A revision change does not by itself cancel a running attempt;
Stage 1 leaves it for the caller to finish or cancel.

### Work

States: `queued`, `running`, `waiting`, `completed`, `failed`, `cancelled`,
`stale`, `skipped` (`stale` and `skipped` are terminal for the item). A new
WorkItem must bind the current intent revision. Attempt outcomes map work as
follows: `succeeded -> completed`,
`failed -> failed`, `cancelled -> cancelled`, `uncertain -> waiting`. Only
queued work is staled by steering; stale work cannot accept an attempt.

Local operators can add work and persist a complete typed work graph through
the `ozagia outcomes` CLI. Work creation and graph persistence use the same
canonical journal as the library API:

```sh
ozagia outcomes work-add --intent INTENT --title 'Review implementation' \
  --work-id review --root REPO --json
ozagia outcomes work-add --intent INTENT --title 'Verify change' \
  --work-id verify --depends-on review --root REPO --json
```

`workflow-set` reads a JSON object keyed by every work ID in the current
revision and a JSON array of typed edges. For example, `nodes.json` can map
`review` to a `task` node and `verify` to a `verification` node with a
`verification_profile_ref`; `edges.json` can contain a `depends_on` edge from
`review` to `verify`:

```sh
ozagia outcomes workflow-set --intent INTENT \
  --nodes-file nodes.json --edges-file edges.json --root REPO --json
```

The command accepts local files up to 64 KiB each, validates their top-level
JSON types, and delegates graph validation and recording to `OutcomeStore`.
All current-revision work items must be included. The graph is immutable for
that intent revision; revise the intent before replacing it. This command
records structure only. Branch choices use three separate local commands:

```sh
ozagia outcomes workflow-branch-gate --intent INTENT --branch review \
  --outcome approve --gate-id review-approval --root REPO --json
ozagia outcomes decision-record --intent INTENT --gate-id review-approval \
  --decision approved --root REPO --json
ozagia outcomes workflow-branch-select --intent INTENT --branch review \
  --outcome approve --decision-ref DECISION_RECORD_ID --root REPO --json
```

The first command validates the branch and declared outcome before appending a
required gate bound to that exact current-revision choice. The second command
records an explicit approval or rejection after displaying the gate target and
action digest. It requires an interactive terminal and the exact phrase
`APPROVE review-approval` or `REJECT review-approval`; piped and MCP calls are
refused. The decision records a local OS-UID actor identifier for
traceability; this does not establish organization policy. The third requires the decision
record reference and delegates selection to `OutcomeStore`, which verifies
that the approval matches the current gate before deriving selected and
skipped children. These are deliberately separate steps; gate creation never
approves itself. This local terminal confirmation is a human-presence check,
not organization authorization or a policy engine. This path records a selection and
skips children only after all controlling branches resolve without selecting
them; it does not implement a remote approval service or prove the operator's
identity.

### Consultation responses and resolution

Consultation responses can be entered locally with a validated policy snapshot:

```sh
ozagia outcomes consultation-respond --intent INTENT --work-id REVIEW \
  --policy-file policy.json --response-id RESPONSE_ID \
  --outcome accept --observed-at-ms 1760000000000 \
  --root REPO --json
```

The CLI requires an interactive terminal and an exact confirmation phrase; it
derives the respondent reference from the local OS UID, so callers cannot
submit multiple labels to satisfy the threshold. A policy can restrict
responses to named local accounts by setting `allowed_respondents`, for example
`["local-tty-uid:1001"]`; the matching consultation workflow node must pin the
same list in `consultation_approvers`. The CLI refuses an unlisted local UID
before prompting, and the journal rejects policy lists that differ from the
workflow node. This is local account binding, not organization authentication.
For example, the persisted consultation node can contain
`"consultation_approvers": ["local-tty-uid:1001"]`, and the response policy
snapshot must contain the same `allowed_respondents` list.
Responses are advisory and immutable; the required response threshold enables
a separate operator-selected outcome gate. Request it with
`consultation-gate`, inspect the bounded response summary and selected outcome
shown by `decision-record`, then resolve with `consultation-resolve` using the
approved decision reference. The gate binds the current intent revision,
policy digest and full response-set digest. Disagreement requires an explicit
outcome choice. A resolution completes the consultation node and releases its
dependents. New responses are refused after resolution.

The manual adapter refuses consultation response submission because it cannot
authenticate a local UID. MCP can request a consultation gate and resolve an
independently approved decision, but has no response-submission or approval
tool. Organization identity and centrally trusted policy resolution remain
future work.

### Attempts

`Attempt.state` is exactly `queued`, `running` or `terminal`. Terminal attempts
carry one `outcome`: `succeeded`, `failed`, `cancelled` or `uncertain`. Records
carry `worker_ref`, `assignment_ref`, `baseline_ref`, `lease_generation` and
`lease_ref`.

- `queue_attempt` requires a claimable work item at the current revision.
- `start_attempt` requires a queued attempt or creates one in the same journal
  record (`previous_state: null`); the intent must be `accepted`/`running` and
  no other attempt may be running for the work item.
- `finish_attempt` requires a running attempt. Passing a `lease_generation`
  different from the running attempt's generation raises
  `OutcomeStaleError`; the payload always records the generation that finished.
  A completed effect is not implied by an attempt: effects and evidence are
  recorded separately.

The CLI, manual adapter and MCP expose attempt lifecycle paths using the same
store methods. All three require existing same-intent, current-revision
evidence before recording a `succeeded` attempt; the store checks this
atomically. CLI operator evidence requires an interactive terminal and an
exact confirmation bound to a digest of the full claim; the journal records
the local OS UID for traceability, not organization identity. The manual
adapter refuses evidence claims because it cannot authenticate their source.
Other integrations must establish provenance before calling the internal
store writer; actor labels alone do not authenticate a claim. MCP rejects
caller-asserted evidence, but it can invoke
`outcomes_validate_python_effect` for an applied current-revision effect. That
tool runs only Ozagia's fixed diff and Python syntax checks and records their
result through the evidence store and canonical outcomes journal. It does not
execute caller-selected tests or approve a gate.

## Effects and reconciliation

`EffectAdapter(store).apply(EffectRequest(...))` is the Stage 1 write path for
one target file. It calls `ozagia.edit.txn` (`read_source`, `write_source`), so
the base-hash check, backup and atomic replace are the edit transaction's, not
a text patch. A request names the intent, a running attempt, one target inside
the root, the expected base SHA-256, the exact new text, an optional effect key,
lease generation and pilot grant epoch. The action digest covers the target,
expected base and new-text hash.

The CLI exposes this path as `ozagia outcomes effect-local`. It requires an
explicit intent, running attempt, workspace-relative target, expected base
digest and exact replacement-text file. `ozagia outcomes effect` remains the
optional host-capability path for interoperability; native Ozagia operation
does not require a Dev Manager host.

An effect is an append-only sequence under one derived `effect_key`:

| State | Meaning |
| --- | --- |
| `intended` | Written before the target is read or touched |
| `applied` | Transaction returned; target digest equals the intended digest |
| `failed` | Refused before replace (stale base, unreadable target, encode/write refusal) |
| `uncertain` | The replace may have happened; explicit reconciliation is required |
| `reconciled` | Operator resolution of an `intended`/`uncertain` effect as `applied` or `failed` |

A stale base is refused before writing and records `intended` + `failed` with
the observed base. Retrying an applied or failed effect with the same key
returns the stored result (`duplicate: true`) without writing again. An
`intended` or `uncertain` effect is never retried: `apply` raises
`EffectUncertainError`; `reconcile(..., "applied"|"failed")` appends the
resolution and never rewrites the target. `ozagia outcomes reconcile` exposes
this operator decision; an `applied` resolution requires the explicit new
target digest and verifies the current file matches it. Reconciliation remains
available after revocation.

The pilot grant is a `grant.revoked` event with an epoch. An effect whose
`grant_epoch` is at or below a covering revocation is refused before an
`intended` record; a later epoch is not covered. This is not the Stage 2 ACL.

## Validation evidence

`validate_effect(store, effect)` is deterministic and local. It runs
`git --no-pager diff --check -- <target>`, parses the target with Python's
`ast`, and hashes the target; the evidence is `current` only if that digest
equals the effect's intended new digest.

The durable record is written to the existing evidence store
(`ozagia.core.evidence_store`) with kind `validation` first, then an
`EvidenceReference` is appended to the outcome journal. The evidence record
carries source `ozagia.outcomes.validation`, command and exit code, target,
method, coverage, checks, artifact digest, expected/observed base and the
evidence-store reference. `read_validation_record(root, record_id)` and
`validation_record_for_ref(root, ref)` resolve it.

A failed validation is recorded but cannot become gate evidence. A worker or
task success response is never validation evidence. Stage 1 coverage is
whitespace (`git diff --check`) plus syntax; it is not a sandbox and does not
run the target's tests.

The MCP `outcomes_validate_python_effect` tool resolves the effect key from the
canonical journal, refuses missing, unapplied or stale-revision effects, and
uses the same fixed checks without a caller-supplied command. It requires an
idempotency key; the validator takes observation time from the Ozagia process
clock and recovers the stored time on an exact retry. A stale target or target
changed while checks run is recorded as failed/stale evidence and cannot
support a successful attempt.

## Gates and decisions

`create_gate(...)` binds the current intent revision, action digest, target,
expected base, policy version and evidence refs. A required gate needs all of
those plus at least one resolvable, current, passed validation record whose
artifact digest matches the target. It can hold the intent in
`waiting_decision`. `pending_gate` returns the newest current-revision pending
gate; `gate_status` derives `pending`, `approved`, `rejected`, `expired` or
`stale` from the journal and current target.

A gate becomes stale when the intent is revised, the target digest no longer
matches the validated artifact, evidence is missing or not current, the
decision fields do not match the gate, or the gate expires before a decision.
`decide_gate` / `approve_gate` / `reject_gate` require exact
revision/action/target/base/policy/evidence binding; approval re-checks the
validation evidence. A repeated identical decision returns `duplicate: true`;
a different decision for the same gate is refused. Decisions are immutable
records and are written before any outcome that references them.

## Finalization

`finalize_outcome(store, intent_id, status="satisfied", gate_id=...,
decision_ref=...)` records an `Outcome` and applies the matching intent
transition. `satisfied` requires an approved current-revision gate, the exact
decision reference, the gate's evidence refs, current passed validation and the
current target digest. A repeat with the same approved decision returns
`duplicate: true` and adds no records. `waiting_decision` requires a pending
gate; `partial` and `failed` record the explicit status and transition.
Satisfaction is never inferred from an attempt's success response.

## Idempotency

Every write accepts `idempotency_key`. If present and already stored:

- the same request fingerprint is a no-op that returns the stored record with
  `duplicate: true`;
- a different request fingerprint raises `OutcomeConflictError`.

The fingerprint is the canonical hash of the event, intent and caller request
fields (`request_hash` inside the payload). It excludes generated record
metadata, sequence, timestamp and the resulting revision number, so retrying
`revise_intent` with the same key and same steering request is a safe no-op.

Most writes are also idempotent without an explicit key when the request and
ids are identical, because the default `auto-` key hashes the final record
payload. Callers should still supply an explicit key when retrying an
operation that generates ids (for example a bare `revise_intent` or `add_work`
without a supplied work id).

## Recovery and errors

Writes take a process thread lock plus `fcntl.flock` on `.lock`, append under
the lock and `fsync`. A write failure can leave a torn final line;
`recover()` or the next write truncates only the bytes after the final complete
newline, then revalidates the whole journal. A malformed complete line,
non-canonical JSON, hash mismatch or broken chain fails closed. No interior
record is silently skipped.

Multi-record operations (a steering revision plus its `work.stale` records) are
appended in one write, but a process death can still retain a complete prefix
of that write. Recovery validates that prefix; an operator or a later recovery
path should run `mark_queued_work_stale` when a revision is present but its
stale records are not. A retry with the same idempotency key returns the
already-stored revision as a duplicate rather than appending a second one.

Error hierarchy (`OutcomeError` base, stable `code`):

| Class | Code | Use |
| --- | --- | --- |
| `OutcomeValidationError` | `outcomes.invalid_request` | Missing or wrongly typed field |
| `OutcomeBoundsError` | `outcomes.bounds` | Field/list/payload exceeds a bound |
| `OutcomeConflictError` | `outcomes.conflict` | Idempotency or natural-key conflict |
| `OutcomeTransitionError` | `outcomes.invalid_state` | Disallowed lifecycle transition |
| `OutcomeStaleError` | `outcomes.stale` | Stale revision, expected state or lease |
| `OutcomeNotFoundError` | `outcomes.not_found` | Unknown intent/work/attempt/record |
| `OutcomeIntegrityError` | `outcomes.corrupt` | Damaged, non-canonical or broken chain |
| `OutcomeUnsupportedError` | `outcomes.unsupported` | Unknown schema/event |
| `OutcomeLockError` / `OutcomeStoreError` | `outcomes.unavailable` | Lock or filesystem failure |

Bounds include 32 criteria, 32 context refs, 64 evidence refs, 16 KiB canonical
payload, 32 KiB record line, 4,000-character requested outcome, 128-character
ids, 1,000 follow records, 500 inspected events and 500 active intents.

## Record schemas

Append these through the store so every record keeps the same envelope, chain,
lock and idempotency behavior.

| Schema | Producer |
| --- | --- |
| `ozagia.outcomes.gate.v1` | `record_gate` (`gates.py`) |
| `ozagia.outcomes.decision.v1` | `record_decision` (`gates.py`) |
| `ozagia.outcomes.effect_receipt.v1` | `record_effect` (`effects.py`) |
| `ozagia.outcomes.evidence_reference.v1` | `record_evidence` (`validation.py`) |
| `ozagia.outcomes.outcome.v1` | `record_outcome` (`gates.py`) |

## View

`ozagia.outcomes.view.v1` is a read-only projection; it is not stored in the
canonical journal. A detail view (`kind: intent`) carries intent and current
revision, status, the current and latest outcome, criteria rows,
verified/pending evidence, current work and attempt, pending decision, blocker,
active project links (without access-scope references), operations,
gates/decisions/effects/outcomes, event records, `other`, references, the last
sequence/cursor, a journal summary and bounded-event omission information. A
list view (`kind: list`) has bounded rows ordered by last sequence descending
then intent id; it includes active project links, recorded decisions and
dependency facts for current work. Terminal intents stay visible so a verified
outcome does not disappear. Neither view appends, recovers, truncates or
creates state.

Known event, record and operation types render typed rows. Unknown event types,
unfamiliar payload schemas, unknown record types, unknown operations and extra
`inspect` collections render as `display_type: "other"` rows that keep their
data; an unknown operation is disabled and never inferred. Journal replay fails
closed on an unknown **event**, so forward-compatible rows are injected at the
reader boundary in tests rather than written as an unsupported event.

After approval but before finalization, the view reports a `finalize` blocker
with `next_operation: "outcome.record"`; it does not ask for the same decision
again.

## CLI and example

`ozagia outcomes` is registered on the top-level CLI. `show`, `list`, `events`,
`return-to-work`, forecast listing, `measurement summary` and `recover` without
`--apply` are read-only; attempt, evidence and measurement recording plus
effects and validation perform explicit writes:

```sh
ozagia outcomes show INTENT --root R --json
ozagia outcomes list --root R --json
ozagia outcomes events INTENT --after 0 --root R --json
ozagia outcomes recover --root R --json
ozagia outcomes recover --root R --apply --json
ozagia outcomes reconcile --root R --intent INTENT --attempt ATTEMPT \
  --effect-key KEY --resolution applied --new-hash SHA256 --json
ozagia outcomes attempt start --root R --intent INTENT --work-id WORK \
  --idempotency-key START-ID --json
ozagia outcomes attempt finish --root R --intent INTENT --attempt-id ATTEMPT \
  --outcome succeeded --detail 'Checks passed' \
  --evidence-refs-file refs.json --idempotency-key FINISH-ID --json
ozagia outcomes evidence record --root R --intent INTENT \
  --evidence-id ACCEPTANCE --source operator --method acceptance-check \
  --freshness current --revision-hash HASH --refs-file refs.json \
  --idempotency-key acceptance-v1 --json
ozagia outcomes measurement record --root R --intent INTENT \
  --revision-hash HASH --kind run_started --measurement-id START-ID \
  --run-id RUN-ID --observed-at EPOCH-MS --json
ozagia outcomes measurement record --root R --intent INTENT \
  --revision-hash HASH --kind run_finished --measurement-id EVENT-ID \
  --run-id RUN-ID --observed-at EPOCH-MS --duration-ms 1200 --json
ozagia outcomes measurement record --root R --intent INTENT \
  --revision-hash HASH --kind operator_attention --measurement-id ATTENTION-ID \
  --run-id RUN-ID --observed-at EPOCH-MS --duration-ms 45000 --json
ozagia outcomes measurement record --root R --intent INTENT \
  --revision-hash HASH --kind run_verified --measurement-id VERIFY-ID \
  --run-id RUN-ID --observed-at EPOCH-MS \
  --related-id EVIDENCE_RECORD_ID --json
ozagia outcomes measurement summary --root R --intent INTENT --json
```

Every command accepts `--root`, `--state-dir` and `--json`; text is the
default. The standalone module (`python -m ozagia.outcomes_cli`) has the same
commands. Effects still require their explicit effect-time checks. Measurement
and evidence records are revision-pinned, bounded, idempotent journal events. Evidence
source, method and references are operator-supplied claims; the journal records
them but does not authenticate their origin. Measurement records use enum,
opaque identifier, evidence-reference and numeric fields; they do not accept
prompts, free text or file paths. The
summary is reconstructed from the journal and marks a truncated page. This
measurement interface does not expose general lifecycle transitions. Recovery
preview reports whether the journal has a torn final record. The explicit
`--apply` form truncates only that incomplete tail and replays the complete
journal; interior corruption and hash-chain damage are errors. Copy the
original store before applying recovery when preserving the damaged bytes
matters.

`operator_attention` records a directly observed, bounded attention interval.
Its duration is reported separately as `operator_attention_ms`; it is excluded
from the general elapsed `duration_ms` total. Do not infer active attention
from time between request and response events. Measurements remain manually
entered and unauthenticated.

`run_verified` requires one run start and finish after the current intent
revision. Its evidence record must belong to the same intent and revision, and
reference that finish event.
`record_forecast_from_measurements` derives elapsed time to verification from
the journal and treats a finished but unverified run as censored. The caller
still chooses comparable run IDs and a follow-up time; measurement entry is
manual and is not authenticated or automatically attached to worker attempts.
For Ozagia-managed work, `record_forecast_from_attempts` derives durations
directly from selected canonical attempts. A succeeded attempt counts as
verified only when its attached evidence refs resolve to same-intent,
same-revision current evidence recorded during that attempt; a success without
qualifying evidence is partial. Attempt membership and follow-up time remain
caller-selected.
The CLI exposes `forecast from-measurements`, `forecast from-attempts` and
`forecast list`; each record operation takes an explicit bounded ID cohort
and delegates to the canonical forecast helpers. The read-only MCP
`outcomes_forecasts` tool pages replay-validated saved forecasts. Neither
surface chooses a comparable cohort or establishes forecast accuracy.

`core.outcomes.calendar_events.admit_occurrence` is an offline event fixture.
It records supplied occurrence IDs, revisions, scheduled times and policy
labels in the same outcomes journal, with deterministic duplicate handling.
`project_occurrences` rebuilds the latest occurrence revision after restart.
`run_due_occurrence_once` can carry an eligible current-revision `proceed`
occurrence through journaled admission to one bounded local executor. The
executor-entry claim prevents duplicate concurrent or replayed execution;
exact gates, readiness and superseded schedules are rechecked. This local
runner does not connect to a calendar or send messages, and does not establish
supervised service downtime recovery.

`apply_advisory_timeout_fallback` adds a conservative local starting policy:
after a caller-supplied timeout has elapsed for a `notify` occurrence, it
records an `advisory_timeout` hold in the same revision-bound reevaluation
journal, including the timeout duration used to justify it. Replay verifies
that the recorded evaluation time meets the timeout deadline; exact retries
remain idempotent after restart. The fallback never admits work or calls an
executor. Timeout duration is supplied by the operator, and a hold records the
advisory outcome without locking ordinary workflow actions. This is a tuneable
offline policy fixture, not a notification service or proof of supervised
downtime recovery.

`ozagia outcomes calendar-import` reads a caller-selected local `.ics` export
and appends its import record, per-event source digest/UID/sequence provenance,
and any new or rescheduled occurrence revisions in one journal transaction.
Import defaults to `inspect`; choosing another policy still does not dispatch
or notify. The adapter accepts bounded one-shot VEVENTs with UTC, date-only,
or unambiguous TZID start times. Date-only events use the explicit IANA
`--default-timezone` setting, pinned in the import record (default `UTC`). It
refuses malformed files, duplicate UIDs, floating local times, recurrence,
and tentative status. A source `METHOD:CANCEL` or `STATUS:CANCELLED` can cancel
only a previously imported UID at a strictly newer `SEQUENCE`; active events
can reactivate a cancelled UID only at a newer sequence and create a new
occurrence revision. A changed DTSTART requires a higher per-event `SEQUENCE`;
stale or conflicting same-sequence changes are rejected, while sequence jumps
are allowed. Missing events in a later export are not treated as cancellations.
Cancellation and executor-entry claims serialize in the journal: a cancellation
that wins prevents new execution, while a claim already committed is
in-flight and is not interrupted. The CLI uses the same owner-checked,
no-follow stable snapshot reader as `ICSFileSource`; symlinks, non-regular
files, wrong owners, oversized content, and in-place changes during read are
refused before journal append. This is a file-import source slice, not live
calendar synchronization or supervised catch-up.
`integrations.outcomes.calendar_file_source.ICSFileSource` can poll a
user-maintained local export before each bounded supervisor cycle. It reads a
stable, bounded regular-file snapshot without following a final-component
symlink, checks owner and file identity, and imports through the same canonical
store path. It does not connect to a calendar provider or install an OS service.
An optional systemd user timer template under `examples/systemd/user/` runs
only the `inspect` import command, with no network and no work dispatch. Ozagia
does not install or enable it; see the per-instance configuration beside the
unit files.
`ozagia outcomes calendar-due` reads a bounded page of due, unevaluated
occurrences. Its first page captures a journal sequence; pass the returned
snapshot and occurrence cursor to continue a stable traversal after restart.
This command is read-only and does not select policy, admit work, or dispatch.
The local operator command is `ozagia outcomes advisory-timeout --intent ID
--occurrence-id ID --schedule-revision N --work-id ID --timeout-ms MS`; it uses
the local clock and retries the exact recorded fallback after restart.

`ozagia outcomes calendar-notify-local` sends one explicit advisory for a due,
current `notify` occurrence whose reevaluation is still held for review. It
requires the exact schedule revision, a literal loopback HTTP origin with an
explicit port, and a local ntfy topic; remote origins and redirects are refused.
The message body is read from a bounded UTF-8 file. A durable notification
intent is written to the canonical outcomes journal before sending. A confirmed
server receipt is recorded as `sent`; a timeout or ambiguous result is recorded
as uncertain and cannot be retried automatically. This command does not start
work, resolve a gate, or approve a decision.

```sh
ozagia outcomes calendar-notify-local --intent INTENT \
  --occurrence-id OCCURRENCE --schedule-revision REVISION \
  --base-url http://127.0.0.1:PORT --topic TOPIC \
  --title TITLE --message-file MESSAGE.txt
```

`core.outcomes.return_summary.return_to_work_summary` builds a bounded,
read-only return-to-work summary from the same journal. It includes current
work/status/blocker, event references, recorded decisions, waiting/stale/failed
steps, and a continuation cursor; journal gaps and truncated tails are
explicit. It is a read model, not another workflow store.
The same projection is available as `ozagia outcomes return-to-work` and the
read-only MCP `outcomes_return_to_work` tool, both with bounded cursor paging.

`integrations.outcomes.manual.ManualOutcomesAdapter` is a no-state adapter for
explicit local callers. It reads bounded list, view and event projections, and
records revision-pinned evidence, queued work, typed workflow graphs and the
gated branch sequence through the supplied `OutcomeStore`. Manual evidence
recording, like CLI and MCP, requires the current intent revision; the adapter
refuses a request to weaken this precondition. MCP also supports queued-work
creation with canonical dependency validation. The MCP surface can
create a branch gate and select a route after an independently recorded
operator decision; it cannot record approvals. Actor labels are audit metadata,
not authenticated identities. The CLI response path binds an exact TTY
confirmation to the local OS UID; an optional allowlist is pinned into the
current workflow graph and cannot be overridden by the submitted policy file.
This is local-account identity only. Manual response submission is refused.
Manual, MCP and CLI surfaces can read
consultation status; pending status requires the caller's normalized policy
snapshot, and the read appends no journal event. The manual adapter is not
called directly by the conversational harness; `ozagia agent --mcp coding`
exposes the MCP outcomes tools in the selected workspace, with an optional
server-enforced tool allowlist for bounded sessions.

`core.outcomes.peer_dispatch.run_graph_peer` runs deterministic local graph
work in a process using the same canonical journal. Exact gate selection,
revision and prerequisites still come from the journal-backed worker
admission path. A two-process regression completes parallel branches and an
all-parent join without model or network calls. This is same-host coordination,
not a remote transport. Remote execution remains admitted and recorded by the
same canonical coordinator journal; an independent worker-side workflow store
is not part of the architecture.

`OutcomeStore.interrupt_work` appends the versioned `work.interrupted` event
for one current-revision work item. The causes map to terminal states:
`operator_stop` → `cancelled`, `timeout` → `failed`, and project-scope
`revocation` → `stale`. An active attempt is terminalized in the same record;
unresolved effects block interruption of that work. Revocation must reference
the exact journaled scope-revoke event and is refused while another active
scope remains for the project. After commit, registered cooperative local
workers receive a cancellation signal. The bounded SSH worker protocol can
acknowledge stop for its deterministic task allowlist after checking process
identity and waiting for process exit; it does not cancel effect operations.
An unreachable SSH worker remains unconfirmed, and interruption does not
automatically fan out to other work.

For an in-flight project-backend effect, `request_work_cancellation` appends
`work.cancellation_requested` without terminalizing the attempt or effect. It
must pin the active attempt, lease, intent revision and exact unresolved effect
record. The running SSH executor observes that pending request through the
canonical journal, including when a separate CLI or MCP process records it;
the request also signals an in-process executor immediately. Pending requests
block another effect on that attempt, and a scope-revocation request freezes
new backend effects on the same link and scope epoch. Do not use
`work-interrupt` to bypass the unresolved-effect fence.

After the remote receipt is recorded as applied or confirmed no-write, call
`finalize_work_cancellation`. It preserves the effect receipt, then records
scope revocation when requested, terminalizes the work through the existing
interruption event, and appends `work.cancellation_finalized`. Finalization is
retryable after reopen and refuses an unresolved or mismatched receipt. If the
remote result is uncertain, keep the request pending and reconcile before
finalizing; network-partition recovery is still an open Stage 5 requirement.
The CLI exposes `work-cancel-request` and `work-cancel-finalize`; manual and
MCP adapters expose matching operations. These requests do not approve gates
or permit another effect.

`integrations.outcomes.settings_skill.cleanup_settings_artifact` is an explicit
local cleanup operation. It retains the protected preview until a resolved
transaction's rollback window expires (30 days by default), then journals
cleanup start/completion around unlink and directory fsync. It refuses open or
approved rollback gates and unsafe/symlinked artifacts; a retry can finish
cleanup after a crash. Cleanup is opt-in, not a background scheduler.

When `run_once` is explicitly given expertise IDs, the local executor receives
the exact active version and content pins validated for its running attempt,
with provenance and applicability. Revoking a version atomically cancels every
active attempt pinned to it, while leaving unrelated attempts running. The
revocation is refused if an affected attempt has an unresolved effect. An
in-process `run_once` executor receives a cooperative `cancel_event`; after
revocation the canonical journal wins over any later worker success response.
Executors running outside that process must implement their own stop transport;
the local API cannot forcibly kill a subprocess or remote worker.

`ozagia outcomes expertise-define` records a manually authored immutable
version in the canonical journal, including explicit provenance refs and an
optional applicability object. Content is read from a bounded UTF-8 file and
the new version is inactive. Review and activation are separate; activation
requires an interactive terminal and confirms the version, scope and digest.
Declare expertise prerequisites as ID values in
`applicability.requires_expertise`. The read-only `expertise-check` command
reports undefined, inactive, out-of-scope and cyclic requirements for a work
item. Attempt start resolves and pins the complete active dependency closure
under the journal lock; a gap or cycle blocks start. The manual adapter exposes
the same readiness projection, as does the read-only MCP tool
`outcomes_expertise_check`. This does not authorize activation.

```sh
ozagia outcomes expertise-define --intent INTENT --expertise-id ID \
  --version 1 --scope-ref SCOPE --content-file CONTENT.md \
  --provenance-ref SOURCE:REF --applicability-file APPLICABILITY.json
ozagia outcomes expertise-check --intent INTENT --work-id WORK \
  --expertise-id ID --json
```

The [initial expertise candidate](results/intent_to_outcomes_initial_expertise_candidate_v1.md)
offers a tuneable resume-from-canonical-state procedure. It is based on the
local pilot's observed workflow and interruption research, but it is not an
empirical speedup claim and should remain inactive until reviewed for the
specific intent.

`expertise-score` reports unknown model or preparation costs as JSON `null`.
Omit an expertise-cost flag when the cost is unmetered; pass `0` only when a
zero monetary charge is known. Its output uses
`ozagia.outcomes.expertise_held_out_comparison.v3` and leaves cost totals,
per-verified-outcome cost, and deltas unknown if any required cost input is
unknown. This prevents local unmetered inference from appearing cost-free.
Each case must include an expected-outcome evidence reference. The paired
report carries that reference with the case ID, both arm outcomes, run evidence
references and per-case time/cost deltas. These references improve traceability
but remain caller-supplied and do not authenticate independent case selection
or labels.

`core.outcomes.expertise_package` exports and parses a bounded canonical JSON
package for one immutable expertise version. Import validates compatibility,
content/package digests, recipient scope and applicability, and records the
package inactive with source revision and provenance references. Evaluation
uses caller-supplied held-out cases; activation is explicit, and revocation
leaves historical attempt pins unchanged. The digest detects tampering but is
not a signature or author-identity proof. Package transfer is offline; there
is no network fetch or publication path.

Local outcomes imports and effects use only the standard library. Signed host
binding verification needs the optional `cryptography` package; install
`ozagia[outcomes-host]` to use that adapter. Without it, local operations remain
available and a host-bound operation fails closed with an explicit dependency
error.

A runnable example creates its own temporary Git fixture, runs the same manual
flow (submit → work → attempt → effect → validation → pending gate →
restart/replay → approval → restart → satisfaction), prints the final
`ozagia.outcomes.view.v1` and exits non-zero on a failed expectation:

```sh
python examples/outcomes_local.py
```

It writes only under its temp directory and uses no model, network, daemon or
caller checkout.

## Stage 1 limits (historical)

- One local canonical journal; no sharding, remote store or multi-writer
  service.
- One-file effects through `edit/txn`; Stage 1 validation supports only Python
  `.py`/`.pyi` targets. No multi-file, non-Python, repository-wide, branch or PR
  delivery.
- Deterministic `git diff --check` + AST validation only; no test suite,
  sandbox, model review or retrieval-time artifact authorization.
- A pilot grant epoch, not a full grant/ACL/worker-identity model; no lease
  renewal or worker claim protocol.
- One human gate/decision per exact action; no approval UI, standing policy,
  consultation deadlines or delegation.
- No production DAG runner, parallel work, budgets, retries/compensation,
  shared telemetry publication, mesh, remote workers or
  Dev Manager/OpenCode/Ocelot cutover. A local Stage 7 telemetry queue fixture
  exists, but it is process-local, opt-in, and has no upload path.
- The outcome journal is separate from the evidence store, code graph and
  `DevSession`; there is no projection into those stores yet.
- `recover()` repairs only a torn tail. A complete prefix of a multi-record
  write (revision plus stale-work records, gate plus hold transition, outcome
  plus transition) is valid journal history and must be completed by an
  explicit retry; Stage 1 does not roll forward automatically.
- CLI writes are limited to explicit one-file effects, effect validation and
  bounded measurement events at the original Stage 1 boundary. Later local
  lifecycle, workflow, settings, scope and measurement APIs are partial Stage
  2–7 increments tracked in the [delivery plan](plans/2026-11-27_intent_to_outcomes_delivery.md);
  they do not establish production readiness.

## Checks

```
.venv/bin/python -m pytest -q tests/test_outcomes_e2e.py tests/test_outcomes.py \
  tests/test_outcomes_effects.py tests/test_outcomes_view.py \
  tests/test_cli.py tests/test_capabilities.py
.venv/bin/ruff check src/ozagia/core/outcomes tests/test_outcomes_e2e.py \
  examples/outcomes_local.py
.venv/bin/python examples/outcomes_local.py
```
