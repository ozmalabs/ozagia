# Ozagia runs Ozma — bootstrap delivery order

2026-12-17 · `ozagia-bootstrap-01` · execution priority for the Ozma pilot.
This reorders engineering work, not release or write authorization. This file
is the initial backlog, not a second live task store. Retire manual status
tracking when the journal can render this plan with its source revisions.

**Exit:** an operator gives Ozagia a cross-repository goal, inspects the plan,
delegates bounded work, interrupts and resumes it, verifies resulting changes
and accepts or rejects them. Ozagia must perform this from a clean start with
OMP, Codex and tmux absent, including a change to Ozagia itself. External
model providers are replaceable; no external coding harness is required.

## Change the order, reuse the implementation

The [feature inventory](../../FEATURES.md) already identifies repository graphs,
federation, sessions, transactional edits, tasks, goal evidence, review, model
selection and a native agent. Audit what actually composes at the tested SHA.
First connect the [project demonstration](2026-12-08_project_plan.md) to the
[organisation model](2026-12-10_organisation_project_graph_and_inheritance.md).
Pull the necessary slices of 0.2 review, 0.3 sessions and 0.4 federation into
one local workflow. Keep 0.1.5 reproducibility and release gates. Defer broad
UI rewrites, general deployment automation, research expansion and optional
optimizations unless a failing pilot requires them.

The Rust DAG `ozagia-ui-001` is session-local. Bring **D5/D6 and C1** forward:
identify the real project journal writer or specify the missing one, transaction
boundary, threat model and import preview. G2 still gates graph-backed writes.
Prioritize I4's first journal operation and the goals/runs/agent subset of I6,
then O2/O3 CLI and watch projections. Use existing Python services as the
compatibility authority; build new production logic in Rust, with fixture and
read-only pilots first. One writer per record, never dual-write. Preserve
G2/G3/G4, native platform, parity, packaging and rollback gates. Separate
worktree evidence (including I0o/I0u) is not proof of integration on main.

## Model routing for the Ozma pilot

