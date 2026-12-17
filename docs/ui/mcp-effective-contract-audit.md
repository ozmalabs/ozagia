# MCP effective contract audit

Source-derived D1 inventory addition. This records effect, authority and schema
enforcement boundaries for migration planning; it is not an exhaustive per-tool
manifest or runtime verification.

## Evidence-backed findings

| Area | Source evidence | Migration implication |
|---|---|---|
| Discovery is conditional | `server.py:1571-1612` selects engine and graph surfaces; `server.py:1697-1729` selects tools by mode, memory, node types, optional providers and `test_python`; `server.py:1731-1753` validates and applies the allowlist. | Port effective discovery rules, including failure for unavailable allowlist names. Static tool catalogs alone are insufficient. |
| Advertised schema is not full runtime validation | `server.py:1519-1547` coerces top-level primitive values and checks top-level enums; `server.py:1550-1567` checks required keys and top-level `additionalProperties`; `server.py:3250-3258` applies this before dispatch. Nested object fields, array items, bounds and defaults are not recursively validated here. | Record advertised schema and handler-level checks separately for each tool. Preserve string-to-integer and string-to-boolean coercion where compatibility requires it. |
| Handler failure semantics differ from domain failure | `server.py:3260-3272`: returned values, including `{"ok": false}`, are successful text results with `isError: false`; thrown exceptions become text results with `isError: true`. Argument errors are JSON-RPC errors at `server.py:3254-3258`. | Parity covers result envelope and error classification as well as payloads. |
| Graph writes are caller-enabled and guarded | The graph create path defaults `apply=False` (`graph_surface.py:866-873`); `_guard_rel` rejects `.git` and the ozagia state directory (`graph_surface.py:875-889`); create validates syntax and previews before writing (`graph_surface.py:891-909`); applied writes use a temp file and exclusive hard link (`graph_surface.py:910-931`). Post-write reingest/journal errors can occur after the write (`graph_surface.py:933-947`). | Classify preview versus applied effects, path/symlink authority, atomicity, and post-write partial failure separately. Review edit/span-edit and key-edit implementations independently. |
| Outcomes tools are requests against canonical state, not operator identity | Module contract says actor labels are fixed audit metadata, not authenticated identity (`outcomes.py:1-5`). A settings rollback is described as restoring a preimage only from an approved decision (`outcomes.py:257-259`); consultation gate/resolve schemas and descriptions explicitly distinguish requesting/completing a gate from recording approval (`outcomes.py:970-1005`). | Tool-level verbs may mutate workflow state while relying on independently recorded approvals. Do not model actor labels or caller-supplied decision references as authentication. Inventory each operation's canonical-service checks and write effects. |
| SRE provider is mostly offline, with a durable write exception | Module contract says tools are offline and never invoke cloud/cluster/emulator/project; live waiting is CLI-only (`sre.py:1-5`). `live_save` persists an imported snapshot (`sre.py:126-136`); IaC check confines its root to the repository and reads files (`sre.py:51-69`); relay planning uses a dry-run tunnel (`sre.py:150-172`). | “Offline” does not mean read-only. Record state-dir writes and caller-supplied artifact semantics. Review remaining SRE handlers for subprocess, filesystem and network effects. |
| Test execution is an explicit optional capability and has side effects | `server.py:1715-1728` always installs `dev_plan_tests` in coding/combined modes and installs `dev_run_tests` only when `test_python` is provided. Execution calls `LocalExecutor` and writes a receipt under state (`project_tests.py:107-163`). | Treat opt-in discovery, process execution, workspace mutation possibility, timeout, and receipt creation as distinct effects; the declared tool name alone does not show availability. |
| MCP caller and mesh labels are not authenticated identity | Mesh identity comes from environment variables (`server.py:2862-2865`); the overall MCP dispatch has no per-tool user identity or general authorization layer (see `mcp-boundary-audit.md`, Protocol and observable behavior). | Authorization claims must trace to the actual policy/service gate. Client parameters and environment labels are attribution/context unless independently authenticated. |

## Inventory gaps to close before parity claims

1. Build a row per effective tool, keyed by mode, surface, memory/node
   conditions, provider availability and allowlist. Include exact advertised
   schema and handler callable.
2. For each row, classify reads, source/state writes, subprocesses, network
   access, background work, and durable receipts; record preview/apply switches,
   path roots, symlink handling, rollback/partial-write behavior and policy
   checks.
3. Compare schema keywords with actual enforcement, including nested values,
   coercion, defaults, enums and domain validation. Dynamic adapter schemas
   require a separate entry-point/project-config inventory.
4. Trace authorization provenance for each consequential operation: authenticated
   principal (if any), policy decision, approval evidence, and audit actor. Mark
   caller-supplied identifiers as untrusted where applicable.
5. Reconcile normal domain refusals, raised exceptions, JSON-RPC errors, and
   tool `isError` results per operation.

## Runtime checks not performed

No server was started; no MCP `initialize`, `tools/list`, `tools/call`, resources,
framing, batch, notification, provider, adapter, allowlist, or mode matrix was
exercised. No payloads were submitted to test schema rejection/coercion, and no
filesystem, subprocess, network, authorization or rollback behavior was probed.
The findings above come from source inspection only. Existing test references
are catalogued in `mcp-boundary-audit.md`; no tests were run for this addition.
