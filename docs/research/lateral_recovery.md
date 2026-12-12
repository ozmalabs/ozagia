# Recovering from repeated failure: people, products and research

**Date:** 2026-12-13. **Scope:** how people, teams, agent products and the
research literature handle work that keeps failing the same way, and what
ozagia should take from them. The plan that follows from this note is
[`docs/plans/2026-12-13_lateral_recovery.md`](../plans/2026-12-13_lateral_recovery.md).

Claims below are the sources' own reported results, paraphrased; they were not
reproduced here.

## The case that prompted this

Between 12 and 13 December 2026, `../ozmaos` pushed about 25 consecutive
speculative commits to `main`, from `5f21d40` to `2a90cd0`. Each commit was
one probe of the restricted-token Windows workload launch, and each one cost a
hosted CI run. The failure log (`docs/failure-log.md`) shows the same gate
outcome every time: Native SCM never observed the workload Running. The error
detail changed between runs: `STATUS_ACCESS_DENIED`, `0xc0000022`, the pipe
closing early, and finally `0xc0000142`.

Every attempt kept the same approach, a service launching the workload with
`CreateProcessAsUserW` under a restricted token, and varied one parameter of
it: a SID, an ACL, or the rights on a window station. The research document
that produced a decisive test, the console-ownership check
(`docs/windows-restricted-workload-startup.md`, `6e81649`), was written last.
The engineering process gained a "Debugging spirals" rule only after the
cycle (`275d2c1`).

Ozagia was not installed in ozmaos. Its existing protections would not have
stopped the cycle anyway:

- `DevSession.max_attempts` is counted per step within one session.
- The push policy protects `main` only through the opt-in hooks.
- Goal history counts identical failing checks (`repeat`) but nothing acts on
  the count.

## People and process

