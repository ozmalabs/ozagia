# Instructions as an IR (2026-12-11)

## Owner direction

> currently instructions are in prose. what if they were a graph. a functional
> description, not in English, but in modelese. … this was the original
> ozma-ai API work … the API/graph is effectively an IR, but a model can speak
> modelese to itself, and for models that we have translations for we can run
> it through IR, or a model can build the IR which is readable.

The owner also asked to test this with Qwen now.

## Where this comes from

The ozma-ai protocol (`ozma-ai/research/docs/`) already defines the pieces:

- **The axiom** (`foundation.md`): a model call is an instruction to a
  machine, not a conversation.
- **Maps as the IR** (`protocol.md`, `maps.md`). The shim turns client prose
  and code into structured, addressable maps (`§N`, `§N=hash`), and decodes
  the model's structured output back for the client.
- **Capability levels.**
  - **L0:** the model sees only prose that the shim renders.
  - **L1:** the model reads shim-supplied maps, using a schema primer or an
    adapter.
  - **L2:** the model originates maps natively ("modelese").

  The level is negotiated per session, with fallback by type.
- **Dialects and translations.** `dialect_python.md` (Γ_py) and the
  per-language `ozmalib/protocol/ir_maps/*.yaml` files.
- **The SDK rule for lossy projection** (`ozma-sdk/spec/prose/ir-boundaries.md`).
  A translation may be partial, but it must keep what it could not carry
  rather than fill gaps from defaults.

