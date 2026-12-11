#!/usr/bin/env python3
"""Compile eval for the instruction-IR L2 model: prose -> instruction map, on held-out IFEval.

For each sampled test prompt, the model gets the same two messages the trainer used (the compile
system message and the prompt). Decoding is greedy. Each reply is scored by
``ozagia.eval.instruction_ir_l2_data.score_compile_output``: JSON validity, strict and proposal
schema validity, the closed verifier vocabulary (invented-verifier errors), and lexical recall of
the gold constraints (I1's matcher, threshold 0.5). ``accepted`` is strict validity and the
vocabulary together.

The sample is drawn from the ``test`` split of the built dataset with a fixed seed, so the same
prompts are used for a base model and for an adapter.

``--rescore OLD.json`` scores the replies saved in an earlier result file with the current scorer.
It loads no model, so earlier runs can be compared under the current rules.

Eval-only: needs torch and transformers for generation. The core ozagia code needs only the stdlib.
"""
from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path


# Thinking stays off, as in training (train_lora.py uses the same option).
CHAT_KWARGS = {"enable_thinking": False}


def test_prompts(dataset_dir: Path, n: int, seed: int, split: str = "test") -> list[dict]:
    """A seeded sample of compile records from one split. Only IFEval prompts are scored."""
    recs = [json.loads(line) for line in (dataset_dir / f"{split}.jsonl").read_text(
        encoding="utf-8").splitlines() if line]
    recs = [r for r in recs if r["task"] == "compile" and r["source"] == "ifeval"]
    recs.sort(key=lambda r: r["id"])
    return random.Random(seed).sample(recs, n) if n < len(recs) else recs


def summarise(results: list[dict], **meta) -> dict:
    """Counts and means over scored replies. ``meta`` is copied in first."""
    n = len(results)
    recalls = [r["recall"] for r in results if r["recall"] is not None]
    return {
        **meta,
        "prompts": n,
        "json_valid": sum(r["json_valid"] for r in results),
        "strict_valid": sum(r["strict_valid"] for r in results),
        "proposal_valid": sum(r["proposal_valid"] for r in results),
        "accepted": sum(r["accepted"] for r in results),
        "invented_verifier_maps": sum(1 for r in results if r["invented_commands"]),
        "invented_verifier_commands": sum(len(r["invented_commands"]) for r in results),
        "check_commands": sum(r["check_commands"] for r in results),
        "unverified_nodes": sum(r["unverified_nodes"] for r in results),
        "recall_mean": sum(recalls) / len(recalls) if recalls else None,
        "matched": sum(r["matched"] for r in results),
        "gold_constraints": sum(r["gold_constraints"] for r in results),
        "completion_tokens_mean": (sum(r.get("completion_tokens", 0) for r in results)
                                   / max(1, n)),
    }


def rescore(old: Path, out: Path) -> dict:
    """Score the replies in an earlier result file with the current scorer. No model."""
    from ozagia.eval import instruction_ir_i1 as i1
    from ozagia.eval import instruction_ir_l2_data as l2

    prior = json.loads(old.read_text(encoding="utf-8"))
    rows = {r["key"]: r for r in i1.load_ifeval()["rows"]}
    results = []
    for rec in prior["results"]:
        score = l2.score_compile_output(rows[rec["ifeval_key"]], rec["reply"])
        results.append({**{k: rec[k] for k in ("id", "ifeval_key", "reply") if k in rec},
                        "completion_tokens": rec.get("completion_tokens", 0),
                        **score})
    meta = {k: prior["summary"][k] for k in ("base", "adapter", "split", "seed",
                                              "max_new_tokens") if k in prior["summary"]}
    summary = summarise(results, rescored_from=str(old), **meta)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2,
                              ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", help="base model directory or HF id")
    ap.add_argument("--adapter", type=Path, default=None, help="LoRA adapter directory")
    ap.add_argument("--dataset", type=Path, help="dataset directory from the builder")
    ap.add_argument("--split", choices=("test", "validation"), default="test",
                    help="test for reporting; validation for checkpoint selection")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261215)
    ap.add_argument("--max-new-tokens", type=int, default=1536)
    ap.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--rescore", type=Path, default=None,
                    help="rescore the replies in an earlier result file (no model)")
    ap.add_argument("--out", required=True, type=Path, help="result JSON")
    args = ap.parse_args(argv)

    if args.rescore:
        print(json.dumps(rescore(args.rescore, args.out), indent=2))
        return 0
    if not args.base or not args.dataset:
        ap.error("--base and --dataset are required unless --rescore is given")

    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    from ozagia.eval import instruction_ir_i1 as i1
    from ozagia.eval import instruction_ir_l2_data as l2

    torch.set_num_threads(args.threads)
    dtype = torch.float32 if args.device == "cpu" else torch.bfloat16
    rows = {r["key"]: r for r in i1.load_ifeval()["rows"]}
    prompts = test_prompts(args.dataset, args.n, args.seed, args.split)

    tok = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForCausalLM.from_pretrained(args.base, dtype=dtype).to(args.device)
    if args.adapter:
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, str(args.adapter)).merge_and_unload()
    model.eval()

    results = []
    started = time.time()
    for rec in prompts:
        msgs = rec["messages"][:2]
        text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True,
                                       **CHAT_KWARGS)
        inputs = tok(text, return_tensors="pt", add_special_tokens=False).to(args.device)
        t0 = time.time()
        with torch.no_grad():
            out = model.generate(**inputs, max_new_tokens=args.max_new_tokens, do_sample=False,
                                 pad_token_id=tok.pad_token_id or tok.eos_token_id)
        new = out[0][inputs["input_ids"].shape[1]:]
        reply = tok.decode(new, skip_special_tokens=True)
        score = l2.score_compile_output(rows[rec["ifeval_key"]], reply)
        results.append({"id": rec["id"], "ifeval_key": rec["ifeval_key"],
                        "completion_tokens": int(new.shape[0]),
                        "latency_s": round(time.time() - t0, 1), "reply": reply, **score})
        print(json.dumps({k: results[-1][k] for k in ("id", "strict_valid", "accepted",
                                                       "invented_commands", "recall",
                                                       "completion_tokens", "latency_s")}),
              flush=True)

    summary = summarise(
        results, base=args.base, adapter=str(args.adapter) if args.adapter else None,
        split=args.split, seed=args.seed, max_new_tokens=args.max_new_tokens,
        wall_s=round(time.time() - started, 1))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "results": results}, indent=2,
                                   ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
