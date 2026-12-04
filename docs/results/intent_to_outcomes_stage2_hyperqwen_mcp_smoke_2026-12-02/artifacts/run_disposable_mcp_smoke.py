"""Bounded local HyperQwen-to-Ozagia-MCP round trip; writes sanitized evidence."""
from __future__ import annotations

import json
from datetime import datetime, timezone
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from ozagia.core.outcomes.store import OutcomeStore

OUT = Path(__file__).resolve().parent
API = "http://127.0.0.1:18020/v1/chat/completions"
MODEL = "qwen3.8-27b"
PROMPT = (
    "For this isolated test, add one queued work item to the canonical "
    "outcomes journal. Use the outcomes_work_add tool exactly once. "
    "intent_id is stage2-hyperqwen-disposable. The work title should be: "
    "Inspect the disposable fixture and report its status. Do not start work, "
    "approve anything, create evidence, or attempt effects."
)
ALLOWED_TOOLS = {"outcomes_work_add", "outcomes_show"}


def rpc(proc: subprocess.Popen[bytes], msg_id: int, method: str,
        params: dict | None = None) -> dict:
    if method == "tools/call":
        name = (params or {}).get("name")
        if name not in ALLOWED_TOOLS:
            raise RuntimeError(f"MCP tool {name!r} is outside the smoke allowlist")
    assert proc.stdin is not None and proc.stdout is not None
    body = json.dumps({"jsonrpc": "2.0", "id": msg_id,
                       "method": method, "params": params or {}}).encode()
    proc.stdin.write(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
    proc.stdin.flush()
    headers = bytearray()
    while not headers.endswith(b"\r\n\r\n"):
        byte = proc.stdout.read(1)
        if not byte:
            raise RuntimeError("MCP server closed stdout")
        headers.extend(byte)
    length = int(next(
        item.split(b":", 1)[1] for item in headers.split(b"\r\n")
        if item.lower().startswith(b"content-length:")))
    response = json.loads(proc.stdout.read(length))
    if "error" in response:
        raise RuntimeError(response["error"])
    return response["result"]


def call_hyperqwen(messages: list[dict], tools: list[dict], key: str,
                   required_tool: str | None = None) -> dict:
    payload = {
        "model": MODEL,
        "messages": messages,
        "max_tokens": 256,
        "temperature": 0,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = (
            {"type": "function", "function": {"name": required_tool}}
            if required_tool else "none")
    request = urllib.request.Request(
        API, data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read())


def main() -> None:
    key = (Path.home() / ".config/opencode/hyperqwen-api-key").read_text().strip()
    with tempfile.TemporaryDirectory(prefix="ozagia-stage2-hyperqwen-") as root:
        store = OutcomeStore(root)
        submitted = store.submit_intent(
            "Inspect an isolated disposable fixture",
            criteria=["One queued work item is added through the MCP tool"],
            intent_id="stage2-hyperqwen-disposable",
            idempotency_key="submit-stage2-hyperqwen")
        server_code = (
            "from ozagia.integrations.mcp.server import DevMemoryServer, serve; "
            "raise SystemExit(serve(DevMemoryServer(None, mode='coding', "
            "workspace=__import__('sys').argv[1])))")
        proc = subprocess.Popen(
            [".venv/bin/python", "-c", server_code, root],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL)
        try:
            listed = rpc(proc, 1, "tools/list")
            specs = {item["name"]: item for item in listed["tools"]
                     if item["name"] in ALLOWED_TOOLS}
            if specs.keys() != ALLOWED_TOOLS:
                raise RuntimeError("MCP server did not return the full tool allowlist")
            function_specs = {
                name: {"type": "function", "function": {
                    "name": spec["name"],
                    "description": spec.get("description", ""),
                    "parameters": spec["inputSchema"]}}
                for name, spec in specs.items()}

            messages = [{"role": "user", "content": PROMPT}]
            model_turns = []
            mcp_results = []

            def execute_call(response: dict, expected_name: str, rpc_id: int) -> dict:
                assistant_message = response["choices"][0]["message"]
                calls = assistant_message.get("tool_calls") or []
                if (len(calls) != 1
                        or calls[0]["function"]["name"] != expected_name
                        or expected_name not in ALLOWED_TOOLS):
                    raise RuntimeError(f"expected one allowlisted {expected_name} call")
                arguments = json.loads(calls[0]["function"]["arguments"])
                result = rpc(proc, rpc_id, "tools/call", {
                    "name": expected_name, "arguments": arguments})
                content = result.get("content", [])
                if result.get("isError") or not content:
                    raise RuntimeError(f"MCP {expected_name} returned an error or empty result")
                parsed = json.loads(content[0]["text"])
                model_turns.append({
                    "model": response.get("model", MODEL),
                    "tool_name": expected_name,
                    "model_arguments": arguments,
                    "mcp_is_error": result.get("isError", False),
                })
                mcp_results.append({"tool_name": expected_name,
                                    "result": parsed})
                messages.extend([
                    assistant_message,
                    {"role": "tool", "tool_call_id": calls[0]["id"],
                     "content": json.dumps(parsed, sort_keys=True)},
                ])
                return parsed

            first = call_hyperqwen(
                messages, [function_specs["outcomes_work_add"]], key,
                "outcomes_work_add")
            receipt = execute_call(first, "outcomes_work_add", 2)

            # Give the model the actual add receipt and allow only a read-only
            # inspect. The RPC boundary independently enforces this allowlist.
            messages.append({
                "role": "user",
                "content": "Now inspect the same intent using outcomes_show only, "
                           "then tell me its state and number of queued work items.",
            })
            second = call_hyperqwen(
                messages, [function_specs["outcomes_show"]], key,
                "outcomes_show")
            shown = execute_call(second, "outcomes_show", 3)

            final_response = call_hyperqwen(messages, [], key)
            final_message = final_response["choices"][0]["message"]
            if final_message.get("tool_calls"):
                raise RuntimeError("unexpected tool call in final no-tools response")
            final_text = final_message.get("content", "")
            reopened = OutcomeStore(root)
            page = reopened.inspect(submitted["intent_id"])
            work = page["work"][0]
            evidence = {
                "run_time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "model_service": "HyperQwen local OpenAI-compatible vLLM",
                "model_id": first.get("model", MODEL),
                "api_endpoint": API,
                "checkpoint": "Swift 1.5 Qwen3.8-27B-W4A16-HyperQwen",
                "mcp_transport": "stdio JSON-RPC tools/list and tools/call",
                "procedure": "This script; MCP DevMemoryServer with disposable workspace and canonical OutcomeStore",
                "prompt": PROMPT,
                "tool_allowlist": sorted(ALLOWED_TOOLS),
                "tool_schemas": {name: specs[name] for name in sorted(specs)},
                "model_tool_turns": model_turns,
                "mcp_tool_results_fed_back_to_model": mcp_results,
                "final_model_response": {
                    "model": final_response.get("model", MODEL),
                    "content": final_text,
                    "no_tools_available": True,
                },
                "mcp_receipt": receipt,
                "read_only_inspect_summary": {
                    "intent_id": shown.get("intent_id"),
                    "intent_status": shown.get("status"),
                    "current_work": shown.get("current_work"),
                    "current_attempt": shown.get("current_attempt"),
                    "blocker": shown.get("blocker"),
                },
                "reopened_journal_projection": {
                    "intent_id": submitted["intent_id"],
                    "intent_state": page["intent"].get("state"),
                    "work_count": len(page["work"]),
                    "work_state": work.get("state"),
                    "attempt_count": len(page["attempts"]),
                    "gate_count": len(page["gates"]),
                    "decision_count": len(page["decisions"]),
                    "effect_count": len(page["effects"]),
                },
                "workspace": "unique TemporaryDirectory; removed after readback",
                "approval_or_external_effect": "none",
                "api_key": "read from local key file; not captured",
            }
            (OUT / "sanitized_run.json").write_text(
                json.dumps(evidence, indent=2, sort_keys=True) + "\n")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    main()
