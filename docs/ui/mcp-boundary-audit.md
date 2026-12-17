# MCP protocol and registration boundary audit

Source-level migration inventory for `integrations/mcp/server.py`. This is not
a complete per-tool parity catalogue or runtime protocol test.

## Registration surfaces

The server builds different tool sets by mode and surface; the checked-in
literal catalog is only one source of registrations.

| Mode/surface | Registration sources and source-derived scope |
|---|---|
| Full, `coding` or `combined` | Static `_TOOLS` has 85 tool specs across `dev_*`, `federation_*`, `goal_*`, and `job_*`; `dev_seed`/`dev_rule` are omitted when graph node types are absent. The 88 literal `name` strings in the file also include three resource names. |
| Full, research-capable | Research registers 106 `research_*` operations; `research_fetch` is separately available in full-surface modes. `combined` adds `research_dev_context`. Research provider tools are mode-gated. |
| Graph | `find`, `node`, `expand`, `impact`, `edit`, `create`, `check`, `note`, federation/outcomes, and eligible adapters. Available in coding/combined modes. |
| Engine | One `graph` tool from `core/graph_engine.py`; requires a memory snapshot and does not load full-surface registrars. |
| Other built-ins | Outcomes adds 27 `outcomes_*`; SRE adds 12 `dev_*`; project test support adds `dev_plan_tests` and opt-in `dev_run_tests`. |
| Dynamic adapter | Installed `ozagia.adapters` entry points, `.ozagia.toml` modules and `OZAGIA_ADAPTERS`; exact names/schema/callables are project/environment-specific. Tools load for coding/combined mode with memory on full/graph surfaces. |

Mode, surface, memory presence, graph node types, `--test-python`, tool
allowlist and `--deny-all-tools` affect discovery. The allowlist filters both
`tools/list` and direct calls; unavailable configured tools are rejected at
startup. Built-in name collisions from adapters are logged and ignored;
adapter registration errors are logged while later adapters continue.

## Protocol and observable behavior

- Initialization negotiates MCP versions `2024-11-05`, `2025-03-26`, and
  `2025-06-18`; unsupported requests fall back to the current version.
- Stdio accepts newline-delimited JSON and `Content-Length` frames up to
  64 MiB. It handles batches, notifications, `ping`, and resources where
  registered. Notifications get no response. Selected job and research-fetch
  calls run concurrently, so replies can arrive out of order and clients must
  match JSON-RPC IDs.
- Tool schemas advertise `inputSchema`. Runtime validation enforces required
  fields, `additionalProperties: false`, primitive types and top-level enums;
  it coerces integer/boolean strings. It does not consistently enforce nested
  properties, array item schemas, numeric/string/array bounds, or advertised
  defaults. Handlers may apply their own defaults.
- Successful calls return JSON text content and `isError: false`. Handler
  exceptions return text `ExceptionType: message` with `isError: true` inside
  a JSON-RPC result. Normal domain failure values such as `{"ok": false}`
  remain `isError: false`. Argument/dispatch failures use JSON-RPC errors
  (chiefly `-32602`); unknown methods use `-32601`; resource handler errors use
  `-32603`.
- The stdio server has no per-tool user identity or general authorization
  layer. Its trust boundary is the local client/process, selected mode/surface
  and optional allowlist. Tool-specific preview/apply, policy and execution
  gates remain separate and must be inventoried per tool.

## Existing test evidence

- `tests/test_mcp_server.py`: framing limits, batch/notifications, malformed
  input, errors, coercion, mode exposure, initialization and allowlist.
- `tests/test_adapters.py`: registration, dispatch, basic schema rejection,
  collision, seed/rule visibility and missing-name rejection.
- `tests/test_graph_surface.py` and `tests/test_graph_engine.py`: graph and
  engine operations, restrictions and adapter exposure.
- `tests/test_outcomes_mcp.py`, `tests/test_sre_mcp.py`, and
  `tests/test_mcp_project_tests.py`: representative provider and execution
  contracts.

These references establish representative source/test coverage only; no tests
were run for this audit.

## Migration gaps

1. Generate an effective tool/schema manifest by mode, surface, memory/node
   state, allowlist and provider availability, including dynamic adapters.
2. Compare all advertised schema constraints against actual enforcement; add
   exact results and failures to each tool's operation contract.
3. Classify read/write/process/network effects and tool-specific authorization
   gates for every built-in and adapter tool.
4. Reconcile adapter trust, versioning, collision policy, partial registration
   failures and capability updates.
5. Cover all 106 research tools and outcomes/SRE tools, plus protocol-version,
   malformed JSON-RPC, batch, notification, interleaved framing, concurrency,
   and resource behavior.

A Rust port must preserve tool names, conditional discovery, coercion and
validation, error/result distinctions, framing and concurrency semantics—or
introduce an explicitly versioned client contract. MCP parity remains open.
