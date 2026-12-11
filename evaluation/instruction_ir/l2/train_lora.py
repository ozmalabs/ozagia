#!/usr/bin/env python3
"""LoRA SFT for the instruction-IR L2 compile task. Eval-only: needs torch, transformers, peft.

Minimal standard trainer (transformers + peft + a plain loop), so the recipe does not depend on
the ozma-ai training stack. Core ozagia never imports this file.

Each record in the JSONL is chat ``messages``. Loss is taken on the assistant turn only. The
prompt tokens are masked with -100. Records longer than ``--max-length`` tokens are skipped and
counted, not truncated, because a cut map is an invalid target.

Example (CPU pilot, see docs/results/2026-12-11_instruction_ir_l2_prep.md):

    CUDA_VISIBLE_DEVICES= nice -n 19 python train_lora.py --base <model dir> \
        --train <dataset>/train.jsonl --tasks compile --limit 200 --steps 30 \
        --batch-size 1 --grad-accum 4 --out <state dir>/adapter --device cpu --threads 8
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path


def load_records(path: Path, tasks: set[str], limit: int | None, seed: int) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    rows = [r for r in rows if r["task"] in tasks]
    rows.sort(key=lambda r: r["id"])
    random.Random(seed).shuffle(rows)
    return rows[:limit] if limit else rows


# Thinking stays off in training and in eval (the eval script uses the same option). Templates
# that do not know the option ignore it.
CHAT_KWARGS = {"enable_thinking": False}


def encode(tok, record: dict, max_length: int):
    """Token ids and labels for one record, or None when it is too long."""
    msgs = record["messages"]
    prompt_text = tok.apply_chat_template(msgs[:-1], tokenize=False, add_generation_prompt=True,
                                          **CHAT_KWARGS)
    prompt_ids = tok(prompt_text, add_special_tokens=False)["input_ids"]
    target_ids = tok(msgs[-1]["content"] + "<|im_end|>\n", add_special_tokens=False)["input_ids"]
    ids = prompt_ids + target_ids
    if len(ids) > max_length:
        return None
    labels = [-100] * len(prompt_ids) + target_ids
    return ids, labels


def collate(batch, pad_id: int):
    import torch

    width = max(len(ids) for ids, _ in batch)
    input_ids = torch.full((len(batch), width), pad_id, dtype=torch.long)
    labels = torch.full((len(batch), width), -100, dtype=torch.long)
    attn = torch.zeros((len(batch), width), dtype=torch.long)
    for i, (ids, lab) in enumerate(batch):
        input_ids[i, :len(ids)] = torch.tensor(ids)
        labels[i, :len(lab)] = torch.tensor(lab)
        attn[i, :len(ids)] = 1
    return input_ids, labels, attn


def lr_at(step: int, total: int, warmup: int, peak: float) -> float:
    if step < warmup:
        return peak * (step + 1) / max(1, warmup)
    progress = (step - warmup) / max(1, total - warmup)
    return peak * 0.5 * (1 + math.cos(math.pi * progress))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", required=True, help="local model directory or HF id")
    ap.add_argument("--train", required=True, type=Path, help="train.jsonl from the builder")
    ap.add_argument("--tasks", default="compile", help="comma list: compile, execute")
    ap.add_argument("--limit", type=int, default=None, help="records to use (after a seeded shuffle)")
    ap.add_argument("--max-length", type=int, default=2048)
    ap.add_argument("--steps", type=int, default=None, help="optimizer steps (default: one epoch)")
    ap.add_argument("--epochs", type=float, default=1.0)
    ap.add_argument("--batch-size", type=int, default=1)
    ap.add_argument("--grad-accum", type=int, default=4)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--warmup", type=int, default=5, help="warmup optimizer steps")
    ap.add_argument("--warmup-ratio", type=float, default=None,
                    help="warmup as a share of the total steps (overrides --warmup)")
    ap.add_argument("--save-epochs", action="store_true",
                    help="also save the adapter after each full epoch, in OUT/epochN")
    ap.add_argument("--lora-r", type=int, default=64)
    ap.add_argument("--lora-alpha", type=int, default=128)
    ap.add_argument("--lora-dropout", type=float, default=0.05)
    ap.add_argument("--target-modules", default="q_proj,k_proj,v_proj,o_proj")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--grad-checkpointing", action="store_true")
    ap.add_argument("--out", required=True, type=Path, help="adapter output directory")
    ap.add_argument("--log", type=Path, default=None, help="per-step JSONL log")
    args = ap.parse_args(argv)

    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.manual_seed(args.seed)
    torch.set_num_threads(args.threads)
    dtype = torch.float32 if args.device == "cpu" else torch.bfloat16

    tok = AutoTokenizer.from_pretrained(args.base)
    pad_id = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
    records = load_records(args.train, set(args.tasks.split(",")), args.limit, args.seed)
    encoded, skipped = [], 0
    for rec in records:
        item = encode(tok, rec, args.max_length)
        if item is None:
            skipped += 1
        else:
            encoded.append(item)
    if not encoded:
        raise SystemExit("no records fit max-length")

    model = AutoModelForCausalLM.from_pretrained(args.base, dtype=dtype)
    model.to(args.device)
    if args.grad_checkpointing:
        model.gradient_checkpointing_enable()
        model.enable_input_require_grads()
    cfg = LoraConfig(r=args.lora_r, lora_alpha=args.lora_alpha, lora_dropout=args.lora_dropout,
                     target_modules=args.target_modules.split(","), task_type="CAUSAL_LM")
    model = get_peft_model(model, cfg)
    model.train()
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total_params = sum(p.numel() for p in model.parameters())

    per_epoch = math.ceil(len(encoded) / (args.batch_size * args.grad_accum))
    total = args.steps if args.steps else max(1, round(per_epoch * args.epochs))
    warmup = round(total * args.warmup_ratio) if args.warmup_ratio is not None else args.warmup
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr,
                            weight_decay=0.0)
    log = args.log.open("w", encoding="utf-8") if args.log else None
    print(f"records={len(encoded)} skipped_too_long={skipped} trainable={trainable} "
          f"of {total_params} optimizer_steps={total}", flush=True)

    order = list(range(len(encoded)))
    rng = random.Random(args.seed)
    cursor = 0
    started = time.time()
    for step in range(total):
        for g in opt.param_groups:
            g["lr"] = lr_at(step, total, warmup, args.lr)
        losses = []
        for _ in range(args.grad_accum):
            batch = []
            for _ in range(args.batch_size):
                if cursor >= len(order):
                    rng.shuffle(order)
                    cursor = 0
                batch.append(encoded[order[cursor]])
                cursor += 1
            input_ids, labels, attn = collate(batch, pad_id)
            out = model(input_ids=input_ids.to(args.device), attention_mask=attn.to(args.device),
                        labels=labels.to(args.device))
            (out.loss / args.grad_accum).backward()
            losses.append(float(out.loss))
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        opt.zero_grad(set_to_none=True)
        rec = {"step": step + 1, "loss": sum(losses) / len(losses),
               "lr": opt.param_groups[0]["lr"], "elapsed_s": round(time.time() - started, 1)}
        print(json.dumps(rec), flush=True)
        if log:
            log.write(json.dumps(rec) + "\n")
            log.flush()
        if args.save_epochs and (step + 1) % per_epoch == 0:
            model.save_pretrained(str(args.out / f"epoch{(step + 1) // per_epoch}"))
    if log:
        log.close()
    args.out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(args.out))
    print(f"saved adapter to {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
