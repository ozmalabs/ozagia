# Host protocol and extension boundary audit

Static source/test inventory for daemon IPC, LSP, host hooks/OpenCode, Python
adapters and Ocelot context. Existing tests were inspected, not run. This is
not host-version qualification or a complete adversarial protocol matrix.

| Boundary | Framing/version | Identity, lifecycle and failure contract |
|---|---|---|
| Daemon IPC | UTF-8 JSON objects, newline-delimited over a Unix stream socket in both directions; multiple ordered requests per connection; 16 MiB cap; `ping` reports protocol 1. | Socket uses umask `0177` (normally mode 0600); there is no peer-credential check or authenticated handshake. `harness`/`session` are caller-provided labels. `hello` records host/plugin capabilities; version is informational. Single-instance locking, shutdown/signals, parent/idle exit and stale-socket replacement exist. Errors use `{ok:false,error,...}` with selected stable operation codes. |
| LSP bridge | UTF-8 JSON-RPC 2.0 over subprocess stdio, `Content-Length` measured in bytes, 64 MiB cap. Initialize/initialized, integer IDs, notifications on reader thread. | Lazy process per root/language/command; idempotent shutdown/exit and termination fallback. Trust is the owned subprocess pipe. Capabilities are exchanged; `workspace/applyEdit` is refused. Timeouts and server errors become failure dictionaries preserving JSON-RPC code/message. |
| Host hooks | Host-specific stdin JSON and stdout/stderr/exit-code or decision-object replies. | Host event/session IDs map to daemon harness/session labels. Most hooks fail open on Ozagia errors; Kiro uses exit 2 to block, while Codex/Claude use host decision objects. Host release/event qualification remains incomplete. |
| OpenCode plugin | Daemon JSON-lines, one connection per call, deadlines; plugin hello reports version `0.1.0`. | Checks host permission API before daemon writes and preflights mutations. Timeout distinguishes safe fallback from unknown mutation outcome. Plugin version is reported, not negotiated with daemon protocol. |
| Python adapters | In-process Python `register(registry)`; no separate framing. Loaded from installed entry points, project config and `OZAGIA_ADAPTERS`. | Arbitrary Python executes without sandbox or authentication. Registration failures are isolated and later adapters continue. Registry includes edit engines, indexers, graph queries and MCP tools. |
| Ocelot context | Bounded `ozagia.ocelot.context.v1` payload and Python/MCP registration surfaces. | Context is read-only; source avoids importing Ocelot or invoking network/model/build/test work. No external consumer version-compatibility suite was established. |

## Existing test references

- `tests/test_daemon.py`: operations/version reporting, malformed and unknown
  requests, pipelining/order, concurrent clients, size limits, client errors,
  stale/live socket behavior, shutdown, signals, deadlines, redaction and
  permission/preflight behavior.
- `tests/test_lsp.py`: fake-server framing including UTF-8 byte counts,
  initialization/capabilities, diagnostics, timeouts, server errors, missing
  or unsupported servers and close. Real-server checks require
  `OZAGIA_LIVE_LSP=1`.
- `tests/test_opencode_plugin.py`, `test_codex_hooks.py`,
  `test_claude_hooks.py`, and `test_kiro_hooks.py`: selected host event mapping,
  fallback, timeout, permission and lifecycle cases.
- `tests/test_adapters.py` plus Ocelot context/hook tests: registration,
  validation, collisions, config reload, bounded payloads and failure
  isolation.

These are references to current test code, not runtime verification.

## Migration gaps and security implications

1. No single compatibility policy ties daemon protocol 1, OpenCode plugin
   `0.1.0`, hook host versions and Ocelot schema v1 together. Compatibility
   rejection/negotiation is not evident for daemon/plugin versions.
2. Daemon authorization relies on local socket filesystem access. Any local
   process able to connect can claim another harness/session; no authenticated
   peer identity was found. Threat-model acceptance or stronger identity
   binding is required before preserving this authority model in Rust.
3. Daemon capability reporting is descriptive, not negotiated. Older/newer
   peers and missing capabilities need compatibility behavior.
4. Malformed framing/JSON-RPC coverage is partial: duplicate IDs, per-operation
   bounds, oversized/truncated LSP frames, invalid JSON-RPC version, unknown
   responses and recovery policy need explicit cases.
5. Hook behavior needs pinned host release/event matrices, stdout limits,
   permission API drift checks and per-host review of fail-open behavior.
6. Adapter tests do not establish a sandbox; define trusted-plugin policy,
   compatibility lifetime, reload and failure semantics. Ocelot needs external
   consumer/version and bounds/denial compatibility evidence.

The Rust migration must preserve framing, version behavior, identity claims,
capabilities, lifecycle and host-specific refusal/fallback semantics—or
introduce an explicit protocol version. Adapter Python remains a trusted
in-process boundary until its replacement contract is defined.
