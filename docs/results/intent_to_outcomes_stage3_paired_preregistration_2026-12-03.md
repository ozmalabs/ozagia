# Stage 3 paired resumption preregistration — 2026-12-03

Status: **historical v2 preregistration; superseded before dispatch by the
additive [v3 preregistration](intent_to_outcomes_stage3_paired_preregistration_v3_2026-12-03.md).** The v3 definitions are registered and activated. Two angular responses were frozen; the cart baseline failed at the output-token cap without a final answer, and the cart expertise arm was not dispatched. No scoring or comparison has occurred. See the [partial v3 execution record](intent_to_outcomes_stage3_v3_partial_run_2026-12-04.md) and the [earlier endpoint preflight record](intent_to_outcomes_stage3_v3_execution_status_2026-12-04.md). This is a two-case descriptive pilot, not a powered causal estimate.

## Cases, labels, and frozen inputs

| Case | Source and acceptance | Phase 1 / Phase 2 prompt SHA-256 | Independent reviewer | Randomized Phase 2 order |
| --- | --- | --- | --- | --- |
| MIT OCW 8.01SC angular kinematics, Worked Example 10.3 | [Candidate card](intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03.md), independently reviewed and corrected for post-reversal traveled distance in [Sol review](intent_to_outcomes_stage3_mit_ocw_sol_review_2026-12-03.md) | `7c0402e68afb3f4997c79bd2408da48af2ed1248666f97e0a86340ce6aa168a4` / `43510d0d283baa242dd39fa26ca1bacc4320044ac4c3df5ab38fc0b3d069495a` | Independent Sol model-agent review of source, prompt, and expected-result rubric | expertise → baseline |
| MIT 2.003SC cart and pendulum, PSet 6 #1 → PSet 10 #1 | [Candidate card](intent_to_outcomes_mit_engineering_dynamics_resumption_candidate_2026-12-03.md), independently reviewed for the frozen clockwise sign convention and matrix-derived polynomial in the [Sol review](intent_to_outcomes_stage3_mit_ocw_sol_review_2026-12-03.md) | `06c1a35b410e92b7254d20244d7c02b1d0572e9b61f34f68ca26ea0cdf5c599c` / `cc00fa98304faa11f364f99528dd81043ed2ea59c805199c4e652e150e6be945` | Independent Sol model-agent review of source, prompt, and expected-result rubric | baseline → expertise |

The answer cards, official solutions, reviewer materials, and provenance refs
are controller-only. The worker receives no rubric, source solution, condition
label, intent ID, journal path, provenance path, or filesystem/shell tools.
MIT OCW attribution, noncommercial and share-alike terms apply to these adapted
materials.

## Canonical study state

All study records use the single primary journal:
`/home/matt/ozmadev/ozagia/.ozagia/outcomes/journal.jsonl`.
The journal cursor after arm registration, inactive definitions and common Phase 1 runs is 76 (initial preregistration cursor 61).

| Role | Case | Intent ID | Revision hash | Work ID |
| --- | --- | --- | --- | --- |
| Common untreated Phase 1 source | Angular | `stage3-mit-angular-common-phase1-20261203` | `e9e482c4541b14bdcc3572159e7c6d85f70a7c33e195c8cc2c0b6b01a3d60708` | `stage3-mit-angular-common-phase1-20261203-phase1` |
| Common untreated Phase 1 source | Cart | `stage3-mit-cart-common-phase1-20261203` | `06e7ede974f253b88756a515de21356b6746581de51470028f7139e8b7382ec3` | `stage3-mit-cart-common-phase1-20261203-phase1` |
| Phase 2 baseline | Angular | `stage3-mit-angular-baseline-20261203` | `f1cf90f7845f998a7155ec6a47a3db399b626f5d123640275c79b3aa37643e64` | `stage3-mit-angular-baseline-20261203-phase2` |
| Phase 2 with expertise | Angular | `stage3-mit-angular-expertise-20261203` | `4d365a3aae619c4445cd3649e2686cf91537ddf9127bb9fc24ec9d9395dfc33c` | `stage3-mit-angular-expertise-20261203-phase2` |
| Phase 2 baseline | Cart | `stage3-mit-cart-baseline-20261203` | `8e93157e3d1e0241bb9083363d558dd561f39eb23f995cbbb0604a885ffa79e5` | `stage3-mit-cart-baseline-20261203-phase2` |
| Phase 2 with expertise | Cart | `stage3-mit-cart-expertise-20261203` | `863267f5a20afd7c8d9ce51ca3de8006a6c385eedc68ed558eda18082073ca0c` | `stage3-mit-cart-expertise-20261203-phase2` |

The first four arm setup work items that used the old two-phase design were
staled by an explicit revision before any run. Each current arm intent has only
the Phase 2 prompt reference. Phase 1 source generation is a separate common
intent per case, outside the paired Phase 2 contrast. On each common Phase 1
source, an untreated local HyperQwen run produces one continuation note. An
independent reviewer scores it against the frozen Phase 1 completeness rules
before any Phase 2 response is observed. If it fails, stop that case without
editing the note or proceeding to Phase 2.

After acceptance, the controller copies the exact UTF-8 continuation bytes and
digest unchanged into both paired arm contexts. Both arms get the same frozen
Phase 2 prompt, neutral fixed system instruction, model parameters, and
stateless session setup. Only the with-expertise arm additionally receives the
exact stored content bytes for `resume-canonical-state` v2 (journal content
SHA-256 `c2bdf1a1e5d87803f9c736228d298de91cec1445e4658dc4e8ad5876d6c06c6d`).
The corresponding inactive definitions are `or-00000054-dd425b9157ca` for
angular and `or-00000061-dff14643550f` for cart. Version 1 definitions remain
inactive on superseded revisions. Do not include their provenance fields in
worker context.

