# Bigville worker and work-management acceptance

## Evidence and scope

Bigville is the working set: patches for real milling evidence validation,
and measurements of why stocked food does not reach every household in the
simulation. No change was adopted into Bigville `main`. A completed runner
milestone means its individually pinned tasks passed; it is not an integration
pass or an adoption decision.

| Surface | Evidence | Limit |
| --- | --- | --- |
| Scoped execution, separate inference and verifier slots, and controller recovery | [Split scheduler qualification](2026-12-09_split_scheduler_qualification.md): isolated local-Qwen candidates; original verifier reattached after `SIGKILL`; dependent admitted after receipt reconciliation | A lost claim fails closed; it is not replayed |
| Task intake, dependency and recovery reporting | Native intent `intent-0a04a659d0f4d3f8`, `/tmp/opencode/bigville-acceptance.u6IKSm` | Each receipt applies to its exact candidate, including inherited dependency patches |
| Longer-running management and handoff | Native intent `bigville-s6t-access-tract`, `/tmp/opencode/bigville-s6t.br0I9k/tract/MANAGEMENT.md`: 15 work items, 13 completed, one budget-censored failure and one waiting review, across controller processes | The three-day timeout is neither a hard-constraint failure nor a pass |
| Research before further tuning | `/tmp/opencode/bigville-s6t.br0I9k/access/comparison.json`: controlled one-day instrumented runs reproduced the previous daily results. Both treatments had 36/43 households without a logged meal; 10 of those 36 nonetheless logged an arrival and successful food fetch | One seed; separate arrival/fetch and consumption records do not establish causality |

## Attribution and open decisions

Worker output consists of isolated candidate edits and worker session records.
Delivery requires an independent verifier receipt; the receipt audit recomputes
the raw candidate, delta, verification log, and policy executable digests.
Operators own intake, policy approval, explicit reconciled retries, independent
research comparisons, and review requests. The research results do not
constitute an adoption decision. `household-evidence-review` and
`access-measurement-review` remain open.

The original extended milling run exhausted its completion-turn budget and
correctly held its posting-turn dependent. The isolated manual integration
patch passed all ten task acceptance checks and 102 focused tests, but is
operator work, not the failed runner's output. Its patch and log are under
`/tmp/opencode/bigville-extended.rMnn2X/continuation-evidence`.

## Reporting repairs

Outcomes prioritizes running and dependency-ready work, displays work totals,
and includes active attempts, failures, and pending decisions in its resume
view. Authenticated Live Runs shows journaled research attempts separately
from dedicated runner phases and independent verification. The split runner
names the specific work and dependency or attempt-limit blocker; the resume
summary now renders the blocked status and explicit operator retry events.

## Fresh milling run

Policy: two inference slots, one verifier slot, at most two attempts per
task. The first completion-outcome and completion-turn candidates passed.
The first source-identities candidate accepted embedded newline; the first
posting-turn candidate changed a diagnostic protected by the regression
suite. Both failures used ordinary exit status 1, not the reserved contract
failure code. The journal did not automatically retry them. Explicit scoped
operator requests requeued both under the same policy. Source validation
passed on generation 2. Posting-turn generation 2 produced no changes
beyond its inherited completion-turn patch, so Ozagia did not launch a
verifier and reported `blocked: work-h: attempt limit reached`. Three of four
tasks are independently verified; the milestone is queued. The prior live
qualification remains the complete milestone and recovery example. No retry
limit was raised to mask the new failure.

The immutable cutoff snapshot for the management tract is
`/tmp/opencode/bigville-s6t.br0I9k/tract/results/journal-through-77.jsonl`
(`0ce4e43b26635cf6b78f004c1cac881c1fc572d1293c1302ec3f7f831f4c1403`).
It matches the original checksum; the live journal subsequently grew as
the access follow-up added evidence.

## Final acceptance checks

- Rechecked the completed qualification manifest (`SHA256SUMS.txt`): timeline,
  native project export, pre/post restart snapshots, relay evidence and test
  transcript all match. Its journal contains three successful task attempts and
  one successful milestone. This run supplies the completed native development
  tract; the fresh run separately exercises operator retries and fail-closed
  handling of an exhausted task.
- Fresh receipt audit: `/tmp/opencode/bigville-acceptance.u6IKSm/audit-final.json`,
  SHA-256 `ba3e1be9e59368e62e9849411e64895fe6972513c98d31d9caa67eca49034271`.
  It checks prerequisite completion times, policy pins, exact candidate bytes,
  patches and logs. The no-edit failure has no verification receipt. The runner
  now distinguishes that condition from an edit outside the allowlist.
  A dedicated regression asserts that no verifier is launched for a no-edit
  attempt and no delivery evidence is fabricated.
- The household access evidence manifest matches, including the Live Runs
  snapshots showing an active follow-up and the terminal history with the
  failed observer attempt and its successful retry.
- 71 runner, verifier, console and return-to-work regressions passed. Ruff
  passed on the affected runtime and reporting files. Bigville `main` remains
  `84850d45bcd916e658751e52d62673208e1e2725`; the original pilot patch checksum
  matches. No cloud inference, push, merge, deployment or adoption approval.

## Posting-turn follow-up