- **Debugging practice.** David Agans' nine rules
  ([poster](https://pages.hmc.edu/harris/class/e11/fall11/lect17.pdf)) include
  "Quit thinking and look" (add instrumentation instead of guessing) and "Get
  a fresh view". They also include "Change one thing at a time". That rule is
  right when a test is cheap. When each test is a 20-minute hosted run,
  following it produces the ozmaos cycle, and independent probes should be
  batched.
- **Medicine.** Croskerry's
  [cognitive forcing strategies](https://pubmed.ncbi.nlm.nih.gov/12514691/)
  treat diagnostic momentum and premature closure as predictable errors. The
  countermeasure is a step taken at a defined trigger, such as deliberately
  listing alternatives. General advice to be careful is not enough
  ([debiasing strategies](https://pmc.ncbi.nlm.nih.gov/articles/PMC3786644/)).
- **Toyota andon.** Escalation runs
  [by the clock](https://www.theleansuite.com/learn/andon). A team leader
  must arrive within a set time. If the problem is not fixed in that time, the
  line stops and the call moves to the next level. Help comes to the problem,
  and the worker does not decide whether to escalate.
- **Incident response.** Google's guidance,
  [as commonly summarised](https://nhimg.org/major-incident-management-guide),
  is to declare an incident when about an hour of focused analysis has not
  solved the problem. It separates the person holding the overall picture
  from the person changing the system.
- **Kill criteria.** Annie Duke's
  [kill criteria](https://coachingforleaders.com/podcast/quit-bad-stuff-faster-annie-duke/)
  pair an observable state with a date ("if X is not true by Y, stop or
  rethink") and are set before the work starts, while judgement is still
  unbiased.
- **Escalation of commitment.** In
  [Staw (1976)](https://gwern.net/doc/psychology/cognitive-bias/sunk-cost/1976-staw.pdf),
  people who were personally responsible for a failing course of action put
  more resources into it, not less. This is the research basis for asking
  whether the goal itself is wrong, and for deciding the alternative before
  the work starts.

## Products

| Product | What it does | Gap for this case |
|---|---|---|
| [OpenHands StuckDetector](https://allhandsai.mintlify.app/sdk/guides/agent-stuck-detector) | On by default. Detects the same action and observation 4 or more times, the same action and error 3 or more times, monologues of 3 or more messages, alternating patterns over 6 or more cycles, and repeated context-window errors. Then it halts. | It compares actions semantically, so it would not fire when every probe differs, as in ozmaos. Its only response is to stop. |
| [Cline MistakeTracker](https://github.com/cline/cline/pull/12355) | Stops after a limit on consecutive mistakes (6 in [issue #10330](https://github.com/cline/cline/issues/10330)). | Its message asks the user to [guide it with a new prompt](https://github.com/cline/cline/issues/12827), which hands the work back to a person. |
| [Claude Code advisor tool](https://code.claude.com/docs/en/advisor) | The working model consults a stronger model before committing to an approach, when an error keeps recurring, or before declaring a task done. The advisor returns a plan, a correction or a stop signal. | The working model decides when to ask, so a stuck agent has to notice it is stuck. The advisor receives the full conversation and inherits its anchor. |
| [VLAA-GUI](https://arxiv.org/html/2604.21375) (research system, GUI agents) | A required loop breaker that forces a strategy change in increasing steps, an on-demand search agent for missing procedural knowledge, and independent checks of completion claims. | Closest to what ozagia needs. The authors note that most anti-loop mechanisms detect only local repetition and lack escalation. In their ablation the loop breaker nearly halved wasted steps for loop-prone models, and the gains varied by model. |
| [pydantic-ai issue #9008](https://github.com/pydantic/pydantic-ai/issues/9008) | Proposes loop detection with configurable recovery strategies. | A proposal only. It shows the field moving from detection to recovery. |

## Research

### Cognitive science: fixation and how impasses break

- **Design fixation**
  ([Jansson and Smith 1991](https://cecas.clemson.edu/cedar/wp-content/uploads/2016/07/9-JanssonAndSmith1991.pdf)):
  designers shown an example solution keep reproducing it. Seeing the current
  approach narrows what gets generated next.
- **Representational change theory**
  ([Knoblich, Ohlsson et al. 1999](https://www.kognition.uni-koeln.de/literature/Knoblich_etal_1999.pdf)):
  an impasse breaks when the solver changes how the problem is represented,
  by relaxing a constraint they had imposed on themselves or by breaking a
  familiar chunk apart. This makes lateral thinking a procedure: list the
  constraints, then relax them one at a time.
- **Incubation**
  ([Sio and Ormerod 2009](https://pubmed.ncbi.nlm.nih.gov/19210055/),
  meta-analysis): setting a problem aside helps, more for divergent-thinking
  tasks and after a longer preparation period.

### Search: restarting beats persisting

- [Gomes, Selman et al.](https://www.cs.cornell.edu/gomes/MYPAPERS/gomes-et-al-jar00.pdf)
  showed that backtracking search often has heavy-tailed run times. Rapid
  restarts remove the long tail and gave speedups of up to two orders of
  magnitude on hard planning, scheduling and circuit-synthesis instances.
  This is why SAT solvers restart.
- Modern SAT solvers keep their learned clauses across a restart. The
  equivalent for an agent is to restart the context but carry over what was
  learned.

### LLMs: why a stuck model cannot fix itself in place

- [Huang et al. 2023](https://arxiv.org/abs/2310.01798): without external
  feedback, LLMs struggle to correct their own reasoning, and correction
  attempts can make results worse.
- [Liang et al., multi-agent debate](https://arxiv.org/pdf/2305.19118v1.pdf):
  once a model is confident in a solution, reflecting on it no longer produces
  new ideas, which the authors call Degeneration of Thought. Their remedy is
  debate between agents.
- [Laban et al. 2025](https://arxiv.org/abs/2505.06120): models make
  assumptions in early turns and do not recover from a wrong turn.
  Performance dropped 39% on average in multi-turn conversations compared
  with single-turn.
- [Chroma, context rot](https://trychroma.com/research/context-rot): all 18
  models tested became less reliable as input length grew.
- [Reflexion](https://arxiv.org/html/2303.11366): written reflections on
  external feedback, kept in memory and carried into the next trial, improve
  later attempts. This is a restart with notes.
- [FrugalGPT](https://arxiv.org/abs/2305.05176v1): a cascade that moves to a
  stronger model only when the cheaper model's answer fails a reliability
  check matched the best single model at up to 98% lower cost.
- Coding-agent behaviour:
  - [A study of 9,374 trajectories from 19 agents](https://arxiv.org/abs/2604.02547v1)
    found tasks with simple patches that every agent failed. The cause was
    gaps in architectural reasoning and domain knowledge, which retrying does
    not fix but research can.
  - [Another study](https://arxiv.org/pdf/2511.00197.pdf) found that failed
    trajectories are longer and vary more than successful ones.
  - [MAST](https://arxiv.org/abs/2503.13657v2) lists step repetition and
    poor verification and termination among its 14 multi-agent failure modes.

## What follows for ozagia

1. **Trigger on meaning, effort and cost, not identical actions.** Trigger on
   the same outcome at the same gate, the same assumption shared by every
   attempt, and the same code being edited. Also apply a clock and spend
   limit, the andon timer or SRE hour. A hosted CI run weighs more than a
   local run.
2. **Restart instead of reflecting in place.** The lateral move runs in a
   fresh context and carries a short record of facts learned so far (the
   SAT-solver and Reflexion pattern), not the transcript. This differs from
   the advisor tool, which passes the full conversation.
3. **Make lateral thinking a procedure.** List the constraints all failed
   attempts share and relax one at a time. Following the fixation research,
   ask for alternatives from the goal and the failure facts first, and show
   the existing attempts only afterwards.
4. **Treat research as its own move.** Many hard failures are knowledge gaps,
   so after repeated failure the first move is to look for information outside
   the current context.
5. **Escalate to help, not to the operator.** Escalation brings in research,
   then a stronger model through a cascade, then a different approach. A
   person is called only when the clock or budget runs out, or a protected
   boundary is involved.
6. **Agree kill criteria when the goal is created.** A goal records the
   condition that would make it wrong and the approved alternative. A change
   of scope then follows a decision the user already made.
7. **Batch probes when tests are expensive.** Change one thing at a time only
   when a test is cheap.
8. **Measure the benefit.** Gains vary by model (VLAA-GUI), so evaluate the
   lateral move with the break/fix agent eval before making it a default.
