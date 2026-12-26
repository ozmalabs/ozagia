# Adaptive model routing: measured ability, task demand and user choice

The [offline Rust simulator](../../rust/noncore/route-policy/README.md) exercises MR1 and early MR2. [Model defaults](../models.md) describe registry resolution. Keep simulator choices separate from the active backend and its approval checks. No live selection follows from a replay.

Design proposal · 2026-12-17 · [bootstrap B3–B5](2026-12-17_ozma_bootstrap.md).
One configured route is enough. No paid probes, benchmark downloads, training
service, extra model call, embedding store or hand-tuned weights required.
Keep [model graph](../model_graph.md) discovery and compatibility separate
from prediction and dispatch. Existing manual resolution stays available.

## Research translated into decisions

| Evidence | What to borrow or test |
|---|---|
| [IRT-Router, ACL 2025](https://aclanthology.org/2025.acl-long.761/) | Estimate model ability and task difficulty/discrimination in a common space. Compare against simpler per-task rates. Latent axes are not automatically named skills. |
| [From Benchmarks to Skills](https://arxiv.org/abs/2507.20208) and [large-scale factor analysis](https://arxiv.org/abs/2609.36515) | Benchmark columns can be redundant; inferred factors depend on missing-data assumptions. Group correlated evidence, keep unknowns and validate axes on local tasks. |
| [HELM](https://crfm.stanford.edu/helm/), [BFCL](https://gorilla.cs.berkeley.edu/leaderboard.html), [SWE-bench](https://www.swebench.com/), [Terminal-Bench](https://www.tbench.ai/), [METR time horizons](https://arxiv.org/abs/2503.14499) | Seed scenario metrics, function calling, repository repair, terminal execution and task-length sensitivity separately. A human task horizon is not model latency. Preserve scaffold and evaluation version. |
| [RouteLLM](https://arxiv.org/abs/2406.18665), [CARROT](https://arxiv.org/abs/2502.03261) | Use paired preferences for subjective design quality. Predict quality and cost separately so changing price or policy does not relearn abilities. |
| [RouterArena](https://arxiv.org/abs/2510.00202), [LLMRouterBench](https://arxiv.org/abs/2601.07206), [Routing Plateau](https://arxiv.org/abs/2606.07587) | Evaluate across domains and difficulty, including latency. Prompt text misses important information: include graph scope, tool history and verification failures. |
| [ParetoBandit](https://arxiv.org/abs/2604.00136), [ORACLE](https://arxiv.org/abs/2607.22465) | Investigate budget pacing, drift and verifier feedback after offline calibration. Never assume exploration is free. |
| [LiteLLM](https://docs.litellm.ai/docs/routing), [OpenRouter](https://openrouter.ai/docs/guides/routing/provider-selection) | Track rate limits, health, queues, latency and throughput per deployment. A different endpoint serving the same model can have a different user cost. |

## Route the inquiry before choosing a model

Draft acceptance rule, upstream of MR1. The current model scorer handles the
model branch only. Apply Graphic Equalisation (Paper 12, *How to Be Well-Formed*)
at a task boundary or material change, not on every token or event.

1. State the consequence, affected parties, deadline and acceptance evidence.
   Respect explicit means such as independent review, an exact model pin or
   learning a procedure. Separate a policy constraint from an assumed solution.
2. Check authorized evidence for scope, revision, dependencies and freshness.
   If every still-plausible case admits the same proposed response, it is
   sufficient for feasibility. Pairwise overlap is insufficient. Stop if more
   information cannot justify its cost and no other obligation remains. A
   previous verdict cannot substitute for a required new run.
3. Otherwise identify the distinction that would change the choice. Compare
   reuse, deterministic checks, provider observation, a reversible trial,
   clarification, and model assistance. Account for latency, user interruption,
   displaced work and downstream error. Prefer a common acceptable response
   when cheaper than resolving uncertainty. Keep incomparable costs separate.
4. If the question omits a party, history, action or acceptance condition, revise
   the brief with its owner and reassess dependent decisions. Preserve original
   evidence and invalidate affected consent. If unresolved, say what is missing;
   abstention does not itself satisfy a deadline. A model cannot waive policy.
5. Only model work enters the floors below. Preserve all authorization, lease,
   provider and live-driver checks on each applicable path. Astra remains for
   design in the Ozma pilot. Choosing a tool is not permission to run it.

For example, consult the pinned compiler result for a known failure; check the
host authority for current headroom; ask the owner whether playback may pause;
use architecture review to discover missing alternatives. Never ask a model to
invent a host reading. Reuse the task journal for the decision, evidence used,
unresolved distinction and reversal condition. Do not fabricate a model attempt
or count avoided calls as successful model outcomes.

## Four independent records, joined at decision time

1. **Ability** by model revision and execution profile (quantization, reasoning
   budget, harness, tool protocol and context strategy). Each versioned dimension
   has a definition, rubric, direction, scale, estimate, uncertainty, effective
   support, evidence references and freshness. Permit sparse extensions such as
   `implementation.rust.async`; shrink to broader skills until supported.
2. **Demand** by task revision and phase. Derive hard needs and sparse graded
   difficulty, importance and critical minimums from the task template, graph
   dependencies, language, expected tool chain, ambiguity, scope, risk, history
   and acceptance tests. Record origins and allow user correction. Unknown is
   not zero. Split design, implementation and review where outcomes differ.
3. **Availability** by exact deployment, account and shared quota pool: allowed
   locality and data class, context, tools, modalities, readiness, queue, load,
   concurrency, quota remaining/reset, cooldown, failure rate, startup time,
   throughput and end-to-end latency distribution. Qualify local inference and
   helpers all the way through; a loopback proxy alone proves nothing.
4. **Economics** by user and route: marginal cash, included plan units, scarce
   quota, cache reads/writes, reasoning and output tokens, tool calls, local
   energy and device contention where known. Separate invoice cost, optional
   attributed overhead and user-defined quota value. Do not double charge a
   subscription or equate unknown prices with free service.

Initial skill axes: decomposition, architecture under constraints, evidence
retrieval, long-context retention, code comprehension, language-specific edits,
debugging, tool sequencing, instruction adherence, structured output, test
design, regression detection, recovery, calibrated uncertainty and concise
communication. Add domain/modality axes as required. An API accepting tools is
a Boolean capability; choosing the right tool reliably is a measured skill.
Use independent tests for patches, seeded defects for review, verified citations
for research and comparative expert rubrics for design. Do not infer design
skill from test counts. A model cannot grade itself into a better route.

## Two floors: can it solve this, and is the result good enough?

**Possibility floor (before assignment).** Define what counts as a viable
solution to this class and scale of problem, independently of polish. Does
the route have credible evidence that it can find such a solution within the
available context, tools and effort? Record demonstrated, unproven or below
the required capability for this scope, with comparable examples. Passing a
syntax check or supporting a large context window is insufficient. One verified
success demonstrates possibility in that case, not reliable repeatability.
No observed success is not proof of impossibility. An unproven route may be
used for a separately scoped exploratory draft, not silently treated as qualified.

**Output quality floor (set before routing, checked on the artifact).** Define
the intended use, mandatory rubric items and minimum evidence for each. Predict
whether the route can meet that bar consistently, then inspect the actual result
independently. A qualified model can deliver an unacceptable design. Neither
model identity nor a high average waives a failed or unassessed critical item.
Use project defaults for sketches, implementation-ready designs and binding
architecture decisions; never label a sketch as an accepted decision.

For example, a shared graph proposal can support queries across every repository
and thus solve the basic problem. For an implementation-ready design also require
an unambiguous writer per fact, visibility boundaries, recovery after a lost
receipt, compatibility with dirty worktrees and an incremental migration with
rollback. Ask the reviewer to trace a conflicting claim through a crash and
restart. An elegant diagram cannot compensate for an ambiguous second writer.
Use explicit constraints and counterexamples, not similarity to a preferred
answer. Allow novel solutions. Record delayed rework against the design revision.

Keep separate observations for viability `V` and quality `Q` conditional on a
viable result. For a fixed task, route and budget, estimate `P(accepted) =
P(V) × P(Q meets all required criteria | V)` when both are supported. Report
uncertainty and denominators; don't multiply marginal rubric scores. Failed
attempts count toward delivery, even if there is no artifact to grade. Reliability
is the frequency of clearing the floors, not the definition of either floor.

Apply both floors before optimizing cost or speed. If no route qualifies,
explain the gap and offer a smaller scope, a different budget or an explicit
exploratory run. A pin cannot turn an inadequate artifact into an accepted one.
MR1/MR2 replay must distinguish an unproven candidate, a reliable producer of
mediocre designs, an inconsistent producer of exceptional designs and a strong
route whose particular submission fails a critical review. Test that cheap
fallbacks never lower the bar and that a rejected proposal cannot drive execution.

## Cost of error: when will a mistake be caught, and what will depend on it?

Estimate consequences **before** routing, from the pinned dependency graph and
the proposed verification plan. For each credible failure mode, distinguish
the chance of introducing it from the chance that it escapes each check.
Use mutually exclusive first-detection stages (local, CI, integration, after
adoption, unresolved at the planning horizon). A green CI run is evidence only
for properties those checks exercise. A wrong architectural assumption can be
implemented perfectly and pass every test derived from that same assumption.

`expected loss = sum over scenarios P(error) × sum over stages P(first detected at stage | error) × incremental harm at stage`

Use disjoint scenarios or a joint scenario for correlated failures. For unresolved
errors estimate remaining exposure, not zero. Include diagnosis, repair, blocked
work, migration, compatibility and rollback; count each downstream consequence
once, not once per graph path. Separate user cash, engineering time and external
impact. Do not silently monetize harm or double-count retries already priced.
Show ranges, evidence and unknowns, not invented precision. Preserve hard limits
on irreversible or unacceptable outcomes even when estimated probability is low.

For Auto, compare strategies above both floors on delivery cost plus residual
loss in comparable units. Include the cost of additional verification. A review,
prototype or narrower reversible rollout is worthwhile when its expected reduction
in loss exceeds its cost, or when required by policy. For explicit policies show
the trade-off and enforce applicable risk limits. Reassess before downstream
commitment as consumers, rollback options or verification coverage change.

MR1/MR2 paired fixture: hold model error probability constant. Compare a local
typo reliably rejected by CI with a wrong shared identity assumption that passes
producer tests and propagates into controller, OS and media. Show why independent
consumer review before adoption can beat repeated implementation tests. Reverse
the stakes with a throwaway design sketch and a small irreversible data migration:
consequences, not role labels or diff size, should drive scrutiny. Record actual
detection stage and attributable rework as delayed evidence, including near misses.

## Confidence required depends on the decision at stake

Distinguish **reliability** (how often this route clears the quality bar on
comparable work), **confidence** (how well the evidence constrains that rate)
and **residual risk** (what harm could still escape the proposed checks).
Confidence belongs to a specific claim, task population and execution profile,
not to a model globally. Self-reported certainty is not independent evidence.
High confidence in poor performance rules a route out.

Derive assurance defaults from the consequence of the **next commitment**.
The same proposal can be suitable for exploration but insufficient to freeze
an SDK contract. Before ranking by speed or cost, apply the following:

1. State the required acceptance rate and evidence standard for this use.
   Compare a conservative lower bound on acceptance with the required rate.
   Report the estimate, interval method and level, relevant independent support,
   comparable failures, freshness, missing dimensions and distribution shifts.
   Check critical skills separately; plentiful edit evidence cannot establish
   architectural judgment. If multiple bounds support one joint claim, use a
   joint assessment or adjust for multiplicity.
2. Separately bound consequential escapes under the proposed checks. For each
   critical harm, compare a conservative upper estimate of its probability with
   the permitted exposure and consider severity even for rare outcomes. Include
   uncertainty about detection, common blind spots and downstream adoption.
   Do not infer escape risk from `1 - acceptance`: a rejected draft may be
   harmless; an accepted design may conceal a flaw. No observed escapes does
   not imply zero risk, especially before downstream outcomes have matured.
3. Return `eligible`, `insufficient evidence`, `below floor` or `risk exceeds
   limit`, with the binding reason. If the estimate looks good but uncertainty
   spans the threshold, identify the cheapest evidence that could resolve it:
   a matched trial, consumer prototype, independent counterexample or rollback
   rehearsal. Prefer reversible work while uncertain. A better model is not
   the only remedy. Reassess before adoption; do not block unrelated work.

MR1/MR2 fixture: two routes have 19/20 and 950/1000 accepted outcomes. For
independent matched binary trials, one-sided 95% Wilson lower bounds are 80.4%
and 93.7%. At an illustrative 90% required rate only the second clears the
reliability evidence gate. Neither result alone establishes acceptable escape
risk. Repeat with 1,000 retries on one task, a changed model revision and a
reviewer sharing the author's assumptions. Do not reuse the independent-trial
bound for clustered, weighted or shifted data. Check interval coverage against
later outcomes by risk tier and flag overconfidence. Keep technical thresholds
in policy defaults rather than requiring users to set statistical parameters.

## Policy without mandatory configuration

Expose Auto, lowest cost, fastest delivery, highest verified quality, local only,
and a model picker. Local only is also a composable constraint. Auto should
work from registered routes and task defaults alone. Illustrative UI choices,
not current config syntax:

| Choice | Semantics |
|---|---|
| Auto | Apply task acceptance floors and budgets, discard dominated options, rank expected verified utility with versioned defaults. Avoid switching for negligible gain. |
| Lowest cost | Minimize expected user cost to acceptance, including failures, rework and fallback. Respect minimum quality and deadline. |
| Fastest delivery | Minimize predicted completion time including queue, retry, verification and critical-path contention. Expose tail risk. |
| Highest quality | Maximize calibrated acceptance probability within hard limits. |
| Local only + fastest | Exclude external routes and remote helper calls before ranking. Queue or report a reason if none fit. |
| Task type override | Pin or prefer a route, or change objective per phase/class. Example preset: Astra pinned for design and excluded elsewhere. |
| Override all | Lock all inference tasks to one model or deployment, including classification and review. Do not silently fall back. An independent-review constraint may therefore block a run. |

Intersect non-overridable grants, disclosure restrictions, explicit locality,
provider allowlists, compatibility, review independence and hard budgets first.
Then global lock > individual task > task type/phase > project > user default.
Show shadowed rules. Distinguish `pin` from `prefer`; preference permits a
reported fallback. Unknown required compatibility or unbounded spend under a
hard cap blocks dispatch. Cold-start estimates may rank eligible routes but
cannot certify an evidenced minimum. Explain blocked choices and next reset.
No policy overrides an execution gate or manufactures a grant.

## Learn from outcomes, not just traffic

Append a scoped event at decision, start, finish, verification and later
rejection/reopen. Join by task revision, attempt, phase and route ID. Include
graph snapshot, candidate exclusions, predicted values, policy and estimator
versions, selection probability if randomized, token breakdown, measured timings,
user cost, independent verdict, failure category and intervention. Store evidence
links, not prompts or secrets. Dedupe by event ID; superseding verdicts replace
the credited observation on replay. Never erase failed-attempt cost. Share
aggregates only within permitted scope. Allow inspection, export, reset and
freeze. Log unavailable measurements as unknown.

**Cold start:** import optional benchmark results as weak, source-labelled
priors only after matching rubric, model revision and scaffold. Never treat raw
leaderboard percentages as local probabilities. Without comparable evidence,
use a broad prior and the existing capability matcher. Discount correlated
leaderboards and shrink evidence transfer across releases. Keep user preference
separate from measured ability.

**Release discontinuities:** version numbers are identifiers, not distances
in ability space. A minor release can change one skill dramatically or regress
another. Give each resolved revision its own estimates. Transfer family evidence
only where validated for that skill; never cap the difference between siblings.
On an unexplained alias change, keep old receipts with the old identity and
mark the new deployment uncertain until resolved.

Capture user comparisons as scoped, revisable evidence, distinct from a pin
or a verified trial. Record direction, qualitative magnitude, task, comparator,
source and any missing details. A strong report can influence a cold-start
recommendation without inventing a numerical score or extra observations.
Initial Ozma observations (2026-12-17):

- The operator reports a very large advantage for GPT-6.3 Astra over the 6.2
  baseline on architecture. Preserve the baseline label until its exact variant
  is known. Do not extend the advantage to routine coordination or coding.
- The operator reports an unexpectedly large improvement for DeepSeek 1214.
  The exact comparison build and skill scope are unresolved; prioritize a
  matched comparison rather than assigning a boost to every skill.

MR2 regression: replay small version increments with a large design improvement,
flat coordination and a coding regression. Verify that the estimates diverge
independently. Compare architectural proposals blind on the same frozen graph,
constraints and budget; score dependency correctness, trade-offs, migration
feasibility and later rework. Keep subjective preference and downstream evidence
visible separately, including cases where they disagree.

**First estimator:** for binary rubric outcomes use a Beta prior per ability,
task family and difficulty band. For effective successes `s` and failures `f`,
posterior mean is `(alpha + s)/(alpha + beta + s + f)`. Weight by recency,
scope, rubric validity and attribution. Use only tested dimensions; do not
credit every skill on a composite pass. Estimate whole-task acceptance separately.
Bound support per repeated task; keep intervals and sample counts visible.
Provider outage affects availability; runner breakage affects delivery cost;
user cancellation is censored, not incompetence. Preserve separate harness and
model effects. No causal comparison of OMP vs Codex from unmatched CI logs.

**Later challenger:** fit regularized multidimensional item response models
from matched trials. One candidate is `logit P(pass) = intercept + sum_i
discrimination_i * (ability_i - demand_i) + context effects`. Anchor scale
on shared tasks, constrain discrimination and validate named dimensions. Use
noncompensatory gates for essential skills. Deploy only if calibrated held-out
performance improves over the simpler baseline. Prefer interpretable estimates
over unsupported precision. Keep per-request economics out of ability scores.

**Adaptation:** rank bounded plans, not just single calls. For A then B on
verified recoverable failure, expected cost is `C_A + P(retry) * C_B|retry`
including verification and handoff; estimate conditional success, not independent
retries. Compare at the same required success level. Reserve worst-case bounded
exposure against shared budgets atomically before dispatch. Recheck at phase
boundaries, quota reset, outage, repeated failure or changed task scope. Keep
in-flight ownership stable. Reconcile uncertain effects before switching; carry
the verified checkpoint, not hidden conversation state. Route reproducibly for
a pinned snapshot; version tie-breaks and hysteresis.

## Delivery and proof

Additional offline cases for the existing stages: MR0 distinguishes reuse,
deterministic checks, clarification, revised brief and actual model attempts.
MR1 replays fresh vs stale evidence, a mandatory independent rerun, three
pairwise-overlapping action sets with no common action, and a newly discovered
recipient. Verify zero provider calls in preview and no claim of fulfilment for
unresolved cases. MR2 compares against the existing matcher and doing nothing
where admissible; count wrong reuse, missed deadlines, inquiry cost and actual
recipient outcomes separately. MR3 rolls back to explicit selection under the
same hard constraints. These are open gates, not current scorer capabilities.

| Stage | Work | Exit |
|---|---|---|
| MR0 · B4 | Emit route/outcome evidence from scripted native runs; map existing profile fields. | Crash, duplicate, cancellation, corrected verdict and provider outage replay correctly. Single route needs no training. |
| MR1 · B3 | Read-only policy simulator over recorded snapshots, separate from `models.resolve`. | Explain choice, runner-up, cost, confidence, binding rules and exclusions. Test pins, local-only, unavailable route, price change, quota race, deadline and no-fit. No provider calls. |
| MR2 · B5 | Posterior replay, benchmark importer and shadow evaluation. | Same logs yield same estimates. Time- and repository-held-out matched trials against single model, current matcher, cheapest eligible and static role map. Report calibration/Brier score, accepted outcomes, cost per accepted outcome, p50/p95 time, overrides and coverage. Count all failed attempts. |
| MR3 · B6 | Opt-in automatic execution with canary and rollback. | No policy violations; user can pause, lock, inspect or revert. Keep unsupported alternatives unknown. Separate human approval and live-driver gates still apply. |

Observed logs contain outcomes only for selected routes. Never report a
counterfactual win from replay alone. Use consented matched trials, or logged
randomization with overlap and uncertainty estimates. No paid exploration by
default. Test drift after a model alias change, pricing update and provider
degradation. Revert to explicit routing on estimator failure without relaxing
hard constraints.
