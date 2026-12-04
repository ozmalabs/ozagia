# Stage 2 local HyperQwen-to-MCP round-trip smoke

Run time: **2026-12-01 23:56:22 UTC** (**2026-12-02 10:56:22 Australia/Melbourne**).

A disposable local HyperQwen run completed a bounded three-step MCP round trip:

1. The model selected `outcomes_work_add`; the runner invoked the registered
   handler over the Ozagia MCP server's stdio JSON-RPC `tools/call` transport.
2. The runner appended the actual MCP result to the conversation. The model
   then selected the read-only `outcomes_show` tool; the runner invoked it and
   appended that result too.
3. With no tools available, the model returned a final response describing the
   accepted intent and one queued work item.

The runner enforces an allowlist containing only `outcomes_work_add` and
`outcomes_show`. It refuses any other tool name at the JSON-RPC call boundary.
The write was structural only. No attempt, evidence, decision, approval, or
effect was recorded. A new `OutcomeStore` instance reopened the same temporary
canonical journal before cleanup.

## Result

- Service: local HyperQwen OpenAI-compatible vLLM at
  `http://127.0.0.1:18020/v1`, model ID `qwen3.8-27b`, checkpoint Swift 1.5
  Qwen3.8-27B-W4A16-HyperQwen. Deployment details are in
  `/home/matt/code/setup/services/hyperqwen/README.md`.
- Work-add receipt: `or-00000002-3467ee8cb815`, queued, not a duplicate.
- Read-only inspect confirmed the intent was accepted and the current work was
  queued. The model's final response reported the same state and count.
- Reopened journal: one work item, zero attempts, gates, decisions or effects.
- Workspace: unique temporary directory, removed after readback. The API key
  was read from its local file and was not recorded.

This establishes an actual local model ↔ MCP ↔ canonical-journal round trip for
one structural write and one read. It does not establish a completed outcome,
a gate/approval path, external effect, or the full Stage 2 exit. The model's
exact prompt, both schemas, generated arguments, MCP results and final response
are preserved in [`artifacts/sanitized_run.json`](artifacts/sanitized_run.json).
The rerunnable script is
[`artifacts/run_disposable_mcp_smoke.py`](artifacts/run_disposable_mcp_smoke.py):

```sh
.venv/bin/python docs/results/intent_to_outcomes_stage2_hyperqwen_mcp_smoke_2026-12-02/artifacts/run_disposable_mcp_smoke.py
```

The script writes only sanitized evidence and uses the local key file at
runtime. `artifacts/SHA256SUMS.txt` hashes the preserved procedure and result.

## Supported `ozagia agent` harness path (2026-12-02)

A second disposable run went through `ozagia agent --mcp coding` with the
server-enforced allowlist `outcomes_work_add,outcomes_show`, using the same
local model behind OpenCode. The host OpenCode configuration contained
unrelated plugin/agent keys and was correctly rejected by the harness; the
successful run used a temporary provider-only config with only the local
HyperQwen provider/model and its key-file reference.

The OpenCode transcript reports one successful work-add and one read-only
show. The execution log also records an attempted unavailable `dev_context`
call and one incomplete work-add request; both returned errors, then the model
completed the permitted calls. Reopening the temporary canonical journal
found the one queued work item and zero attempts, gates, decisions, evidence
or effects. The disposable project, provider config and journal were removed
after capturing sanitized evidence. See
[`artifacts/opencode_harness_smoke.json`](artifacts/opencode_harness_smoke.json)
and [`artifacts/opencode_harness_transcript.txt`](artifacts/opencode_harness_transcript.txt).

This verifies the supported harness route and server-side tool restriction for
one structural write/read path. Broader mutation parity, manual lifecycle and
completed/approved work are still outside this smoke; Stage 2 remains open.


## Fresh local service verification (2026-12-02)

The disposable script was rerun against the currently available local endpoint
(`qwen3.8-27b`) after confirming it through `/v1/models`. It again completed
the allowlisted work-add/show round trip. The newly captured
`artifacts/sanitized_run.json` records a fresh canonical receipt and reopens
the temporary journal with one queued work item and zero attempts, gates,
decisions or effects. No API key or external effect was recorded. The updated
artifact digest is recorded in `artifacts/SHA256SUMS.txt`.