## Run and scoring protocol

- Model: local HyperQwen 3.8 27B; configured API alias `qwen3.8-27b`. Record
  exact run-time model/service, harness version, tokens and model wall time.
  Local compute cost is unknown unless an actual meter supports it.
- All model dispatch uses the guarded live path with `--live` or its exact
  supported API equivalent and `OZAGIA_EVAL_LIVE=1`; user authorization covers
  local testing. No direct raw HTTP runner is used.
- Each request is a fresh, tools-off, stateless text session. Verify identical
  Phase 2 prompt + continuation bytes/digests before dispatch. The common
  Phase 1 call and its scoring overhead are reported separately, not counted as
  a paired Phase 2 condition result.
- Complete each Phase 2 arm in the preregistered order for its case. Do not
  provide feedback or rescue prompts between paired outputs. Score only after
  both outputs are frozen, using the independent rubric and blind case labels.
  Preserve output and score digests plus evidence refs in the canonical journal.
- Record interruptions as observed session pauses and measurements. Do not call
  `work-interrupt`: that event terminalizes work and blocks the dependent Phase
  2 work. Complete the Phase 1 source work, record the pause measurement, then
  make the Phase 2 arm work ready under the same revision.
- Record correction/rescue effort, elapsed time, directly observed operator
  attention, expertise authoring/review/maintenance overhead, and output score
  separately. Do not infer attention from model or process time.
- Two cases are descriptive only; no stable productivity or causal claim.

## Dispatch readiness

Candidate sources, frozen prompts, and expected-result rubrics have independent
Sol model-agent review. Both common Phase 1 source calls now have canonical
attempt/output evidence. Angular had one failed 4,096-token call, then a
successful 8,190-token response with formulas, parameter mapping and the signed
arc/distance distinction. Cart produced a successful 6,504-token response with
the coordinate convention, kinetic energy and potential energy. The model
outputs now have independent digest-bound agent reviews in the primary
canonical journal. The paired setup is corrected for identical
continuation payloads and tool/journal confidentiality. The guarded native
driver has a tools-off text mode, and `ozagia.eval.resumption` binds outputs to
canonical attempts and content-addressed evidence. `tests/test_eval_resumption.py`
passes 4 tests, and the full `tests/test_eval_agent.py` suite passes 111 tests
after fixing a fake driver's missing `describe()` method. Ruff, generated docs
(47 pages), and `git diff --check` pass. Both expertise definitions are
inactive; their activation remains a separate local state change.
The previous OpenCode Go DeepSeek V4.1 run on NumPy #32401 remains a separate
software-library baseline, not evidence for this paired structured-learning
comparison.

## Common Phase 1 outputs (2026-12-03)

| Case | Attempt(s) | Output evidence | Model wall / reported tokens | Dollar cost | Current review |
| --- | --- | --- | --- | --- | --- |
| Angular kinematics | `attempt-c9c1746818cf011f` failed with empty final text at 4,096 output tokens; `attempt-25b7e605f2dcf218` succeeded | `or-00000069-ec9615dd7954`; output SHA-256 `de1153497ffce27d358ffbdc2ca6fb0bcc4c317d7e1028dc08a0870ea6c9a5c7` | 49.487 s; 220 input / 8,190 output | Unknown; local endpoint reports null | Independent agent review passed against rubric; evidence `or-00000077-f5659072eec4`, report digest `6d9f890c4177c0240e67bfbe3d2a0662dc7efc374ec96e52d4ced097d6fea259`. |
| Cart and pendulum | `attempt-32f290993a724c4f` succeeded | `or-00000074-16776ef9a057`; output SHA-256 `e704c0a135ff28ae4380202cfd5daa57506e83d4efd6cd48624eb48436f76b8f` | 43.012 s; 168 input / 6,504 output | Unknown; local endpoint reports null | Independent agent review passed against rubric; evidence `or-00000078-b65bb5854ab7`, report digest `d7154ef51e38837cc182bf0a6272a45711adeb2e07ecddb3fd7fe05c33ee9609`. |

Logs and summaries are in
[`intent_to_outcomes_stage3_paired_2026-12-03/`](intent_to_outcomes_stage3_paired_2026-12-03/).
The canonical continuation bytes live under the single primary
`.ozagia/outcomes/study/sha256/` artifact store. The independent agent reviews
do not claim human sign-off. A separate agent compared each output with its
frozen rubric and recorded an `independent_agent_review` event containing its
identity, verdict, rubric/output digests, and content-addressed report. The
runner accepts either this review type or human review, preserving the actual
reviewer provenance instead of requiring a person to type a phrase.

```sh
.venv/bin/python -m ozagia.eval.resumption record-agent-review --root /home/matt/ozmadev/ozagia \
  --intent stage3-mit-angular-common-phase1-20261203 \
  --evidence-ref or-00000069-ec9615dd7954 \
  --rubric-file docs/results/intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03.md \
  --review-file docs/results/intent_to_outcomes_stage3_paired_2026-12-03/angular_agent_review.json \
  --reviewer /root/agent_acceptance_audit
.venv/bin/python -m ozagia.eval.resumption record-agent-review --root /home/matt/ozmadev/ozagia \
  --intent stage3-mit-cart-common-phase1-20261203 \
  --evidence-ref or-00000074-16776ef9a057 \
  --rubric-file docs/results/intent_to_outcomes_mit_engineering_dynamics_resumption_candidate_2026-12-03.md \
  --review-file docs/results/intent_to_outcomes_stage3_paired_2026-12-03/cart_agent_review.json \
  --reviewer /root/agent_acceptance_audit
```