Workers apply [inquiry before model selection](2026-12-17_adaptive_model_routing.md#route-the-inquiry-before-choosing-a-model)
to the next consequential decision. Use the existing task and handoff record:
who needs what, what evidence is sufficient, what would change the choice,
and what remains unverified. Reuse valid results; ask only for missing decisive
information. Reopen the brief when a commitment changes. A shorter trace or
fewer model calls alone does not establish improvement.

For B2/B3 distinguish claim, admission and actual execution. For B4/B5 verify
the result at the intended recipient; replay lost acknowledgement and missing
effect separately. On restart recover the same operation before considering a
retry. Keep prevention visible through pre-admission demand, refusals and work
displaced. Report adequacy, contribution and relative cost independently at
B6. These checks refine the existing gates, not a second scheduling authority.

Use the [adaptive routing design](2026-12-17_adaptive_model_routing.md).
Keep scheduling, ownership, admission and evidence checks deterministic.
“Astra only for design” is a selectable Ozma policy, not a universal limit.
Design decisions retain linked questions, options, affected revisions and
review outcomes. No model decision confers authority. B4 records observations;
B3/B5 replay policies offline including coordination without Astra, local-only,
global pins and depleted quotas. Do not make learned routing a prerequisite
for the first single-model run. Preserve current explicit routes until opt-in.

## One logical graph, multiple authoritative sources

Use `core/federation.py`, `supergraph.py` and the existing per-checkout graphs
for code facts. Use the project journal for decisions, intent, claims and
transitions, not a shared mutable copy of all repository databases. The central
view is a rebuildable join; file contents, Git, CI and grants retain their own
authority. Resolve scope **before** traversal, ranking, summaries and caching.
Never ingest credentials, raw terminal history or arbitrary private transcripts.

| View | Required joins |
|---|---|
| Portfolio | organisation → project → component → repository → checkout → commit + dirty digest → files, symbols, tests and docs |
| Delivery | intent → goal revision → milestone → task → dependency, conflict, decision, blocker, owner, acceptance rule |
| Runtime | principal → session → attempt → worktree, model, tool, budget, claim epoch, checkpoint, cancellation and handoff |
| Integration | producer → contract revision → consumer pin → compatibility check → affected goal; distinguish candidate, installed and released |
| Evidence | attempt → edit/commit → test or CI run → artifact digest → independent review → acceptance or rejection |

Namespace by portfolio, repository and source-local ID. A worktree is not a
repository; media and controller share one. Reused local names like `O1` must
not collide. Separate dependency edges from membership, observation and advice.
Each assertion retains origin, revision/digest, time, visibility, validity and
whether declared, observed or inferred. Retain conflicting claims with reasons.
Missing, stale, denied or partial input never proves readiness. Pin a snapshot
by journal cursor and per-source revision vector; no global clock ordering.

Each worker gets a bounded brief from that same snapshot: objective and reason,
owner and scope, dependencies and consumers, decisions, active conflicts,
latest verified evidence, unresolved questions, next eligible actions and
source links. Query deeper by ID. Recheck changed inputs before effects and
acceptance. On reconnect return authorized deltas or rebuild on a cursor gap.
Equal scopes at the same revision agree; restricted views disclose no hidden
names, counts or paths. No task relies on another worker's chat history.

## Executable order and exit tests

Apply the [Rust intent and agent handoff](2026-12-17_rust_intent_handoff.md)
to B2–B5: require provenance, crash recovery, ambiguous-claim refusal and the
MR0 → MR1 canary before claiming Rust parity.

| ID | Needs | Owner and proof required |
|---|---|---|
| B0 | — | Bootstrap: inventory actual commands, tools, writers and gaps at pinned revisions. Produce an explicit local portfolio manifest and dry-run import. No inferred sibling membership. Preserve plan IDs, rejected rows and unknown dependencies; repeat import is stable. |
| B1 | B0 | Bootstrap: read-only graph and CLI/JSON brief. Two clients agree on owners, blocked work, critical path and impact of an SDK change. Test dirty siblings, stale CI, revoked scope, cycles and missing members. Show real portfolio coverage and omissions. |

| B2 | B0 | Rust migration: D5/D6/C1 journal contract and disposable replay tests. Preview → expected revision → one receipt. Two competing claims, overlapping paths across worktrees, expiration, cancellation, lost reply, duplicate import and crash recovery. Existing mesh leases are advisory, not enforcement. |
| B3 | B1,B2,G2 for writes | Bootstrap + migration: one local coordinator owns admission. Ready queue by blockers, dependencies, budget and capacity. Fence each effect by scope, epoch and revision. Persist intent before dispatch. Reconcile uncertain outcomes; never retry blindly. Demonstrate pause, steer, resume, revoke and independent work while blocked. |
| B4 | B1 | Agent integration: exercise the existing native loop with scripted provider and tools. Inspect, plan, edit via preview/base hash/transaction, test, repair, checkpoint and review a disposable repo. Interrupt during a tool call; recover with no repeated effect. Record model, tool and time costs including failures. |
| B5 | B3,B4 | Bootstrap: two native workers and independent verifier complete a producer/consumer change. Serialize conflicting writers, permit disjoint work, reject stale test results and self-approval. Restart coordinator mid-run; second client resumes from graph alone. CLI first; existing terminal/web clients read the same journal. |
| B6 | B5, operator-approved live pilot | Portfolio owners: observe all lanes, then transfer one bounded SDK task, one consumer, then media, controller, OS and Ozagia self-maintenance. Require one active owner per scope, an explicit release/claim handshake and rollback drill per lane. Verify a complete run without external harness processes. |

## B0/B1 offline checkpoint

`ozagia portfolio` reads only the explicit local manifest and plan files;
`--manifest .ozagia/portfolio.json` is machine-local and ignored. It performs no
reference sync, graph indexing, journal append, task claim, or writes in sibling
checkouts. The local manifest names six explicitly authorized roots and seven plan files,
pinned to observed checkout revisions. The initial B1 checkpoint produced 107
task rows; that is a historical count, not the current manifest projection.
The latest recorded live read-only audit is in
[`docs/results/2026-12-17_bootstrap_continuation.md`](../results/2026-12-17_bootstrap_continuation.md): it records 128 rows across the seven plans, 149 edges, three digest-only rejected rows, one unresolved impact link, and no recognized omissions or ambiguous IDs. All six checkouts remain subject to dirty and stale source pins. Counts and snapshot digests vary as source trees change; the source graph is partial and does not prove portfolio completeness or task acceptance.

The importer accepts Markdown DAG tables when IDs and dependency columns are
structured. Repeated qualified task IDs are preserved as source rows but marked
`identity_state=ambiguous`; dependencies through ambiguous sources or targets
are withheld, readiness is `unknown`, and critical-path ordering is unknown
rather than choosing a row by input order. Brief and impact helpers reject
ambiguous selected IDs. At the initial checkpoint the real graph contained four ambiguous qualified
IDs. The latest recorded export has none; these are revision-specific observed
states, reflected in `counts.ambiguous_task_ids` and Rust queue `ambiguous`.
Impact reachability follows only resolved dependencies and
`state=declared` impact links; unresolved declarations remain counted but never
create consumers. Unrecognized dependency tokens are preserved as
`unknown_dependencies`; the importer does not convert prose prerequisites into
edges.

Manifest member IDs are also required to be unique: every entry sharing a
repeated ID is retained as invalid/ambiguous without reading its root or plans.
This prevents duplicate namespaces from aliasing distinct checkouts.

The media plan's `R-media.impl` is a prose gate, not a ledger row, so its
cross-project edge remains unresolved; do not synthesize it as an edge. The OS
plan's D3 prose section is now linked by an explicit declared impact edge from
SDK I2; it remains a prose destination rather than a task table row. The
current authorized manifest recognizes nine task rows from the archived
controller integration plan and nine from media's phase table, alongside the
other plans' rows. Recognition preserves these proposed plan statuses without
certifying task acceptance, active project authority, provider/CI verification,
or readiness. The graph is only a local projection, and plan authority remains
with each source owner.

Offline regression commands:

```sh
.venv/bin/python -m pytest -q tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py src/ozagia/portfolio_cli.py tests/test_portfolio.py src/ozagia/cli.py
.venv/bin/python -m pytest -q tests/test_harness_native.py
```

Local checkpoints: `3ad8b5daac6a3b21818190942fac9ab9dde1b169` (B1 graph and
handoff), `f31d7c4c34155418d10bdfc8d8d2eb46364f4934` (impact regression), and
`b69d5ddf5c7937f9d548bd4f677a3fb14e99248a` (B2/B4/MR0/MR1 gates). Final
focused run after the code changes: portfolio + CLI + native-agent cases →
49 passed; Ruff → clean; real manifest CLI graph/impact/brief assertions passed.
The whole existing native agent test file → 64 passed. No full repository suite,
live provider, sibling write, or production graph operation was run.

The real-plan CLI smoke uses `portfolio graph`, `portfolio brief` and
`portfolio impact`; two clients consume the same `snapshot_digest`. The B1
cross-project example is SDK T2 → Ozagia O2, labelled as an impact relation,
not a blocking dependency. The owner and blockers come from the plan tables;
unknown or prose prerequisites stay unknown. No sibling writes are made.

The optional `--access-root --issuer --subject` CLI triplet resolves the
existing access registry and applies `Grants.visible()` before any member
checkout or plan read. Scoped views omit revoked members, their links and their
entries from snapshot hashing; a grant-revoke regression verifies hidden plan
paths are never opened and hidden revision changes do not change the visible
snapshot. Without this triplet, the command is a local single-operator view;
it is not a multi-user authorization boundary.

CI metadata is optional in the local manifest and revision/freshness-bound.
Absent, stale, malformed and revision-mismatched evidence remains unknown or
stale; a task row's `Done` status is not verified without a current passed CI
receipt. The latest recorded seven-plan manifest projection has 128 task rows
and no CI receipt source, so `unknown_ci=128`. This is evidence absence, not
failure or readiness.

## Bootstrap interface handoffs

- **B2 Rust journal (window 7):** handoff event contract to portfolio reader:
  stable `(portfolio, project, plan, local task ID)`, source revision vector,
  event ID, expected journal revision, role/model route ID, attempt/phase,
  state transition and evidence references. One journal writer remains
  authoritative; the portfolio graph reads snapshots only and does not append
  or claim/admit work. B2 owns durable append/replay, fencing and receipts.
- **B4 native agent (window 0):** expose a scripted-provider adapter against
  `harness.native.run`, transactional edit preview/base-hash receipt, test
  receipt, checkpoint and interruption/recovery. The B1 CLI brief is the
  bounded input, not hidden chat history. MR0 records route decision, start,
  finish, cancellation, provider outage and corrected independent verdict;
  idempotent replay by event ID, no prompt/secret storage, failed attempt cost
  retained. The native agent remains the effect owner.
- **B3/B5 coordinator:** deterministic dependency/readiness/admission logic
  over the B1 snapshot and B2 journal; never require an inference route for
  queue, handoff, pause, resume, revoke or evidence checks. Preserve existing
  user routing configuration. Astra-only-for-design is an optional preset,
  not a global provider rule. Tests cover Astra absent, manual route, global
  lock, local-only, quota exhaustion and unavailable configured route.
- **Adaptive routing MR0/MR1:** use
  `2026-12-17_adaptive_model_routing.md` as the policy authority. MR0 belongs
  with B4 scripted run/outcome receipts. MR1's standalone Rust crate is
  `rust/noncore/route-policy`; it owns the sole policy evaluator. B3/B5 adds a
  read-only `--portfolio-preview` adapter over the authorized B1 JSON graph,
  pinned task and caller-approved route inputs. It binds MR0 replay scope to
  `snapshot_digest`, rejects blocked/out-of-scope tasks, applies conservative
  risk-tier acceptance defaults and delegates selection to the same Rust
  evaluator. No registry lookup, provider call, grant, dispatch, or alternative
  ranking logic. Until B4 supplies validated replay and B3 supplies approved
  availability/economics inputs, use fixtures only; no production route
  recommendation is established.

**Pilot gate status at B1 checkpoint:** B2 (window 7) owns the canonical Rust
journal/event and claim-fencing contract; the B1 graph is deliberately
read-only. No journal snapshot/event schema handoff has landed in this branch,
so B3 queue admission and durable pause/resume/revoke remain gated. MR1's
portfolio adapter and B4 MR0 replay adapter are joined as an offline preview;
real route/availability/economics sources remain caller-supplied. Window 0 is
closed; its native-run receipt and replay adapter were carried into this branch,
and the preserved four-attempt canary passes against the Rust MR1 manifest.
B4's broader two-worker/restart journey and B2 journal-backed authority remain
gated.

**Rust B1 view projection:** `rust/noncore/portfolio-view` consumes an already
authorized `ozagia.portfolio.v1` JSON snapshot from stdin. `brief <task-id>` and
`impact <query>` preserve the source snapshot digest and current B1 task fields;
impact traversal agrees with the Python helper for the SDK T2 → Ozagia I5/O2/O4
case. This crate does not read manifests, resolve grants, access checkouts,
write a journal, or dispatch effects. Authorization remains the Python CLI's
responsibility before exporting the snapshot. It is a projection/parity surface,
not a second source of graph authority. The Rust view refuses duplicate qualified
IDs for requested briefs and refuses impact results when ambiguity affects a
matched or traversed ID; it never picks a duplicate by input order. Its README
records the standalone stdin CLI and authorization boundary.

Verification after ambiguity hardening: `cd rust/noncore/portfolio-view &&
cargo fmt -- --check && cargo test --locked --offline` → 5 passed, including
ambiguous brief, impact match and impact consumer cases. Against one actual
six-member authorized graph, Rust and Python T2 brief/impact outputs agreed on
digest, matched task, blockers, same-plan brief consumers, and all six impact
consumers. Rust queue tests → 2 passed; portfolio/CLI tests → 48 passed; scoped
Ruff passed. The Rust view CLI is not wired as an `ozagia` subcommand; callers
must authorize/export the graph and pass that snapshot over stdin.

**Read-only B3 queue preview:** `rust/noncore/portfolio-queue` consumes the
already-authorized `ozagia.portfolio.v1` JSON graph and binds its result to the
source `snapshot_digest`. It preserves readiness, blocker and terminal states;
unknown-CI work may appear only as a candidate with its original `unknown`
readiness, never as verified. Duplicate qualified task IDs are listed under
`ambiguous` and excluded from candidate/blocked/unknown/done categories. It
makes no journal write, claim, quota reservation, effect fence, or dispatch; it
is a query projection, not the B3 admission coordinator.

Verification after CI/readiness hardening: fresh failed CI no longer marks a
`Done` row `verified_done`; dependents stay blocked. Duplicate CI receipts for
a task become `unknown` independent of receipt order. Briefs now return the
same evidence-derived blockers as their graph task; they do not infer completion
from status alone. Rust queue tests also quarantine contradictory terminal/
readiness/blocker/CI rows under `ambiguous`.
`cd rust/noncore/portfolio-queue && cargo fmt -- --check && cargo test --locked
--offline` → 2 tests passed. The authorized six-member graph CLI returned 6
candidates, 79 blocked, 14 unknown, 0 verified-done, and 4 duplicate IDs under
ambiguous, bound to its current digest. Combined portfolio, CLI, MR0 replay
and request adapter tests → 56 passed; scoped Ruff passed. B2's durable
journal/fencing contract and B3's atomic admission/quota behavior remain
unimplemented pending handoff. The impact CLI rejects blank and punctuation-only searches instead of treating
an empty token list as a match-all query. Focused regression covers both helper
and CLI errors. Current authorized CLI smoke (graph, brief and impact over SDK T2) shares snapshot
`6e0f39b56e3c42c6e4483d88731e8ca7fd3d26e3a8a77bb8f2346c8e1970aa00`: six
members, 107 tasks, 135 edges, two unresolved impacts; the declared T2 impact
includes Ozagia I5, O2 and O4. T2's brief blockers match the graph task.
Current identity-integrity smoke: the authorized six-member graph contains 107
rows, 4 ambiguous qualified IDs, 127 edges and 2 unresolved declared impact
links. A one-snapshot client proof fed the identical authorized graph JSON to Rust
`portfolio-view` (`brief`, `impact`) and `portfolio-queue`, alongside Python
`brief` and `impact`. All six outputs agreed on digest
`4de722885eaa6653408d48204dcea6f69c38e3043ae596460c43d9c388a3a3f1`; task,
blockers and same-plan brief consumers matched; Python/Rust impact matched the
same six declared consumers. The queue reported 6 candidates, 79 blocked, 14
unknown, 0 verified-done and 4 ambiguous; all ambiguous IDs were excluded from
actionable categories. The graph had six members, 107 task rows, 127 edges,
two unresolved impacts and four ambiguous IDs. No unresolved link was traversed. Exact qualified ID impact lookup now works
in both Python and Rust: `ozma-sdk-coherence:interface-intent:T2` produced the
same six declared consumers in both clients on snapshot
`9dad541a3c72e42325c56bc69be4d6c388c17b4bc59988344b5a06d9115ae28b`. The
search-text form remains supported; ambiguous exact IDs are refused. The
separate duplicate-ID fixture preserves both source rows, withholds dependency
edges through the collision, and reports unknown critical-path order.
Portfolio/CLI regressions → 50 passed;
Rust view → 5 passed; Rust queue → 2 passed; scoped Ruff passed.

Focused portfolio/CLI tests → 48 passed; scoped Ruff passed. No B3/B5 write, restart or transfer obligation can be advanced without B2's
journal authority. The preserved B4→MR1 offline canary passed (1 test):
`OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q -p no:cacheprovider /tmp/opencode/ozagia-bootstrap-b4/tests/test_harness_native.py::test_bootstrap_b4_mr1_cli`.
This confirms replay/request scope and Rust evaluator binding only; route inputs
are fixture-supplied, with no live qualification, dispatch, or B2 authority.
Offline existing verification: `.venv/bin/python -m pytest -q
 tests/test_harness_native.py` → 64 passed. In addition, the preserved
B4 acceptance fixture passed against this branch's `src`:
`PYTHONPATH="$ROOT/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$ROOT/.venv/bin/python" -m pytest -q -p no:cacheprovider /tmp/opencode/ozagia-bootstrap-b4/tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply`
→ 1 passed. It exercised lost edit reply, workspace reconciliation without
replaying the candidate edit, fresh recovery brief, repair receipt, rerun, and
independent verifier/reopen/correction in its disposable fixture. This remains
scripted fixture evidence; it does not establish B2 durable journal crash
recovery, cross-process coordinator restart, or actual portfolio worker
transfer. Do not promote B5 or claim OMP/Codex replacement from this evidence.

MR1 preview checkpoint: `cd rust/noncore/route-policy && cargo fmt -- --check`
and `cargo test --locked --offline` pass (16 tests: eight portfolio binding/risk-
gate cases and eight replay cases). Duplicate task IDs are refused rather than
routing the first matching row. Completed tasks are refused even when readiness
is `unknown`, blockers are empty and CI has failed; status `unknown` is refused,
while nonterminal `Open` tasks with unknown CI remain previewable. The preserved
B4 MR1 canary passes (1 test). `cargo run --locked --offline --quiet
-- --portfolio-preview < portfolio-preview.example.json` returns an elevated
no-fit result because no comparable reviewed outcomes are supplied. The B4
Python `route_evidence.replay` and `route_request` adapters are now integrated;
8 focused Python adapter tests and Ruff pass. The exact preserved cross-branch
`test_bootstrap_b4_mr1_cli` passes with
`OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml`.
The command joins an authorized graph export, caller-authorized MR0 replay scope
and explicit policy/candidate file into the Rust portfolio-preview envelope.
Caller acceptance thresholds may raise, but not lower, the selected risk-tier
floor. Dynamic snapshot tests change current route prices and confirm Auto
re-ranks; unavailable routes, local-only, deadlines, hard budgets and no-fit
retain explanatory exclusion reasons. These are deterministic caller-input
cases, not live pricing or quota observations; dispatch-time atomic quota
admission remains gated on B2/B3 ownership and persistence.
Actual graph smoke: authorized `.venv/bin/python -m ozagia portfolio graph
--manifest .ozagia/portfolio.json --json` output for six local members was piped
to `--portfolio-preview` with synthetic route/economics/replay fixtures. SDK
C0 remained `readiness=unknown`, its snapshot digest and six-project scope were
preserved, and `selected=null`. This validates graph-schema binding only; the
route data is synthetic.

Unified read-only Rust portfolio client checkpoint: `rust/noncore/portfolio-client`
combines the existing Rust brief, impact and queue projections behind one CLI
(`brief TASK_ID`, `impact QUERY`, `queue`) over an already-authorized B1 JSON
snapshot. It does not open manifests or checkouts and does not write graphs,
claims or journal entries. `cargo test --locked --offline --manifest-path
rust/noncore/portfolio-client/Cargo.toml` covers cross-project brief/impact/
queue and invalid CLI argument behavior.

Single-artifact parity smoke: exported once with `.venv/bin/python -m ozagia
portfolio graph --manifest .ozagia/portfolio.json --json` to a private local
file, then fed those same bytes to Python `portfolio.brief`/`impact` and Rust
`ozagia-portfolio brief`/`impact`/`queue`. Snapshot:
`fdaf7322ef4ec6cb85cb46eeee028a83d1c16ae03c2fec6fea6eadbe056d329d`. Python and
Rust T2 briefs agreed on task and blockers I1/T0; impact matched six consumers
(SDK T3/T4/IQ and Ozagia I5/O2/O4); Rust queue reported 6 candidates, 80
blocked, 14 unknown, 0 verified-done and 4 ambiguous. The graph exporter was
run once because each invocation recomputes a snapshot; comparing separately
exported digests would not be a parity test. This remains a read-only local-plan
smoke, not complete portfolio coverage or an acceptance decision.

Critical-path parity is now exposed through
`ozagia-portfolio critical-path`. The Rust view reducer uses only declared
`depends_on` edges, returns partial status for unresolved prerequisites, and
returns unknown with no path for cycles or duplicated task IDs. Offline view
checks: 8 passed; umbrella-client checks: 2 passed. A single current local
portfolio export returned `state=unknown` with reason
`duplicate qualified task IDs prevent unambiguous ordering` in both Python and
Rust, with identical snapshot digest; thus the current real-plan graph does
not prove a concrete critical path. A synthetic reducer regression verifies a
longest dependency path while excluding impact edges. This improves B1 client
parity but does not fix source-plan ambiguity or prove complete portfolio
coverage.

Current B4 offline regression: preserved MR1 CLI canary 1 passed; preserved
lost-edit-reply recovery canary 1 passed. Native `run()` now catches an
interrupt during tool execution, records the attempted call and marks
`effect_uncertain=true`, returns `stopped=interrupted` with a nonzero exit code,
and does not request another model turn. In the deterministic StubLLM test, a
simulated write takes effect before `KeyboardInterrupt`; the log retains its
call ID and arguments, the second batched tool is not run, and the tool effect
is not retried. `.venv/bin/python -m pytest -q -p no:cacheprovider
tests/test_harness_native.py -k interrupt_during_tool_call` → 1 passed;
`tests/test_harness_native.py` → 65 passed after this change; final caller
verification `.venv/bin/python -m pytest -q -p no:cacheprovider
tests/test_harness_native.py tests/test_eval_agent.py` → 188 passed, with
`.venv/bin/ruff check src/ozagia/harness/native.py tests/test_harness_native.py`
passing. This provides local interruption evidence only. It does not prove recovery after process
restart, persistent journal reconciliation, B2 production authority, worker
transfer, or B5 completion. `NativeDriver` now maps this stopped state to an
explicit driver error advising reconciliation before retry, so eval callers
cannot mistake interruption for successful completion. A separate offline
driver-boundary test supplies an interrupted child summary at `spawn_group`;
the real `NativeDriver` maps it to non-success and retains the uncertainty
record. No provider or child process is launched by that test. Final
`.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py
tests/test_eval_agent.py` → 189 passed; Ruff passed for both implementations and
test files.
B1 caller regressions: `.venv/bin/python -m pytest -q tests/test_portfolio.py
tests/test_cli.py tests/test_harness_native.py` → 112 passed; scoped Ruff →
passed. This is simulator evidence only, not route qualification or a live
coordination workflow.

B2 queue-admission boundary checkpoint (atomic event handoff): adapter
formatting and `cargo test --offline --locked --manifest-path
rust/noncore/portfolio-admission/Cargo.toml` pass (9 tests across library,
CLI binary, integration and doctest targets). It derives candidates from B1
graph JSON via the Rust queue reducer, binds approval to the exact export
SHA-256 and source revision vector, and rejects invalid scope, duplicate
qualified tasks, stale snapshot/revisions, absent operator/G2 approval,
terminal/unknown-status work, and B2-invalid workspace paths. It preserves
`unblocked_unknown` in the capability. `prepare_claim` is a pure validator and
produces the same `ApprovedClaim` used by typed `admit` and the CLI. The
`ozagia-portfolio-admission` command accepts one bounded JSON envelope on stdin
and emits a read-only capability plus exact B2 `QualifiedClaim` JSON on stdout;
it never appends, dispatches, or reserves a host lease. Tests verify success,
artifact-digest refusal and missing-G2 refusal with no stdout on failure.

The CLI's approval booleans and artifact digest are caller-supplied assertions,
not authenticated credentials. A trusted host must authenticate and persist
operator/G2 evidence before using the event. The typed `ClaimJournal` contract
still has no production host binding; CLI output is a proposal, not admission.

Real-plan CLI smoke: the authorized graph was exported with
`.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json
--json`, then classified with the Rust `portfolio-queue`. A proposal for current
candidate `ozma-sdk-coherence:sdk-coherence-01:C0` passed through
`cargo run --offline --locked --manifest-path
rust/noncore/portfolio-admission/Cargo.toml --bin ozagia-portfolio-admission`
and emitted the same graph snapshot, six source revisions, `kind=qualified_claim`,
and capability `readiness=unknown`. An attempted proposal for SDK T2 was refused
because the current graph classifies it as blocked. These are local synthetic
approval inputs only: the CLI writes no journal, and neither proposal grants a
worker or host lease.

Current adjacent offline checks pass: portfolio-queue 2, portfolio-view 5,
route-policy/MR1 16, and external B2 Linux claim harness 6 via
`TMPDIR=/tmp cargo test --offline --locked --manifest-path
/applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml`.
A disposable `/tmp/ozagia-admission-b2-integration` harness compiled this
adapter and the actual sibling B2 crate by local path and passed three tests:
typed `QualifiedClaim` decode plus append/replay, stale revision refusal with
zero appended events, and exact lost-reply retry deduplicated to one event.
The harness is not committed and performs only private temp-directory journal
writes. Admission path tests now match B2's cross-platform canonical rules,
including Windows-forbidden punctuation and reserved device stems.

The B2 README documents the atomic `QualifiedClaim` event, exact-event
idempotency, and six acceptance cases. Its `FileJournal` remains a disposable
contract, not production authority. The adapter deliberately does not depend on
a sibling checkout path, and no concrete production host binding, SDK shared
host lease, dispatch, live coordination, or production graph write is
established. Operator/G2 approval and exact graph-artifact digest also must be
persisted/verified by an authorized host channel; those fields are not carried
by B2's event. B3 coordinator admission and B5 restart/transfer remain gated.


MR0 handoff: B4 should record role and selected route, attempt/phase, provider
outage/cancellation, token/time/cost receipt (including unknown cost), and
independent verdict corrections as bounded events with stable event IDs. Replay
must deduplicate events and preserve failed-attempt cost. The Astra-only-for-
design preset is optional; model routes remain user-configurable. No provider
rule is hardcoded, and no live model call is part of this checkpoint.

## First workload and rollout

### 18 December priority: one real eligible task

Checkpoint `11d080ad` recorded 127 rows, 67 blocked and 60 unknown. No
candidate was eligible. These are snapshot counts, not completion counts.
Prioritize the following over further isolated parser or diagnostic changes:

1. Choose an existing, unclaimed, dependency-ready task in the authorized
   manifest. Prefer a bounded SDK or Ozagia verification task. Trace its exact
   source pin, owning plan, prerequisite evidence and CI provenance. Identify
   the smallest missing evidence and its owner. Use an isolated clean checkout
   where appropriate. Never edit readiness, substitute a local pass for required
   CI or drop a dependency to manufacture a candidate.
2. Re-export and run the Rust queue on those same bytes. Record the task ID,
   digest, eligibility or specific remaining refusal. Recheck an unrelated edit
   and a changed prerequisite. Keep impact links distinct from dependencies.
3. Join admission to the actual B2 journal API in an offline integration check.
   Verify one owner across contention, restart, revocation and a lost reply.
   Match OzmaOS lease identity and fencing requirements with the host owner.
   The independently implemented Rust reader should verify the recovered
   outcome against the same journal cursor without becoming another writer.
4. Only after accepted authority, host lease, G2 and explicit live approval,
   demonstrate producer, independent verification, newly eligible dependent and
   restart without a second effect. Until then, report the first unmet boundary
   and owner. Fixture success cannot qualify live dispatch or retire incumbents.

Start with SDK interface intent I0/I1/T0 → controller I3, OzmaOS I4, media I5
and Ozagia T2/T3. Model these as impact links; import actual blocking edges
from the owning plans. Trace one changed predicate to each affected consumer,
its exact checkout, accepted evidence and outstanding proof. Include both
historical SDK pins and candidates. Demonstrate that an unrelated media fixture
remains eligible while ABI-dependent Rust work stays gated. Treat external
workers as observed only; no scraping or control of their sessions.

Track verified outcomes per elapsed hour, first-pass checks, failed/cancelled
attempts, context refreshes, actual cost when known, interventions, time to
resume and unresolved work. Compare matched tasks with the same model, inputs,
budgets and checks. Any duplicate effect, leaked scope, lost draft or false
acceptance fails the trial. On rollback stop new claims, reconcile outstanding
effects, fence the old owner, export the last verified brief and explicitly
return ownership. Never have Ozagia replace its running supervisor in place.
Keep the previous known-good executable and journal reader available.
