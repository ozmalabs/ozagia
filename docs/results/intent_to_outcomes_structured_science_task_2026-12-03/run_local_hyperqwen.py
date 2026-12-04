"""Run the frozen OpenStax exercise once against local HyperQwen.

This bounded evidence runner requires both --live and OZAGIA_EVAL_LIVE=1.
It creates one isolated intent and starts one attempt before the model call.
It preserves the response and journal for independent scoring, leaving the
attempt running until a scorer records the reviewed outcome.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ozagia.core.outcomes.store import OutcomeStore


HERE = Path(__file__).resolve().parent
PROMPT_PATH = HERE / "prompt.txt"
JOURNAL_ROOT = HERE / "run-store"
API_URL = "http://127.0.0.1:18020/v1/chat/completions"
MODEL = "qwen3.8-27b"
PROMPT_SHA256 = "28ce662b11d3ea12336d649c416ca871aaac6428d3bbba2e2801e739902e8684"
INTENT_ID = "openstax-up1-ch6-p25-local-20261203"
WORK_ID = "openstax-up1-ch6-p25-answer-02"
ATTEMPT_ID = "openstax-up1-ch6-p25-hyperqwen-02"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true",
                        help="confirm one local model inference")
    args = parser.parse_args()
    if not args.live or os.environ.get("OZAGIA_EVAL_LIVE") != "1":
        parser.error("requires --live and OZAGIA_EVAL_LIVE=1")
    output_path = HERE / "model-run-02.json"
    if output_path.exists():
        parser.error(f"refusing to overwrite existing response: {output_path}")

    prompt = PROMPT_PATH.read_text(encoding="utf-8").rstrip("\n")
    digest = hashlib.sha256((prompt + "\n").encode()).hexdigest()
    if digest != PROMPT_SHA256:
        parser.error("frozen prompt digest does not match the preregistered digest")
    key_path = Path.home() / ".config/opencode/hyperqwen-api-key"
    key = key_path.read_text(encoding="utf-8").strip()
    if not key:
        parser.error("local HyperQwen key file is empty")

    JOURNAL_ROOT.mkdir(parents=True, exist_ok=True)
    store = OutcomeStore(JOURNAL_ROOT, actor="structured-task-runner")
    submitted = store.submit_intent(
        "Solve the frozen OpenStax University Physics Chapter 6 problem 25",
        criteria=[
            "derive the tension in each rope using vertical equilibrium",
            "derive the horizontal holding force",
            "give both results with correct units and three significant figures",
        ],
        intent_id=INTENT_ID,
        idempotency_key="submit-openstax-ch6-p25-local-20261203",
    )
    work = store.add_work(
        INTENT_ID, "Produce a worked equilibrium solution", work_id=WORK_ID,
        idempotency_key="work-openstax-ch6-p25-local-20261203-02",
    )
    attempt = store.start_attempt(
        INTENT_ID, WORK_ID, attempt_id=ATTEMPT_ID,
        worker_ref="local-hyperqwen:qwen3.8-27b",
        revision_hash=submitted["revision_hash"],
        idempotency_key="attempt-openstax-ch6-p25-local-20261203-02",
    )

    request_data = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": (
                "You are solving a physics exercise. Show the force-balance "
                "equations, substitutions, results, and units. Use only the "
                "information in the exercise."
            )},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "max_tokens": 2048,
    }
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(request_data).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json"},
    )
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=180) as response:
        result = json.loads(response.read())
    elapsed_ms = round((time.monotonic() - started) * 1000)
    choices = result.get("choices") or []
    if len(choices) != 1 or not isinstance(choices[0].get("message"), dict):
        raise RuntimeError("local model response had no single assistant message")
    message = choices[0]["message"]
    content = message.get("content")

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
        "model_wall_ms": elapsed_ms,
        "usage": result.get("usage"),
        "finish_reason": choices[0].get("finish_reason"),
        "assistant_content": content,
        "assistant_content_length": len(content) if isinstance(content, str) else None,
        "assistant_message_fields": sorted(
            key for key in message
            if key in {"role", "content", "refusal", "tool_calls"}),
        "canonical_intent_id": INTENT_ID,
        "canonical_work_id": work["work_id"],
        "canonical_attempt_id": attempt["attempt_id"],
        "journal_path": str(store.journal.relative_to(HERE)),
        "attempt_state": "running_pending_independent_scoring",
        "cost": "local compute; no provider billing meter recorded",
        "api_key": "read from local key file; not recorded",
    }
    output_path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8")
    if not isinstance(content, str) or not content.strip():
        evidence = store.record_evidence(
            INTENT_ID, evidence_id="openstax-ch6-p25-empty-content-response-02",
            source="local_model_response", method="local_hyperqwen_chat_completion",
            coverage="assistant final content field", freshness="current",
            refs=["model-run-02.json"], revision_hash=submitted["revision_hash"],
            detail=("The authorized local endpoint returned a response but its "
                    "assistant content field was empty. No answer was scored."),
            idempotency_key="evidence-openstax-ch6-p25-empty-content-02")
        store.finish_attempt(
            INTENT_ID, attempt["attempt_id"], "failed",
            evidence_refs=[evidence["evidence_id"]],
            detail="No nonempty final answer was captured; task correctness not assessed.",
            idempotency_key="finish-openstax-ch6-p25-empty-content-02")
        print(json.dumps({"model_id": output["model_id"],
                          "finish_reason": output["finish_reason"],
                          "usage": output["usage"],
                          "attempt_outcome": "failed",
                          "result_path": str(output_path)}, sort_keys=True))
        return 1
    print(json.dumps({
        "model_id": output["model_id"],
        "model_wall_ms": elapsed_ms,
        "usage": output["usage"],
        "attempt_id": attempt["attempt_id"],
        "result_path": str(output_path),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