Ozagia already consumes SDK-native maps for repository context (SDK #40).
It does not yet treat instructions the same way. Agent briefs, AGENTS.md rules,
goals and success criteria are all prose.

## Proposal

1. **The canonical instruction is an IR.** An *instruction map* holds:
   - the goal;
   - the scope (write, read-only, forbidden);
   - invariants;
   - decisions (with who made them and what they apply to);
   - acceptance criteria, each with what verifies it;
   - the checks that must pass;
   - open questions;
   - prose leaves for rationale, attached to the nodes they explain.

   It is journaled like a goal revision. Gates, reviews and run approvals bind
   their digest to the IR, not to a prose rendering. An approver then approves
   exactly what will run.
2. **Render per capability level.**
   - L0 models get prose rendered from the IR.
   - L1 models get the IR plus a schema primer.
   - L2 models get their native dialect.
   - Between agents the IR stays as the IR, or goes through a dialect
     translation where one exists.

   A lossy rendering reports what it omitted.
3. **Model-built IR.** A person writes or speaks normally. A capable model
   compiles that into an instruction map. The person reads the faithful prose
   rendering and confirms it, and the confirmation is recorded against the IR
   digest.
4. **Checks run on the IR.**
   - The harness enforces write scope.
   - Every acceptance node must have a verifier.
   - Decisions are checked for conflicts before work starts.
   - Rules inherited from AGENTS.md are nodes, so a brief cannot silently drop
     them.

## Evidence that this matters

The independent reviews of R4b–R6 found about a dozen blocking problems.
Several came from instructions, not code:

- A brief claimed "runs still go through approval gates", and nothing checked
  that claim.
- Two decisions collided: team mode blocked the owner, and a per-gate override
  was escaped by requesting the same work under a new gate ID.
- A reviewer approved one text while another was submitted. That was fixed by
  binding digests, which is the same idea applied to one field.

## Phases

Status as of 2026-12-12, main at `05f8522`.

| Phase | Scope | Exit | Status |
|---|---|---|---|
| I0: measure | Instruction map schema v0. A corpus of briefs, each with a hand-written gold IR and probe questions with fixed answers. A live Qwen eval of (a) comprehension, prose versus IR plus primer, and (b) compilation, prose to IR. | Recorded in `docs/results/`. | **Done** (`8f50d28`). |
| I0b: independent corpora | IFEval (Apache-2.0, reference verifiers vendored): prose, IR, compiled IR and a restated-prose control. InFoBench (MIT) compile recall. Harder Exercism edits with checked constraints. Two blind reviewers for each compile audit. | Results with intervals and inter-rater agreement. | **Done.** I1 (`2107c1c`), control (`04058a4`), second reviewer (`0df419a`), I1b (`3e6dca2`), InFoBench second reviewer (`dc0c66d`), primer v0.2 (`401bc04`, not adopted). |
| I1: SDK schema | An `instruction-map` prose spec in `ozma-sdk`, with the SDK's partial-projection rule. | The schema validates the corpus. | **Draft.** Branch `draft/instruction-map`, prose spec only. No JSON schema file and no PR yet. |
| I2: binding | Ozagia stores instruction maps with goal revisions. Gate and run approvals bind to the confirmed map's digest. Briefs are rendered as requirement lists. | No behaviour change without a map. Approvals show the rendered map. | **Done** (`98a7629`). It has `ozagia.core.instruction_map`, the `instruction.map_set` / `instruction.map_confirmed` events, digest-bound gate and run approvals, the CLI, and the goal panel. |
| I3: checks | Carry a confirmed map forward on revision as a proposal. Site runs use the goal's map. `dispatch_check`: verifier coverage, unknown checks, scope conflicts, decision conflicts, dropped inheritance. | Each check has a test that seeds a known defect. | **Done** (`4dff34b`), except the coordinator (I3c). A revision is carried on the site revise route and on confirm, not on read, because GETs stay read-only. `unverified_acceptance` and `unknown_check` have no decision escape, because a confirmed map must be fully verified. Only the Runs page sends the goal; the Run lens does not yet. Details: `docs/results/2026-12-12_instruction_ir_i3_task_report.md`. |
| I3c: coordinator | The coordinator builds worker briefs from the confirmed map (`brief_for_worker`), records the digest and refuses workers wider than the map's scope. | Worker briefs come from the map, with a test. | **Unblocked.** The coordinator files were committed in `05f8522`. The four changes are listed in `docs/results/2026-12-11_instruction_ir_i2_task_report.md`. |
| I4 / L2: dialect | A model trained to compile and speak the map natively. | Measured against Qwen's I0b numbers. | **Delayed by the owner.** The dataset, LoRA recipe and two CPU pilots are done (`44cc412`). The GPU window waits; the 3090 is held by Qwen4. Open defect: the adapter invents check names. The next step is to put the allowed-check list in the prompt. |

## I0 design

- **Model.** The local Qwen (`qwen4-35b-a3b` through the gateway at
  `127.0.0.1:18020`). Runs are live, with `--live` and `OZAGIA_EVAL_LIVE=1`;
  the owner approved them on 2026-12-11. Calls are sequential with a
  per-call timeout. A run has a call budget and stops when the budget is
  spent.
- **Corpus.** Briefs modelled on the R4b–R6 executor briefs:
  - write scope and forbidden files;
  - owner decisions;
  - invariants such as "fail closed" and "never downgrade";
  - required checks;
  - acceptance criteria.

  Each brief has a gold IR and 10–20 probes with exact answers, for example:
  - "may you edit P?";
  - "which command must pass?";
  - "what does decision D apply to?";
  - "is X refused or allowed?".

  Some probes need two facts combined, for example "an approver under team
  mode starts directly at which level?".
- **Arms.**
  - **prose:** the brief as prose.
  - **ir:** the gold IR as JSON, plus a schema primer.
  - **ir_compiled:** Qwen first compiles the prose brief to IR; a fresh call
    then answers the probes from that IR alone.
  - **compile:** the compiled IR scored against gold for validity, set recall
    and precision on scope paths, checks and decisions, and invariant
    coverage.
- **Scoring.** Exact or set match on the probes. Prompt and completion
  tokens are recorded per call. Every answer is kept for failure analysis.
- **Not in I0:** agent edit runs, which would need the break/fix eval with
  IR-rendered briefs. Those come after I0 shows whether comprehension and
  compilation hold up.

## Findings so far (local Qwen, L1)

The details are in the `docs/results/2026-12-11_instruction_ir_*` reports.

- **Restating requirements helps; the map format does not add to that.** On
  IFEval, an explicit "Requirements:" list adds +11 points over the prompt
  alone [+3, +19]. The same constraints as a JSON map add nothing over that
  list: −3 [−11, +4]. A map Qwen compiled itself trails the list by 6 to 9
  points.
- **Qwen compiles prose into maps with high recall, but distortion depends on
  the corpus.** Two blind reviewers took part on each corpus.

  | Corpus | Audited recall | Distorted | Agreement |
  |---|---|---|---|
  | IFEval | 83% | about 14% | κ 0.81 |
  | InFoBench | 94–97% | 1–2% | 95% raw, κ 0.45–0.51; low prevalence of misses |

  The InFoBench disagreements came from an audit sheet that hid the goal.
  Audit sheets now show it. IFEval's terse numeric and format rules are the
  ones that get tightened or narrowed.
- **Primer v0.2** ("name the artifact in the goal") did not improve anything.
  On InFoBench its precision was lower. v0.1 stays the default.
- **Agent edits do not discriminate yet.**
  - On constrained Exercism tasks, the requirements-list arm passed 10/10 tests
    and 10/10 constraints. Prose and compiled maps scored 9–10 of 10.
  - No run broke scope.
  - With ten tasks, no difference between arms is significant. SWE-bench-style
    tasks are the next step.

What this means:

- At L0 and L1, render the map as an explicit requirements list. The map's
  value is binding, checking, inheritance and translation, not comprehension.
- Model-compiled maps are proposals that a person confirms. They are checked
  against the source for distortion, which matters more than omission.
- Native modelese (L2) needs a trained model and is not tested yet.

## Owner decisions

- **2026-12-11:** instructions as a graph or IR, following the ozma-ai
  protocol. Test with Qwen now; use an independent corpus where possible.
- **2026-12-12:** L2 training is delayed. Any contributor may confirm a map
  proposal. When a goal is revised, its confirmed map is carried forward as a
  proposal. Primer: add the artifact rule, then measure it. It was measured
  and not adopted.

## Next

1. I3c: wire the coordinator to `brief_for_worker`. It is unblocked now.
2. SWE-bench-style agent tasks with checked scope, so the arms can be told
   apart.
3. An SDK JSON schema file for the instruction map, and a PR from
   `draft/instruction-map`.
4. L2, when the owner schedules the GPU window. Put the check vocabulary in the
   prompt first.

## Score omitted and altered requirements

Retain primer v0.1. The [v0.2
comparison](../results/2026-12-11_instruction_ir_primer02_qwen.md) changed
phrasing without improving lexical recall. Show the goal beside the original
request during blinded review. Include negation, exceptions, quantities, ordering
and a later correction that invalidates one instruction.

Compare prose, the projected requirements list and the candidate graph against the
same hidden behavior checks. Report omissions and invented constraints separately
from syntax, token use and compile rate. Keep source spans and unresolved
ambiguity through projection. Require confirmation before a proposal changes
effective instructions.
