# Judging progress and recovering from an impasse

**Status:** draft investigation. [Research and incident history](../research/lateral_recovery.md).

Ozagia should help an agent notice when its work has stopped advancing the
user's goal and change course on its own when it can. That judgement belongs
in ordinary work, including planning, before anything has failed.

In `../ozmaos`, about 25 hosted CI runs varied details of the same Windows
launch strategy. The errors changed while the workload still failed to reach
Running. Research eventually suggested a test of console ownership. Could
the agent have recognised earlier that another parameter change was unlikely
to explain the failure? What evidence was available to it then?

## Can ozagia recognise diminishing progress?

Progress can mean delivering part of the requested outcome, ruling out a
credible explanation, or discovering a constraint that changes what is worth
trying. Even a passing check tells us little if it exercises something the
user doesn't need.

Consider two runs that fail at the same gate. In one, the result rules out
an explanation and makes the next test more informative. In the other, all
the remaining explanations predict the same failure. In that case improving
the observation itself may be worth more than another run.

Explore how much of this distinction an agent can make from existing
evidence. Compare the goal and its rationale with `DevSession` attempts,
goal history, verification logs and edits. Repeated signatures or work on
the same symbols can help locate relevant history. They cannot establish
that the agent is stuck. Missing evidence leaves uncertainty about progress.

Across sessions, the useful memory is what was tried, under which conditions,
what happened and which conclusions still hold. A changed environment or
new evidence can make an old approach worth revisiting. Investigate where
the existing handover loses that context before adding more state or asking
agents to fill in more fields.

## Can ozagia help an agent reconsider its approach?

A change in aperture can be enough. The agent can widen its view to the
whole system, narrow it to a decisive observation, or look at the same
evidence from another component's perspective. It can do any of these
within the current conversation, keeping what it has learned.

In ozmaos, “Which launch parameter should change?” keeps attention on the
launcher. “What has to happen between process creation and the service
reporting Running?” brings the workload and its environment into view.
“Who owns the console at startup?” focuses on one testable relationship.
These are different ways to look at the incident. The agent can move
directly to whichever question the evidence makes useful.

Give the working agent access to evidence that could change its decision.
For example, a handover might point out that recent checks all passed on
a substitute implementation while the user's failing path remains untested.
The agent could exercise that path directly. No failed check is needed.

The useful response depends on what stands in the way. An uncertain platform
assumption might warrant consulting documentation. A disputed interpretation
might benefit from an independent reading of the logs. When a cheap local
experiment can settle the question, running it immediately may be best.
Continuing the current investigation can also be the right decision.

Compare ways of making relevant evidence available, including retrieval on
demand and a brief observation through `intent.after`. Test whether unsolicited
prompts help enough to justify the interruption. A suspicion of stagnation
alone gives no reason to block edits or require a new plan.

When the approach changes, preserve the evidence behind the decision in
the existing goal or session history so a later agent can reassess it.

### Limits on autonomy

The agent can change tactics within the user's outcome, permissions, security
boundaries and explicit resource limits. Consider the actual time, spend and
likely information gained from the next action. Respect hard limits even
when another attempt looks promising.

If progress requires a material change of scope or additional authority,
use any applicable prior approval or bring the user a specific decision
with the evidence, recommendation and likely cost. An impasse alone grants
no permission to weaken a constraint or substitute a different goal.

## Does this improve outcomes without disrupting productive work?

Replay the ozmaos history at several points, hiding later evidence. Look for
when the agent could reasonably question the launch assumptions and what
its proposed next action could establish. Check whether the agent can
find a more useful question with the full history still available. Discovering the eventual console
test by name would be a poor measure of judgement.

Pair that case with counterexamples in the [break/fix evaluation](../eval_agent.md).

| Situation | What to look for |
| --- | --- |
| Repeated failures eliminate distinct causes | The agent retains the findings and follows a promising lead. |
| Passing checks cover irrelevant work | The agent reconnects verification to the requested outcome. |
| A new session inherits an inconclusive investigation | The agent uses prior evidence without treating guesses as facts. |
| A dependency changes after an earlier failure | The agent recognises when a retry has become informative. |
| The requested outcome conflicts with a protected constraint | The agent explains the conflict and preserves the boundary. |

Compare ordinary runs with runs that have access to the proposed support
under comparable budgets. Check the user-visible result independently.
Track wasted runs, time, tokens, unnecessary interruptions and abandoned
productive approaches. Examine both missed impasses and false alarms.
A higher rate of strategy changes is ambiguous on its own.

Start with recorded traces and fixtures. Live agent evaluations require
`--live`, `OZAGIA_EVAL_LIVE=1` and a person's approval under `AGENTS.md`.
Use the results to decide which capabilities merit implementation and
whether any intervention should be enabled by default.
