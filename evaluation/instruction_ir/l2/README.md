# Instruction-IR L2: training recipe (prepared, not run on GPU)

Plan: [`docs/plans/2026-12-11_instruction_ir.md`](../../../../docs/plans/2026-12-11_instruction_ir.md),
phase I4. Preparation and pilot: [`docs/results/2026-12-11_instruction_ir_l2_prep.md`](../../../../docs/results/2026-12-11_instruction_ir_l2_prep.md).

The goal is a small model that compiles a prose brief into an instruction map natively
(schema `ozagia.instruction_map.v0`, the I0 schema), and that can read a map. Nothing here is
core ozagia code. The training and eval scripts need `torch`, `transformers` and `peft`, which
are not in any ozagia extra. Install them in a separate environment:

```
uv venv --python 3.13 <env>
uv pip install --python <env>/bin/python torch transformers peft accelerate
```

## Files

| file | what |
|---|---|
| `sft_config.json` | candidates (sizes, licences, VRAM), LoRA and optimiser settings, eval gates, GPU hour estimate |
| `train_lora.py` | minimal LoRA SFT loop (transformers and peft); loss on the assistant turn only |
| `eval_compile.py` | greedy compile on sampled test prompts, scored by `ozagia.eval.instruction_ir_l2_data.score_compile_output` |
| `data/train.jsonl`, `data/validation.jsonl` | committed dataset splits (copies of the builder's output; the test split is not committed) |

The builder is `src/ozagia/eval/instruction_ir_l2_data.py`. It writes three JSONL files, one per
split, plus the manifest at `docs/results/instruction_ir_l2_2026-12-11/manifest.json`, which records
every file's sha256, the seeds and the licences.

## Build the dataset

Run from the repository root. The build needs the IFEval rows at the pinned revision. Fetch them
once with the I1 helper (`ozagia.eval.instruction_ir_i1.fetch_ifeval(allow_network=True)`).

```
.venv/bin/python -m ozagia.eval.instruction_ir_l2_data build
```

The output goes to `.ozagia/eval/instruction_ir_l2/dataset/` (gitignored). The build is
deterministic: the same cache gives the same bytes (`test_full_rebuild_gives_identical_bytes_...`).
Every target map is checked when it is built. Compile targets must pass the strict schema and name
only commands in the closed vocabulary (below). Negative targets must pass the proposal schema.

Two kinds of target in train:

- **Positive** (1,602 train records: 1,201 compile and 401 execute, IFEval and synthetic): a strict-valid map. Every
  acceptance node has a verifier, and every `checks[].command` is `ifeval:<id>` or one of our brief
  commands.
- **Negative** (200 compile records, `"negative": true`, source `synthetic_negative`): a synthetic
  prompt with one extra criterion that no check can verify (for example "Include a joke about the
  topic."). The target keeps that criterion as an acceptance node with `verified_by: []`. It is valid
  in proposal mode and fails strict mode with "needs at least one verifier". The record's
  `unverified_criterion` names the criterion. Negatives are train only.

### Closed verifier vocabulary

`checks[].command` may take only these values. The schema does not check commands, so the builder,
`score_compile_output` and the tests all use `invented_commands`.

- The 25 IFEval instruction ids as `ifeval:<id>`, the ids in `IFEVAL_IDS`. These match
  `CONSTRAINT_TEXT` in `instruction_ir_i1.py`.
- The nine commands the six own briefs use, in `OWN_BRIEF_COMMANDS`.

The eval counts an out-of-vocabulary command as an invented-verifier error. A map that has one is
not `accepted`, even when it passes the strict schema.

The test split is not committed. It is the I1 sample of 100 IFEval prompts, and a committed copy
would sit in a repository that a future training run might read. Its hash is in the manifest, so a
rebuild can be checked.

## Pilot 2 (CPU): train and eval after the data fix

Same settings as pilot 1, on the rebuilt dataset. Pilot 1 used the same trainer and the same
20 test prompts, but its data had no negatives and no vocabulary. The adapter goes to a new
directory, so the pilot 1 adapter is kept.

```
export CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 PYTHONPATH=src
M=<snapshot dir of Qwen/Qwen2.5-0.5B-Instruct>
nice -n 19 <env>/bin/python evaluation/instruction_ir/l2/train_lora.py --base $M \
    --train .ozagia/eval/instruction_ir_l2/dataset/train.jsonl --tasks compile --limit 300 \
    --epochs 1 --batch-size 1 --grad-accum 4 --lr 2e-4 --warmup 5 --lora-r 64 --lora-alpha 128 \
    --seed 42 --device cpu --threads 8 --out .ozagia/eval/instruction_ir_l2/pilot2/adapter \
    --log .ozagia/eval/instruction_ir_l2/pilot2/train_log.jsonl
nice -n 19 <env>/bin/python evaluation/instruction_ir/l2/eval_compile.py --base $M \
    --adapter .ozagia/eval/instruction_ir_l2/pilot2/adapter \
    --dataset .ozagia/eval/instruction_ir_l2/dataset --n 20 --threads 8 \
    --out .ozagia/eval/instruction_ir_l2/pilot2/eval_adapter.json
```

To score an earlier result file with the current scorer, without loading a model:

```
PYTHONPATH=src <env>/bin/python evaluation/instruction_ir/l2/eval_compile.py \
    --rescore .ozagia/eval/instruction_ir_l2/pilot/eval_adapter.json \
    --out .ozagia/eval/instruction_ir_l2/pilot/eval_adapter_pilot1_rescored.json
```

## Pilot 1 (CPU, done, superseded by pilot 2): the commands

```
export CUDA_VISIBLE_DEVICES="" PYTHONPATH=src
M=<snapshot dir of Qwen/Qwen2.5-0.5B-Instruct>
nice -n 19 <env>/bin/python evaluation/instruction_ir/l2/train_lora.py --base $M \
    --train .ozagia/eval/instruction_ir_l2/dataset/train.jsonl --tasks compile --limit 300 \
    --epochs 1 --batch-size 1 --grad-accum 4 --lr 2e-4 --warmup 5 --lora-r 64 --lora-alpha 128 \
    --device cpu --threads 8 --out .ozagia/eval/instruction_ir_l2/pilot/adapter \
    --log .ozagia/eval/instruction_ir_l2/pilot/train_log.jsonl
nice -n 19 <env>/bin/python evaluation/instruction_ir/l2/eval_compile.py --base $M \
    --adapter .ozagia/eval/instruction_ir_l2/pilot/adapter \
    --dataset .ozagia/eval/instruction_ir_l2/dataset --n 20 --threads 8 \
    --out .ozagia/eval/instruction_ir_l2/pilot/eval_adapter.json
```

Run both from the repository root. `eval_compile.py` finds the IFEval cache through the current
directory, as the builder does.

## GPU run (not started; needs a window)

Only the RTX 3090 (24 GB) is suitable. The GTX 1660 has about 1 GB free. The shared Qwen service
must be off the 3090 for the window. Identify the 3090 by name with `nvidia-smi -L` and set
`CUDA_DEVICE_ORDER=PCI_BUS_ID` before choosing an index. Do not run on the 1660.

Primary candidate `Qwen/Qwen3-1.7B` (Apache-2.0), arm A (compile only):

```
CUDA_VISIBLE_DEVICES=<3090 index> <env>/bin/python evaluation/instruction_ir/l2/train_lora.py \
    --base Qwen/Qwen3-1.7B --train .ozagia/eval/instruction_ir_l2/dataset/train.jsonl \
    --tasks compile --epochs 3 --batch-size 1 --grad-accum 8 --lr 2e-4 --warmup-ratio 0.03 \
    --lora-r 64 --lora-alpha 128 --lora-dropout 0.05 --max-length 2048 --seed 42 \
    --device cuda --grad-checkpointing --save-epochs --out <state>/l2/qwen3-1.7b-armA
```

`--save-epochs` writes `epoch1`, `epoch2` and `epoch3` under the output directory. Evaluate each
one on the 40 IFEval validation prompts (`--split validation`) to pick the checkpoint. Run the
100 test prompts (`--split test`, the default) once for the report. Test runs are not for selection.

```
<env>/bin/python evaluation/instruction_ir/l2/eval_compile.py --base Qwen/Qwen3-1.7B \
    --adapter <state>/l2/qwen3-1.7b-armA/epoch2 --split validation --n 40 \
    --dataset .ozagia/eval/instruction_ir_l2/dataset --device cuda --out <state>/l2/eval_val_armA_epoch2.json
```

## Gates after training (proposed, not approved)

The gates below are proposed, not approved. The owner should set them before the run.

| gate | measured on | proposed pass | reference (Qwen4-35B, I1/I0) |
|---|---|---|---|
| strict validity (schema and closed vocabulary) | 100 test prompts | at least 95% | 13% strict, 83% proposal (I1, schema only) |
| invented-verifier commands | 100 test prompts | reported, no gate yet | not measured for Qwen4 |
| lexical recall (I1 matcher) | 100 test prompts | at least 42.7% | 42.7% |
| audited recall | 20 maps, two coders | reported, no gate yet | 83.3% (one coder) |
| speaks the map | I0 probes, `ir` reading | at least 79.8% strict | 85.4% (`ir`), 79.8% (`ir_compiled`) |
| restated-list control | I1 requirements list, official verifier | compiled maps within 6 points of gold | 88.0% vs 82.0% strict |

The first row's "strict validity" includes the vocabulary. The eval also reports the schema-only
figure (`strict_valid`), so the numbers can be compared with I1.

The probe gate has a caveat. The model is never trained on probe questions. A pass means the
model read the map in its prompt, not that it learned the probes.

The restated-list control needs a generator. The compiled map is rendered as the I1 `Requirements:`
list, and the generation model writes the answer. The generator is either the trained model or a
frontier model. Using Qwen4 needs the owner's approval, and it is not part of this preparation.

## What the GPU run needs

See `sft_config.json` (`budget_estimate_3090_hours`) and the results document for the window,
VRAM and risks.
