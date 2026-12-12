# Lateral recovery from repeated failure

**Status:** draft, not started. **Research:**
[`docs/research/lateral_recovery.md`](../research/lateral_recovery.md).

When work keeps failing the same way, ozagia should change the approach
itself. Detecting the loop and handing it back to a person ("try something
else") wastes the person's attention and is the failure pattern seen in
`../ozmaos` on 12 and 13 December 2026. There, about 25 consecutive hosted CI
runs each varied one parameter of the same restricted-token launch, and the
research that produced a decisive test came last.

Ozagia already has parts of this: `DevSession` attempt accounting, goal
`history` with `repeat` counts, `log_inspect` signature normalisation, research
mode, `[models.tasks]` resolution, outcomes revisions and consultations, and
`intent.after` text injection. None of them acts on repetition across sessions,
and none of them changes the approach.

## Behaviour

1. **Trigger.** The lateral move starts when any of these hold:
   - the same goal criterion or gate has the same outcome for
     `trigger_after` attempts, even when the error text changes;
   - the attempts' recorded hypotheses all share an assumption;
   - the failed attempts edit the same symbols, read from edit records and
     the symbol graph;
   - the step's clock or spend limit is reached. A hosted verification counts
     `hosted_weight` times a local one.
2. **Stop the current line.** New edits on the current attempt line are
   refused until the lateral move records a decision.
3. **Reframe in a fresh context.** A new worker context receives:
   - the goal, its `why`, the intent's requested outcome, and the goal's
     kill criteria;
   - a short record of the facts learned so far: what was tried, what each
     attempt predicted, and what happened.

   It does not receive the transcript or the attempts' code at first. It
   lists the constraints all attempts shared and proposes at least
   `min_routes` routes, each of which relaxes one of those constraints. Only
   then is it shown the existing attempts, to check whether any route was
   already covered.
4. **Research.** A research work item is created from the shared constraints.
   It uses research mode and the harness's web search. Its result is a
   recorded list of ranked explanations and one decisive experiment.
5. **Stronger model.** If the reframe and research do not settle on a route,
   the `[models.tasks] lateral` model gets the same fresh-context packet plus
   the research. It returns a chosen route, a correction, or a
   recommendation to use the goal's kill criterion. It does not edit.
6. **Batch probes.** Candidate routes that can be tested independently are
   tested together in one verification run, such as one CI run with several
   probes.
7. **Choose and continue.** The chosen route is recorded as a decision that
   supersedes the old attempt line, and work continues on it.
8. **Scope.** When the kill criterion is met, or the review concludes the goal
   cannot be met as stated, ozagia applies the alternative recorded on the
   goal at creation. Without a recorded alternative it proposes a narrowed or
   replacement goal and asks.

A person is asked only when:

- the lateral budget is used up;
- the chosen route weakens a protected boundary (`protected_paths`, security
  policy);
- the user-visible outcome would change and the goal has no recorded
  alternative.

When ozagia does ask, it brings a recommended route with its evidence and
cost, not an open question.

## Defaults

```toml
[lateral]
enabled = true            # trigger, refusal and reframe injection; no model calls
trigger_after = 2         # same outcome, with any trigger signal
min_routes = 3
fresh_context = true      # the packet, not the transcript
batch_probes = true
hosted_weight = 3
step_minutes = 60
protected_paths = []
budget = { research = 2, model_calls = 2, minutes = 60 }  # unset: no live calls

[models.tasks]
lateral = ""              # unset: the current model does the reframe
```

Live research and stronger-model calls spend tokens, so AGENTS.md requires
`--live`, `OZAGIA_EVAL_LIVE=1` and a person's approval. Under this plan the
owner approves the `budget` once, in the runner or session policy, rather
than per incident. Without a budget, steps 1 to 3 and 6 to 8 still run with
the current model, and steps 4 and 5 are reported as unavailable.

## Work items

### L1. Trigger signals and the cross-session failure record

- `.ozagia/failures/` keyed by goal criterion or gate, with the normalised
  error signature (`core/log_inspect.py`) as secondary detail. Counts survive
  across sessions.
- `DevSession` (`core/session.py`): after a failed verification, an `attempt`
  must carry `hypothesis` and `expected`, and the next verification records
  whether the prediction held. Verifications gain `env: local | hosted`.
- Same-code signal from edit records joined to the symbol graph.
- Goals (`core/goals.py`): the existing `repeat` count feeds the trigger.
- New `next_action()` result `lateral` in `scripts/dev_session_workflow.json`.

Acceptance: a fixture reproducing the ozmaos sequence fires the trigger on the
second same-outcome failure although every error text differs. Two sessions
on the same goal share the count. A failure with a different outcome does not
fire it.

### L2. Reframe packet and injection

- Build the fresh-context packet from the goal, kill criteria and attempt
  record. Bound its size and exclude transcripts.
- Inject the reframe through `intent.after` (`src/ozagia/intent/__init__.py`)
  so a working agent in Claude Code, Kiro or OpenCode sees it in its next
  tool reply.
- Refuse edits on the superseded attempt line until a decision is recorded.

Acceptance: the injected text names the shared constraints and asks for
routes before showing attempts. Edits are refused until a decision, and are
accepted afterwards.

### L3. Kill criteria on goals

- Goals gain optional `kill` (an observable state plus an attempt, time or
  run limit) and `alternative` (the approved replacement goal or narrowing).
- Goals gain `superseded_by` and a `revised` history event. Link to outcomes
  `revise_intent` where the goal belongs to an intent.

Acceptance: meeting a kill criterion supersedes the goal with its alternative
without asking. A goal without an alternative produces a proposal and asks.

### L4. Lateral controller in the runner

- `harness/project_runner.py` and outcomes: on the trigger, create research
  and lateral-review work items, run them within the approved budget, and
  start a new attempt generation on the chosen route instead of stopping for
  `retry`.
- Record each step's cost against the budget.

Acceptance: with a stub model, a failing task produces a research item, a
review and a new generation on a different route, and stops at the budget.

### L5. Stronger-model review

- Resolve `[models.tasks] lateral` with `core/models.py`. Send the packet and
  research to that model and accept only a route, a correction or a
  kill-criterion recommendation.

Acceptance: an unconfigured `lateral` model skips the step and reports it. A
response that proposes an edit is rejected.

### L6. Batched probes and hosted evidence

- Allow several probes in one attempt when they are independent.
- Read hosted CI results from a supplied file (`gh run view --json` output)
  as verification evidence. Ozagia reads the file and runs nothing.

### L7. Evaluation

- Run the break/fix agent eval (`docs/eval_agent.md`) with and without the
  lateral move, including tasks whose obvious approach cannot work. Compare
  success rate, attempts, wall time and tokens. Only make the model and
  research steps default when the eval shows a gain.

## Order

L1 and L2 first: they give most of the benefit and make no model calls. Then
L3, L4 and L5, then L6 and L7.

## Open questions

- Should `trigger_after = 2` hold for cheap local tests, or should local and
  hosted runs have separate thresholds?
- Who may record a goal's `alternative`: only a person at creation, or also a
  model with confirmation?
- Does the reframe run in a new session of the same harness, or always
  through ozagia's native loop?
- How should the lateral move interact with the context-continuity handover
  (`2026-12-11_context_continuity.md`), which already carries failed
  approaches worth avoiding?
