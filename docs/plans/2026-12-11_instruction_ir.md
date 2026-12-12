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

| Phase | Scope | Exit |
|---|---|---|
| I0: measure (now) | Instruction map schema v0. A corpus of briefs, each with a hand-written gold IR and probe questions with fixed answers. A live Qwen eval of (a) comprehension, prose versus IR plus primer, and (b) compilation, prose to IR, scored against gold and by round-trip probes. | Recorded in `docs/results/`, with accuracy, token counts and failure examples per arm. |
| I1: SDK schema | An `instruction-map` schema and prose spec in `ozma-sdk` (draft branch), with the SDK's partial-projection rule. | The schema validates the I0 corpus. |
| I2: binding | Ozagia stores instruction maps with goal revisions. Gate and run approvals bind to the IR digest. Briefs are rendered per model level. | No behaviour change for prose-only users. Approvals show the rendered IR. |
| I3: checks | Scope enforcement, verifier coverage and decision-conflict checks run on the IR before dispatch. | Each check has a test that seeds a known instruction defect. |
| I4: dialect | A compact dialect for instruction maps, with a translation table per model family. An L2 probe and acknowledgement for models that speak it. | Measured against I0 on tokens and accuracy. |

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

## Findings so far (I0, I1, I1 control; local Qwen, L1)

The details are in `docs/results/2026-12-11_instruction_ir_i0_qwen.md` and
`docs/results/2026-12-11_instruction_ir_i1_qwen.md`.

- **Reading the map is not better than reading prose.** On IFEval, restating
  the constraints as an explicit list adds +11 points over the prompt alone
  [+3, +19]. Giving the same constraints as a JSON map instead of that list
  adds nothing measurable: −3 [−11, +4]. The earlier gain of the map over prose
  came from the restatement.
- **Qwen can compile prose into a map, but not losslessly.** Audited recall is
  83% (one reviewer, so it needs a second). Some constraints come out
  distorted, and a dropped passage once made the downstream run refuse.
  Answers built from compiled maps trail the plain list by 6 to 9 points.
- **The agent-edit tasks are at ceiling** on Exercism. Prose and the map pass
  equally often and both stay in scope, so harder tasks are needed.

What this means for the plan:

- At L1, the map's value is not comprehension. It is binding, checking,
  inheritance and translation (I2 to I4).
- The best rendering for L0 and L1 models is the map projected to an explicit
  requirements list. That is exactly what the restatement arm measured.
- Model-compiled maps stay proposals that a person confirms, and they are
  checked against the source for omissions and distortions.
- Native "modelese" (L2) needs a model trained to speak it. These results do
  not test that.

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
