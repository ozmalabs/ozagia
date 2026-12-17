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

Reserve Astra for explicit design work: architecture, new contracts and
trade-offs that change an accepted design. Coordination must work with Astra
disabled. Compute readiness, ownership, budgets, retries and evidence checks
in code. Use a configured non-Astra model only where language interpretation
or summarization is needed. Implementation and review use their own non-Astra
routes. Apply this policy through Ozagia's model registry, not provider IDs
hard-coded into the scheduler. Retries and fallback must respect the same roles.

When a task needs design, open a linked decision with the question, constraints,
options and affected graph revisions. Route only that bounded request to Astra.
Return the decision to the shared graph; it does not grant execution authority.
If unavailable, park the decision and continue independent work.

B3/B5 acceptance: with Astra absent, replay scheduling, handoff, interruption,
verification and reporting with zero Astra requests. Then inject one design
question and verify only its design step targets Astra. Record role, route,
reason and actual usage per attempt, including failures. Use scripted providers.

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

| ID | Needs | Owner and proof required |
|---|---|---|
| B0 | — | Bootstrap: inventory actual commands, tools, writers and gaps at pinned revisions. Produce an explicit local portfolio manifest and dry-run import. No inferred sibling membership. Preserve plan IDs, rejected rows and unknown dependencies; repeat import is stable. |
| B1 | B0 | Bootstrap: read-only graph and CLI/JSON brief. Two clients agree on owners, blocked work, critical path and impact of an SDK change. Test dirty siblings, stale CI, revoked scope, cycles and missing members. Show real portfolio coverage and omissions. |
| B2 | B0 | Rust migration: D5/D6/C1 journal contract and disposable replay tests. Preview → expected revision → one receipt. Two competing claims, overlapping paths across worktrees, expiration, cancellation, lost reply, duplicate import and crash recovery. Existing mesh leases are advisory, not enforcement. |
| B3 | B1,B2,G2 for writes | Bootstrap + migration: one local coordinator owns admission. Ready queue by blockers, dependencies, budget and capacity. Fence each effect by scope, epoch and revision. Persist intent before dispatch. Reconcile uncertain outcomes; never retry blindly. Demonstrate pause, steer, resume, revoke and independent work while blocked. |
| B4 | B1 | Agent integration: exercise the existing native loop with scripted provider and tools. Inspect, plan, edit via preview/base hash/transaction, test, repair, checkpoint and review a disposable repo. Interrupt during a tool call; recover with no repeated effect. Record model, tool and time costs including failures. |
| B5 | B3,B4 | Bootstrap: two native workers and independent verifier complete a producer/consumer change. Serialize conflicting writers, permit disjoint work, reject stale test results and self-approval. Restart coordinator mid-run; second client resumes from graph alone. CLI first; existing terminal/web clients read the same journal. |
| B6 | B5, operator-approved live pilot | Portfolio owners: observe all lanes, then transfer one bounded SDK task, one consumer, then media, controller, OS and Ozagia self-maintenance. Require one active owner per scope, an explicit release/claim handshake and rollback drill per lane. Verify a complete run without external harness processes. |

## First workload and rollout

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