Native project-linked intent `intent-2a3016fb2eb5a382` preserves a reference
to the exhausted tract and uses a separate isolated checkout and fresh policy.
The posting-turn contract adds the legacy missing-completion diagnostic to the
independent verifier's structured cases, without relaxing the required input
validation. All three tasks passed their independent acceptance checks and
102 focused Bigville tests each on their first attempt. The dependent tasks
started after their prerequisites were verified. The milestone completed
with exactly the three task receipts at cursor 37. The original attempt
budget and records are unchanged.

The [receipt audit](/tmp/opencode/bigville-posting-followup.m6houG/audit-final.json)
recomputed the verifier, policy, candidate bytes, patch and log pins. Its
SHA-256 is `36c0d7ef522d813ea4ecd2407715bc652a1721646e4ea7ed7460ce37574398a5`.
The [handoff](/tmp/opencode/bigville-posting-followup.m6houG/resume-final.txt)
shows the controller's completion. Two reporting fixes came from this run:
normal verifier waiting is progress rather than a blocked step, and Live
Runs labels the milestone succeeded while reserving verified for attempts
with their own matching verifier receipt. 48 focused regressions passed.

### Integrated handoff

The operator applied the independently verified A→C→H candidate and the
independently verified source-identities delta to a separate clean worktree.
The network-isolated verifier then passed all four task contracts and all 102
focused tests for each invocation on those exact combined bytes. This is an
operator integration check, distinct from the worker's milestone. Native
evidence records `or-00000038-c2120e606426` and `or-00000039-c2923f260837`
bind the patch and log; the journal is at cursor 39. The
[combined patch](/tmp/opencode/bigville-posting-followup.m6houG/combined-acceptance.patch)
has SHA-256 `d8331403140a3cef437581aa8574e4b03f12575d03225bd313582516fbb944d4`;
the [log](/tmp/opencode/bigville-posting-followup.m6houG/combined-verification.log)
has SHA-256 `24b2c5ab01c059e8a4ab9c92e207cfbcab85e1f30a6bf5843f374046fef91317`.
Bigville `main`, the original pilot patch, and adoption decisions remain unchanged.

### Web workspace rehearsal

Opened the posting follow-up's existing journal in the console and checked it
in desktop Firefox. Live Runs showed three independently verified tasks and a
succeeded milestone, and its goal link returned to the correct project detail.
In a disposable journal at a 390-pixel viewport, checked keyboard navigation,
goal filters, blocked dependencies, catch-up after reload, draft retention and
recovery from a lost submit response using the same request identifiers. A
separate hosted rehearsal showed goal and journal history without write controls.

### Acceptance recheck

| Criterion | Read-only evidence to inspect first |
| --- | --- |
| Intake, scheduling, scoped execution, and independent delivery | [Posting follow-up receipt audit](/tmp/opencode/bigville-posting-followup.m6houG/audit-recheck.json): three passing receipts, exact candidate and policy pins, and A → C → H → milestone order. The operator integration evidence appears separately at journal records 38–39. |
| Recovery and handoff across sessions | [Crash timeline](/tmp/opencode/bigville-split-final.J3gN0P/verified-timeline.json): the first verifier starts before the controller kill and finishes afterward; the original job is reconciled before dependent work starts. [Resumed management summary](/tmp/opencode/bigville-s6t.br0I9k/tract/results/04-resumed-readable.txt) and [Live Runs](/tmp/opencode/bigville-s6t.br0I9k/access/live-runs-final.json) show the separate research history. |
| Escalating repeated tuning to research | [Planner recheck](/tmp/opencode/bigville-s6t.br0I9k/artifacts/acceptance-research-recheck.json): four distinct documented interventions left town food production and survival unresolved. [Matched measurement](/tmp/opencode/bigville-s6t.br0I9k/access/comparison.json): successful food fetch and a logged meal are distinct; this narrows what to measure next without attributing a cause. |
| Blocked work and decisions | [Management handoff](/tmp/opencode/bigville-s6t.br0I9k/tract/results/06-return-to-work.txt) records the censored run and outstanding review; the follow-up measurement also waits for review. No adoption has been approved. |

At cursor 39 the native journal records three successful verifier receipts,
one milestone that aggregates exactly those receipts, and two separately
attributed operator integration artifacts. The receipt audit rechecked the
policy, candidate bytes, patches, logs, and prerequisite order. The combined
patch and log, controller restart manifest, and household access manifest
still match their published hashes. A later regression sweep passed 238
tests covering runner/recovery, Outcomes, console, process planning and the
coordinator service. It also caught and confirmed the fix for a missing
`agent-service` entry in the capability catalogue. The earlier whole-suite
run did not finish within its time budget.

The [posting follow-up journal](/tmp/opencode/bigville-posting-followup.m6houG/state/outcomes/journal.jsonl)
can also be read directly: lines 14–15, 22–23 and 30–31 pair each verifier
receipt with its completed attempt; line 35 references all three receipts;
lines 38–39 attribute integration artifacts to the operator. The
[research journal](/tmp/opencode/bigville-s6t.br0I9k/tract/state/outcomes/journal.jsonl)
records gate requests and waiting decisions at lines 76–77 and 105–106.
