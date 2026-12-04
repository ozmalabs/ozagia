"""Run the frozen elevator exercise on local HyperQwen with GPU telemetry.

Requires --live and OZAGIA_EVAL_LIVE=1. Appends one intent and running attempt
to the existing isolated canonical outcomes journal, then stores a sanitized
model response and sampled RTX 3090 board-power readings for independent score.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ozagia.core.outcomes.store import OutcomeStore


HERE = Path(__file__).resolve().parent
PROMPT_PATH = HERE / "problem-37-prompt.txt"
JOURNAL_ROOT = HERE / "run-store"
OUTPUT_PATH = HERE / "problem-37-run.json"
API_URL = "http://127.0.0.1:18020/v1/chat/completions"
MODEL = "qwen3.8-27b"
PROMPT_SHA256 = "8ad61c7fd9db8b6dbea76e58ee527b621327ebe063379625a6d3236aeb280c1b"
INTENT_ID = "openstax-up1-ch6-p37-local-20261203"
WORK_ID = "openstax-up1-ch6-p37-answer"
ATTEMPT_ID = "openstax-up1-ch6-p37-hyperqwen-01"


def gpu_sample() -> tuple[float, float] | None:
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=index,name,power.draw,utilization.gpu",
         "--format=csv,noheader,nounits"],
        check=True, capture_output=True, text=True, timeout=3,
    )
    for row in result.stdout.splitlines():
        fields = [item.strip() for item in row.split(",")]
        if len(fields) == 4 and fields[1] == "NVIDIA GeForce RTX 3090":
            try:
                return float(fields[2]), float(fields[3])
            except ValueError:
                return None
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true",
                        help="confirm one local model inference")
    args = parser.parse_args()
    if not args.live or os.environ.get("OZAGIA_EVAL_LIVE") != "1":
        parser.error("requires --live and OZAGIA_EVAL_LIVE=1")
    if OUTPUT_PATH.exists():
        parser.error(f"refusing to overwrite existing response: {OUTPUT_PATH}")

    prompt = PROMPT_PATH.read_text(encoding="utf-8").rstrip("\n")
    digest = hashlib.sha256((prompt + "\n").encode()).hexdigest()
    if digest != PROMPT_SHA256:
        parser.error("frozen prompt digest does not match its registration")
    key = (Path.home() / ".config/opencode/hyperqwen-api-key").read_text(
        encoding="utf-8").strip()
    if not key:
        parser.error("local HyperQwen key file is empty")

    JOURNAL_ROOT.mkdir(parents=True, exist_ok=True)
    store = OutcomeStore(JOURNAL_ROOT, actor="structured-task-runner")
    submitted = store.submit_intent(
        "Solve the frozen OpenStax University Physics Chapter 6 problem 37",
        criteria=[
            "derive the first-phase cable tension",
            "derive the constant-velocity cable tension",
            "derive the third-phase cable tension",
            "compute the total upward displacement",
            "compute the final velocity with units",
        ],
        intent_id=INTENT_ID,
        idempotency_key="submit-openstax-ch6-p37-local-20261203",
    )
    work = store.add_work(
        INTENT_ID, "Produce a worked elevator dynamics solution",
        work_id=WORK_ID,
        idempotency_key="work-openstax-ch6-p37-local-20261203",
    )
    attempt = store.start_attempt(
        INTENT_ID, WORK_ID, attempt_id=ATTEMPT_ID,
        worker_ref="local-hyperqwen:qwen3.8-27b",
        revision_hash=submitted["revision_hash"],
        idempotency_key="attempt-openstax-ch6-p37-local-20261203",
    )

    baseline: list[tuple[float, float]] = []
    for _ in range(4):
        sample = gpu_sample()
        if sample is not None:
            baseline.append(sample)
        time.sleep(0.5)
    if not baseline:
        raise RuntimeError("RTX 3090 power telemetry was unavailable before inference")
    baseline_w = statistics.median(value[0] for value in baseline)

    request_data = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": (
                "Solve the engineering physics exercise. Show each phase's "
                "force and kinematic equations, substitutions, units, and final "
                "results. Use only the given values."
            )},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "max_tokens": 3072,
    }
    req = urllib.request.Request(
        API_URL, data=json.dumps(request_data).encode(),
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json"},
    )
    response_box: dict[str, object] = {}

    def call_model() -> None:
        try:
            with urllib.request.urlopen(req, timeout=180) as response:
                response_box["response"] = json.loads(response.read())
        except BaseException as exc:  # preserve request failure for the caller
            response_box["error"] = f"{type(exc).__name__}: {exc}"

    worker = threading.Thread(target=call_model, name="hyperqwen-request")
    trace: list[dict[str, float]] = []
    request_start = time.monotonic()
    worker.start()
    while worker.is_alive():
        now = time.monotonic()
        sample = gpu_sample()
        if sample is not None:
            trace.append({"elapsed_s": now - request_start,
                          "power_w": sample[0], "utilization_pct": sample[1]})
        worker.join(timeout=0.5)
    request_end = time.monotonic()
    sample = gpu_sample()
    if sample is not None:
        trace.append({"elapsed_s": request_end - request_start,
                      "power_w": sample[0], "utilization_pct": sample[1]})
    if "response" not in response_box:
        output = {
            "run_time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "model_service": "local HyperQwen OpenAI-compatible vLLM",
            "model_id": MODEL,
            "prompt_sha256": digest,
            "model_wall_ms": round((request_end-request_start)*1000),
            "error": response_box.get("error", "unknown model request failure"),
            "canonical_intent_id": INTENT_ID,
            "canonical_attempt_id": ATTEMPT_ID,
            "attempt_state": "running; no model response recorded",
        }
        OUTPUT_PATH.write_text(json.dumps(output, indent=2, sort_keys=True)+"\n")
        raise RuntimeError(str(output["error"]))

    result = response_box["response"]
    assert isinstance(result, dict)
    choices = result.get("choices") or []
    if len(choices) != 1 or not isinstance(choices[0].get("message"), dict):
        raise RuntimeError("local model response had no single assistant message")
    content = choices[0]["message"].get("content")
    watts = [point["power_w"] for point in trace]
    # Trapezoid estimate above measured idle board power; it is not metered
    # wall-plug energy or uniquely attributable if another client uses the GPU.
    incremental_j = 0.0
    for left, right in zip(trace, trace[1:]):
        dt = right["elapsed_s"] - left["elapsed_s"]
        avg_excess = ((left["power_w"] + right["power_w"])/2) - baseline_w
        incremental_j += max(0.0, avg_excess) * max(0.0, dt)
    output = {
        "run_time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_service": "local HyperQwen OpenAI-compatible vLLM",
        "model_id": result.get("model", MODEL),
        "endpoint": API_URL,
        "prompt_sha256": digest,
        "prompt": prompt,
        "system_instruction": request_data["messages"][0]["content"],
        "temperature": request_data["temperature"],
        "max_tokens": request_data["max_tokens"],
        "model_wall_ms": round((request_end-request_start)*1000),
        "usage": result.get("usage"),
        "finish_reason": choices[0].get("finish_reason"),
        "assistant_content": content,
        "assistant_content_length": len(content) if isinstance(content, str) else None,
        "power_telemetry": {
            "gpu": "NVIDIA GeForce RTX 3090",
            "baseline_samples_power_util_pct": baseline,
            "baseline_median_power_w": baseline_w,
            "inference_samples": trace,
            "max_sampled_power_w": max(watts) if watts else None,
            "incremental_gpu_board_energy_estimate_j": round(incremental_j, 1),
            "method": "trapezoid integration of sampled board power above pre-run idle median",
            "limits": "coarse sampling; board-only; concurrent GPU users would confound attribution; not wall-plug energy or billed cost",
        },
        "canonical_intent_id": INTENT_ID,
        "canonical_work_id": work["work_id"],
        "canonical_attempt_id": attempt["attempt_id"],
        "journal_path": str(store.journal.relative_to(HERE)),
        "attempt_state": "running_pending_independent_scoring",
        "cost": "local compute; no provider billing meter recorded",
        "api_key": "read from local key file; not recorded",
    }
    OUTPUT_PATH.write_text(json.dumps(output, indent=2, sort_keys=True)+"\n",
                           encoding="utf-8")
    print(json.dumps({
        "model_id": output["model_id"],
        "model_wall_ms": output["model_wall_ms"],
        "usage": output["usage"],
        "gpu_energy_estimate_j": incremental_j,
        "attempt_id": ATTEMPT_ID,
        "result_path": str(OUTPUT_PATH),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
