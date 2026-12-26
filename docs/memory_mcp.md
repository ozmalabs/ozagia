# Dev memory MCP — Ocelot as the coding agent's memory

**Historical Ocelot integration, 14 November 2026.** The paths, tool names,
configuration and measured results below refer to the original project.
For current setup use [installation](install.md), [MCP from source](../README.md#quick-start-from-source)
and [host status](integrations.md). Use the target repository as the graph root;
keep the Ozagia interpreter and project-specific adapters separate.

Original A-integration v0:
an existing coding agent (OpenCode, Claude Code, Cursor, any MCP client) uses
Ocelot as a **repo memory and citation source**, without waiting for the
full LLM-proposer loop (track B). Ocelot does not decide what to change; the
agent does. Ocelot answers structural questions and keeps a shared journal of
decisions and verification receipts.

**Not agent runtime.** This is a separate dev tool. It never boots the agent,
never mutates the agent substrate, and does not import the seed/rule runtime.
The graph it serves is a snapshot of the checkout, built by
`src/ozagia/core/memory.py`.

## Why a graph instead of embeddings

Development questions are usually typed and relational:

- Which tests cover this seed?
- Which rules does this seed ship?
- Which files import this module?
- What changed recently near this symbol?
- Which docs describe this subsystem?
- Which known failures touch this test?

Those are edge traversals and exact-name lookups, not fuzzy similarity.
The snapshot is also inspectable and diffable: every answer can point at a
file, a line range, or a node id.

## Build the snapshot

```bash
cd /path/to/ocelot
.venv/bin/python -m ozagia.core.memory build
```

The default output is `.ozagia/graph.json` (gitignored). A full build
of the current tree (including `scripts/`) takes ~90 s and produces ~137k
nodes / ~416k edges; `--no-scripts` roughly halves that. Options:

```bash
--root PATH          # the tree to index (default: this repo)
--out PATH           # another snapshot path
--docs features|all|none
--no-git             # skip the 200-commit history
--no-scripts         # skip scripts/*.py
--git-limit N
```

Query commands (`search`, `context`, `edit`, `repo-map`, `symbol-callers`, and
the rest) take `--root PATH` after the verb. It names the checkout the tools
act on, and defaults to `OZAGIA_ROOT` or this repo, as the MCP server does.
`--dump` picks the snapshot. The two can differ: a snapshot records the root it
was built from, but reads and writes go to `--root`. `build` keeps its own
`--root`, which is the tree it indexes.

Staleness: `staleness()` (shown in `brief`, `context` and `changed`) compares
the snapshot with the checkout now. It is stale when the root differs, when
`git rev-parse HEAD` moved, or when the working tree changed since the build.
The working tree check is `tree_changed`: a sha256 over `git diff HEAD` and the
names and content of untracked or ignored source-root files, indexed tests
and selected documentation, and known adapter-owned files. Files above the
parse limit contribute path, size, mtime and ctime rather than content hashes.
Unknown newly added adapter inputs outside configured roots may remain
undiscovered until an adapter or rebuild records them. If the digest cannot be
computed, `freshness` is `unknown`; older snapshots can report stale after the
digest algorithm changes and may need to be rebuilt.

What is indexed:

- Python/Rust/Lua source under `runners/dsl/src`, `domains`, `domains_rs`,
  `worlds`, `substrate`, `tools`, `scripts`
- `tests/test_*.py` (Test nodes, module imports, literal path/seed mentions)
- `seeds/*.json` (manifest, dependency closure, rules/concepts/reflexes/
  microtheories/other seed-node types)
- `docs/features/*.md`, `docs/CODE_MAP.md`, `docs/SEED_DEVELOPMENT.md`,
  `docs/SCIENCE_RESEARCH.md`, root `README.md` / `CLAUDE.md` /
  `VISION_PROTOCOL.md` / `HISTORY.md` / `RESULTS.local.md`
  (`--docs all` adds all of `docs/**/*.md`)
- `results/failure_baseline.json` (known failures, linked to exact tests)
- the last 200 git commits (Commit → File edges)

Seed references are linked from both test files and ordinary source files:
`File -mentions_seed-> Seed` and `Test -mentions_seed-> Seed`. `dev_seed`
therefore answers "which code loads this seed?" as well as "which tests
exercise it?". It also returns the transitive `depends_on_closure`, not just
the direct dependencies.

The snapshot is a snapshot. Rebuild it after structural changes (new seeds,
new test modules, renamed files). A build is deterministic apart from
`generated_at` and the current git head.

## Query from the CLI

```bash
# What context should I read for this task?
.venv/bin/python -m ozagia.core.memory context \
    "add a rule to gap awareness"

# Structural questions
.venv/bin/python -m ozagia.core.memory search "shape decode"
.venv/bin/python -m ozagia.core.memory file domains/teach.py
.venv/bin/python -m ozagia.core.memory symbol teach
.venv/bin/python -m ozagia.core.memory seed shape_decode_loop
.venv/bin/python -m ozagia.core.memory rule note_reported_gap
.venv/bin/python -m ozagia.core.memory tests seeds/gap_awareness.json
.venv/bin/python -m ozagia.core.memory outline domains/teach.py
.venv/bin/python -m ozagia.core.memory brief --task "add a seed rule"
.venv/bin/python -m ozagia.core.memory changed
.venv/bin/python -m ozagia.core.memory stats
```

`context` is the high-value command: it anchors on identifiers named in the
task (e.g. "gap awareness" → `gap_awareness`), then fills with the most
specific graph matches. Each item carries a file path, a line range, a source
snippet, a "why", and the node's immediate neighbours. It is a reading list
with citations, not a plan.

Record what you tried:

```bash
.venv/bin/python -m ozagia.core.memory record \
    --kind verification \
    --task "gap awareness rule" \
    --summary "pytest tests/test_gap_awareness_migrated.py -q" \
    --file seeds/gap_awareness.json \
    --commandline "pytest tests/test_gap_awareness_migrated.py -q" \
    --exit-code 0

.venv/bin/python -m ozagia.core.memory recent -n 10
```

The journal is `.ozagia/journal.jsonl`, append-only and shared by every
agent using the checkout. It is not a source of truth; it is a receipt log.

## Wire it into OpenCode (V2)

Add the server to the project's `opencode.jsonc` under `mcp.servers`:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "ozagia": {
        "type": "local",
        "command": [
          "/path/to/ocelot/.venv/bin/python",
          "-m",
          "ozagia.integrations.mcp.server"
        ],
        "cwd": "/path/to/ocelot",
        "environment": {
          "OZAGIA_DUMP": "/path/to/ocelot/.ozagia/graph.json",
          "OZAGIA_JOURNAL": "/path/to/ocelot/.ozagia/journal.jsonl"
        }
      }
    }
  }
}
```

OpenCode V2 groups MCP tools under Code Mode by default; the tools appear as
`tools.ocelot_dev_memory.dev_context(...)` and so on. Set `"codemode": false`
on the server if you want them on the native tool list. Use `"disabled": true`
to keep the config without connecting.

The CLI is the lower-tech fallback and works with any agent that can run a
shell command:

```bash
opencode mcp add ocelot-dev-memory --cwd /path/to/ocelot -- \
  /path/to/ocelot/.venv/bin/python -m ozagia.integrations.mcp.server
```

For this checkout there is already a gitignored project-local
`.opencode/opencode.json` with that server configured, so the tools are
available in the current OpenCode session after the config is read. In Code
Mode they are called as
`tools["ozagia"].dev_context(...)`. Editing the server source does
not restart an already-connected process; save the config (or reconnect the
server from `/mcps`) to pick up a code change.

The server is stdlib-only: it does **not** require the `mcp` Python package
(and it speaks the newline-delimited MCP stdio framing, with a
Content-Length fallback for LSP-style clients).

### Tool modes

The server defaults to `coding`, which exposes the repository development
tools. Set `OZAGIA_MODE=research` to expose only the optional research tools;
this mode does not need a dev-memory snapshot. Set `OZAGIA_MODE=combined` to
expose both tool sets. The equivalent command-line option is `--mode` and
overrides the environment variable:

```bash
OZAGIA_MODE=research .venv/bin/python -m ozagia.integrations.mcp.server
.venv/bin/python -m ozagia.integrations.mcp.server --mode combined
```

Research tools are loaded only for `research` and `combined`. Their session
store is rooted in the server's `--root` (or `OZAGIA_ROOT`) workspace.
Combined mode also exposes `research_dev_context`, which takes a task and a
valid research `session_id`, then returns coding context and cited research
context as separate results. It does not create a link between them or treat
their contents as supporting evidence for each other.

The full surface (the default `coding`/`combined` tool list) also exposes the
read-only `dev_tmp_list` and `dev_tmp_status` views of managed temporary
space, plus the read-only `dev_assets_list` and `dev_assets_status` views of
durable external assets. The `graph` and `engine` surfaces do not list them,
and no surface exposes a create/write/delete temporary-space tool or an asset
register, pin, verify-by-hash or delete tool.

## Wire it into Claude Code

`.mcp.json` in the project root:

```json
{
  "mcpServers": {
    "ozagia": {
      "command": "/path/to/ocelot/.venv/bin/python",
      "args": ["-m", "ozagia.integrations.mcp.server"],
      "cwd": "/path/to/ocelot",
      "env": {
        "OZAGIA_DUMP": "/path/to/ocelot/.ozagia/graph.json",
        "OZAGIA_JOURNAL": "/path/to/ocelot/.ozagia/journal.jsonl"
      }
    }
  }
}
```

## MCP tools

| Tool | Use it when |
|---|---|
| `dev_context` | Starting a task. Returns a cited reading list. |
| `dev_search` | You know a name/path but not where it lives. |
| `dev_file` | Before editing a file: symbols, tests, imports, docs, failures, commits. |
| `dev_symbol` | Before editing a function/class: snippet, file, tests. |
| `dev_outline` | Signatures/docstrings/imports/test names, no bodies — cheap pre-load. |
| `dev_brief` | Pre-loaded repo brief; optional task context pack. |
| `dev_repo_map` | Ranked, token-budgeted repo map (tree-sitter tags + PageRank). |
| `dev_impact` | Transitive dependents of a file over the reference graph. |
| `dev_architecture` | Hubs, cycles, coupling, modules, dead-code hints. |
| `dev_scip` | Import a SCIP JSON export into normalized records/edges. |
| `dev_code_search` | BM25 + graph-PageRank lexical search. |
| `dev_symbol_callers` | Who calls a symbol (syntactic graph, with confidences). `precise=true` confirms direct callers with LSP. |
| `dev_symbol_callees` | What a symbol calls (syntactic graph). |
| `dev_symbol_graph_impact` | Transitive callers grouped by file: what breaks if the symbol changes. |
| `dev_symbol_resolve` | Turn a name or `path::qualname` into definition ids. |
| `dev_lsp_status` | LSP server availability (no server start). |
| `dev_definition` / `dev_references` | Compiler-accurate navigation at a position. |
| `dev_callers` / `dev_callees` | LSP call hierarchy. |
| `dev_symbol_impact` | Resolved references grouped by file. |
| `dev_rename_preview` | LSP workspace edit preview; never writes. |
| `dev_diagnostics` | Push diagnostics for a file. |
| `dev_hover` / `dev_document_symbols` | Type/docs and symbol hierarchy. |
| `dev_ast` | Python AST paths + spans for generic node edits. |
| `dev_edit` | Apply a semantic edit script (preview by default; `diagnostics=true` waits for LSP diagnostics after an applied write). |
| `dev_span_edit` | Replace an exact text span (unique unless `replace_all`); returns the enclosing node keys, refuses an edit that breaks the parse, lists the graph delta and broken references (preview by default). |
| `dev_key_edit` | Replace the whole text of one node by key (`sym:`, `test:`, `doc:<file>#<slug>` Markdown and TeX sections as reads and outlines name them, or the alias `#<parent>/<child>`, `text:<file>#L<a>-L<b>`, `json:<file>#<pointer>`); `base_sha256` (the node's sha256; the file's only when the node is the whole file) is required, and a missing, stale or file-only one returns `stale: true` with the node's current text and both hashes. Ambiguous `sym:` qualnames are refused with each def's line range. Parse guard, backup, journal and graph update as `dev_span_edit` (preview by default). |
| `dev_seed` | Before editing a seed: version, deps, rules/concepts, tests, docs. Listed only when the snapshot has `Seed` nodes (from an adapter). |
| `dev_rule` | Before editing a rule: its seed, file, and current body. Listed only when the snapshot has `Rule` nodes. |
| `dev_tests` | Before/after a change: the scoped gate. |
| `dev_node` | Expand an id from a previous result. |
| `dev_neighbours` | Walk dependency/seed/test/doc edges. |
| `dev_graph_query` | Ocelot adapter tool: run a raw substrate DSL Term (read-only) over the snapshot. |
| `dev_stats` | Check snapshot freshness/histograms. |
| `dev_changed` | Working-tree changes, linked to graph files. |
| `dev_record` | Append a decision/verification receipt to the shared, append-only journal of decisions and verifications. |
| `dev_session_start` | Start a replayable Task→Plan→Step→Edit→Verify graph. |
| `dev_session_record` | Append `plan` / `step` / `attempt` / `edit` / `verification` / `decision`. |
| `dev_session_state` | Session graph snapshot + next action. |
| `dev_session_next` | Next workflow action + reason. |
| `dev_session_finish` | Close the session. |
| `dev_session_list` | List persisted sessions. |
| `dev_recent` | Read the shared journal. |
| `dev_check_iac` | Offline, source-only Terraform/OpenTofu pre-plan checks; never runs Terraform, providers or project code. |
| `dev_ops_record` / `dev_ops_resume` | Append and read bounded, redacted ops receipts; receipts are not replayed. |
| `dev_live_import` / `dev_live_diff` / `dev_live_save` | Validate, diff or save supplied live-state artifacts; no live provider call. |
| `dev_aws_cli_check` | Offline AWS CLI service/operation check using local models. |
| `dev_relay_plan` | Dry-run relay command/tunnel plan; no live process or socket. |
| `dev_preflight_plan` | Build a dry-run, scrubbed emulator plan; never executes it. |
| `dev_capabilities` | Read-only list/show/audit of Ozagia's declared capabilities and their observed CLI/MCP/daemon/toolchain/status surfaces. The audit states both mismatch directions (`declared_surface_not_observed`/`declared_not_observed` and `observed_surface_undeclared`/`observed_not_declared`, with meaning) plus explicit coverage and readiness limits (`coverage.statement`, `limits`). Bounded by `limit`/`cursor`; unknown coverage is explicit. |
| `dev_maps` | Bounded read-only model-facing maps: `graph`, `outline`, `capabilities` or `work`/evidence. Use it to orient before reading or editing: `map=graph` for a key's bounded neighbourhood, `map=outline` for signatures/headings, `map=capabilities` for the declared-capability audit including its directions and limits, and `map=work` for a goal's recorded evidence plus the explicit omissions of that join (task output is not collected; the interpreter link is unknown). Returns structured v1 or L0-style plain output with schema/content hashes, source/snapshot identities, freshness, evidence/trust labels, omissions and truncation, configured/observed negotiation and explicit fallback. `limit`/`cursor` page a task-scoped result. Writes only bounded cache metadata under `.ozagia/model_api/cache`. |
| `dev_migration` | Bounded Python→Rust migration overlay: `view=status` reports per-status totals, top gaps/divergences, inference candidates (never accepted), freshness and explicit omissions; `view=tasks` returns a checklist without creating a goal or running anything; `view=scaffold` previews a simple dataclass/function skeleton. Read-only; the CLI's explicit `ozagia migration scaffold --write` is the only write path. |
| `dev_tmp_list` | Read-only managed temporary-space entries (`ozagia.core.temp_space`): id, path, kind, session, reason, TTL/expiry, state, bytes, files and tmpfs membership. Filters `kind`, `session`, `owned`, `include_all` and `limit`. Metadata only; no file contents or prompts. |
| `dev_tmp_status` | Read-only temporary-space totals by kind, session and ownership, filesystem capacity/warnings, and registry errors. There is deliberately no MCP create, write or delete tool: creation is the OpenCode `ozagia_scratch` tool, the harness or `ozagia tmp create`. |
| `dev_mesh_status` | Read-only local session-mesh metadata (`ozagia.core.mesh`): mesh id, session counts (live/stale), self, peers, links/derived roles, active/queued leases, delegations and unread. Self comes from `OZAGIA_MESH_HARNESS`/`OZAGIA_MESH_SESSION` when set. No bodies or subjects; it never sends, leases, acks, starts a daemon or creates mesh state. |
| `dev_mesh_inbox` | Read-only metadata rows from this session's mesh mailbox: id, from, kind, created/expires, read/acked. Subject and body are never returned, and the tool never acks or changes a message. It needs `OZAGIA_MESH_HARNESS`/`OZAGIA_MESH_SESSION`; there is no MCP send, lease, release, claim or approve tool. |
| `dev_ozma_flight` | Read-only declared Ozma flight metadata (`ozagia.core.ozma_bridge`): flight id/source, bounded members with host-provided agent id, role/workunit derived only from that id, scope/verification/transport/wake modes/state, role and workunit counts, advisory claim/blocker summaries, handoff counts and host-approved wake counts. No bodies, criteria text, credentials or card paths; conformance is `declared`/unverified and there is no send, claim, wake approval, handoff accept, merge or network action. |
| `dev_assets_list` | Read-only durable external assets (`ozagia.core.assets`): id, path, kind, owner, scope, source, licence, size, inodes, verification state and pin/deletion flags. Filters `owner`, `kind`, `state`, `pinned` and `limit`. Metadata only; no file contents. |
| `dev_assets_status` | Read-only asset totals by kind, owner and state, allocated/apparent bytes, inodes, pinned/deletable counts and the largest entries. It never hashes, walks or deletes; there is deliberately no MCP register, pin, verify-by-hash or delete tool. |

All tools are read-only except `dev_edit`, `dev_span_edit` and `dev_key_edit` (transactions, preview by
default, backup on apply), `dev_record` (one JSONL line), and `dev_maps`
(bounded cache metadata under `.ozagia/model_api/cache`; the repository graph
is never written). There is no shell
execution, no raw patch application, and no network access in the server. Running tests/builds stays with the coding agent (it already has
a shell and a permission model).

## The self-development loop this enables

1. **Orient**: `dev_context("fix the stale reply rule in gap_awareness")`.
   Read the returned seed, rule and test snippets.
2. **Scope the gate**: `dev_tests("seeds/gap_awareness.json")`, then run the
   scoped `pytest` yourself.
3. **Change**: edit the seed/rule/adapter.
4. **Verify**: run the scoped test again. If it passes, optionally run the
   broader slice the `dev_file` view lists.
5. **Record**: `dev_record(kind="verification", ...)` with the exact command
   and exit code.
6. **Rebuild** the snapshot if the change added/renamed files, seeds or tests.

This is deliberately the *outer loop* only. Track B will move the proposal
step into Ocelot's CEGIS loop (LLM proposes, `ProgEval`/tests decide, accepted
edits become graph constructions). A is the bridge that makes the current
agent better immediately, and the data it records is the raw material for B.

## Repo-map evaluation (measured)

The map is evaluated as a retrieval instrument, not an end-to-end coding
benchmark. `evaluation/repo_map/tasks.json` holds 21 explicit tasks with
hand-authored expected files; the harness runs baseline, `dev_context`,
`dev_repo_map`, and both, at 500/900/1500-token budgets.

Real-repo mean recall@budget (21 tasks, deterministic fingerprint
`ae5b33c2…`):

| Budget | baseline | dev_context | dev_repo_map | both |
|---:|---:|---:|---:|---:|
| 500 | 0.000 | 0.103 | **0.401** | **0.464** |
| 900 | 0.000 | 0.119 | **0.409** | **0.488** |
| 1500 | 0.040 | 0.218 | **0.623** | **0.675** |

The map is the strongest single arm; the union adds recall at roughly 2×
tokens. `repo-map-eval` runs the harness (full run ~10 minutes; `--limit` for a
subset). See [`eval_retrieval.md`](eval_retrieval.md) and
`evaluation/repo_map/RESULTS.md`.

## Repo map and impact

The repo map is the Aider/RepoGraph-style layer built on tree-sitter tags:

- Python tags come from the stdlib AST (fast); Rust uses a bundled tree-sitter
  query that adds impl scopes (`Foo.bar`), trait signatures, constants and
  qualified calls, and Lua uses its grammar's own `queries/tags.scm`. Rust
  `mod x;` edges resolve both `x.rs` and `x/mod.rs`, including crate-root
  layouts (see [`rust.md`](rust.md)).
- Files are nodes; a reference edge points from a referencing file to the file
  defining the symbol. Generic/high-fan-out identifiers are capped so the graph
  stays usable.
- Personalized PageRank ranks files for the task; task-named seeds/files from
  the dev graph become focus files; tests are down-weighted.
- The render is token-budgeted in three tiers: full outlines for the hottest
  files, public symbols for the middle, a listing for the tail.

```text
dev_repo_map("shape decode loop", 900)
→ reflective_faculty.py full outline
→ runners/dsl/src/shape_decode.rs full outline
→ ...middle-tier symbols and listing within budget
```

`dev_impact(file, depth)` walks the reverse reference graph and reports
transitive dependents. The tag cache is content-hash incremental (`mtime+size`
fast path, hash on change), so only changed files are re-parsed.

The full landscape comparison, including what we adopted and what remains
(LSP/SCIP, symbol-level call graphs, hybrid semantic search), is in
[`research/landscape.md`](research/landscape.md).

## LSP bridge (compiler-accurate)

`dev_definition`, `dev_references`, `dev_callers`, `dev_callees`,
`dev_symbol_impact`, `dev_rename_preview`, `dev_diagnostics`, `dev_hover` and
`dev_document_symbols` use a real language server over stdio JSON-RPC. Positions
are LSP-native 0-based lines/UTF-16 characters.

- Python: `.venv/bin/pyright-langserver --stdio` (live definition smoke passed).
- Rust: `rust-analyzer` (install the component with
  `rustup component add rust-analyzer`; the dev toolchain has 1.97.1. The
  workspace root is selected from `Cargo.toml`, preferring a `[workspace]`
  manifest above a member crate. The first query can be empty while it
  indexes; status reports honestly).
- C/C++: `clangd`; TypeScript: `typescript-language-server` if installed.
- `dev_rename_preview` is review-only. Applying a same-file Rust preview goes
  through `edit/rust_edit.py`; cross-file previews stay review-only.
- When a server is absent or a query fails, the result is `ok:false` with a
  reason; file-level `dev_impact` / `dev_repo_map` remain the fallback.
- Diagnostics are push-based; `published:false` means nothing arrived, not
  necessarily clean.

Line and character arguments of the position tools are 0-based LSP positions.
Line numbers that `dev_symbol*` and `dev_file` return are 1-based, so subtract 1
before you pass one to a position tool.

See [`lsp.md`](lsp.md).

## Symbol graph and precise mode

`dev_symbol_callers`, `dev_symbol_callees`, `dev_symbol_graph_impact` and
`dev_symbol_resolve` answer symbol questions from the tag cache, using
`src/ozagia/core/symbol_graph.py` (design and limits in
[`symbol_graph.md`](symbol_graph.md)). The cache is `.ozagia/tags.json`
in the process root and is refreshed on each call. Every index tool uses that
cache: `dev_repo_map`, `dev_impact`, `dev_code_search`, `dev_architecture` and
the `dev_symbol_*` tools all read `<process root>/.ozagia/tags.json`, not
the cache of the checkout that holds the script. The graph is syntactic: each
reference resolves locally, through a `from X import name` binding, or by a
unique global name, and each edge carries a confidence. There is no type
inference.

`symbol` takes `path::qualname`, a qualname such as `Class.method`, or a bare
name. A name that matches several definitions returns the candidate ids under
`ambiguous` (for `dev_symbol_resolve`, under `matches`).

`precise=true` on `dev_symbol_callers` and `dev_symbol_graph_impact` asks the
language server for the target's references, at the target definition's name
(`PRECISE_TIMEOUT` 20 s). Then:

- each depth-1 row gets `lsp_confirmed`: `true` when a reference falls inside
  that caller's line span, `false` when none does, and `null` for deeper rows
  (not checked);
- references outside every depth-1 row are listed under `lsp_only` with the
  innermost enclosing symbol (`<module>` at module level), line 1-based;
- `precision` reports what happened: `{"lsp": "used", "server", "references",
  "confirmed", "unconfirmed", "lsp_only"}`, `{"lsp": "unavailable: ..."}` when no
  server is installed (the server is not started just to check; the rows are
  the syntactic ones), or `{"lsp": "error: ..."}` when the query failed.

An `import alpha` statement is a reference to `alpha`. The server reports it, so
it appears in `lsp_only` under `<module>`. It is not a call.

Example (live pyright, two-file temp project in which `domains/b.py` imports and
calls `alpha` from `domains/a.py`; the `stats`, `tag_cache` and `timings` keys
are omitted):

```json
{"jsonrpc": "2.0", "id": 7, "method": "tools/call",
 "params": {"name": "dev_symbol_callers",
            "arguments": {"symbol": "domains/a.py::alpha", "precise": true}}}
```

```json
{"ok": true, "op": "callers", "symbol": "domains/a.py::alpha", "depth": 1,
 "results": [{"id": "domains/b.py::use", "file": "domains/b.py",
              "qualname": "use", "depth": 1, "resolution": "import",
              "confidence": 1.0, "lsp_confirmed": true}],
 "lsp_only": [{"id": "domains/b.py::<module>", "file": "domains/b.py",
               "line": 1, "qualname": "<module>"}],
 "precision": {"lsp": "used", "server": "pyright-langserver", "references": 2,
               "confirmed": 1, "unconfirmed": 0, "lsp_only": 1}}
```

Precise mode is only as complete as the server's workspace index. On the Ocelot
worktree (about 6,800 indexed files), pyright returned 2 references for
`src/ozagia/core/repo_map.py::update_tag_cache` against 18 syntactic callers, so
16 rows came back `lsp_confirmed: false`. A later query in the same process
returned the same 2, and a third timed out after 20 s. Read `false` as "the
server did not confirm this", not "this is not a caller".

## Post-edit diagnostics

Off by default. `dev_edit` with `apply=true` and `diagnostics=true` waits up to
8 s for the language server's push diagnostics on the edited file and returns
them under `diagnostics`:
`{"ok", "verdict", "count", "errors", "warnings", "published", "items", "server"}`.
Each item has its 0-based `line` and a 1-based `line1`; `items` holds the first
20. The LSP client sends `didChange` when the file's hash differs from the last
hash it saw, so the diagnostics describe the new content.

`verdict` is one of:

- `errors`: at least one severity-1 item.
- `unknown`: nothing was published within the 8 s window. Nothing is known.
- `clean`: published, with no items.
- `warnings`: published, with only non-error items (severity 2 to 4).

The journal `edit` entry is written before the wait, so a timeout or a stopped
server cannot leave an applied edit unrecorded. It records
`"diagnostics": "requested"` or `"skipped"`. It does not record the counts, and
no later line is appended with them.

- Not requested (the default): `{"skipped": "diagnostics=false"}`.
- No language server: `{"skipped": "unavailable: ..."}`. The edit still applies.
- A failed query: `{"error": "..."}`. The edit still applies.
- Preview (`apply=false`) never runs diagnostics, and the key is absent.
- `verdict: "unknown"` (`published: false`) is not evidence of a clean file.

CLI: `edit --apply --diagnostics` requests the same wait.

## Lexical hybrid search

`dev_code_search(query)` runs BM25 over paths, symbol names and source lines,
then reranks the lexical candidates with repo-map PageRank via reciprocal rank
fusion (RRF, k=60). It is the no-embedding half of hybrid retrieval: use it to
find candidate files, then `dev_context`/`dev_repo_map` to expand and LSP/SCIP
for precise navigation. The CLI is `code-search QUERY`.

## SCIP import

`dev_scip(path)` accepts a SCIP JSON export (`scip print --json`), normalizes
definitions/references/roles/ranges, and returns repo-map-compatible edges plus
per-file counts. A real `.scip` protobuf is accepted only when `protobuf` +
`scip_pb2` are importable; otherwise the tool refuses honestly. See
[`scip.md`](scip.md).

## Architecture summary

`dev_architecture(top)` reads the same reference graph and reports hubs
(PageRank/in-degree), cycles (Tarjan SCCs), coupling, module boundaries,
dead-code candidates (a heuristic) and the test/source ratio. It is
deterministic, file-level and syntactic; use LSP/SCIP for compiler-accurate
answers. The CLI is `architecture --top N`.

## Dev session graph (LangGraph-like)

The dev session is a **replayable receipt graph**, not an executor. It records
what the agent did — Task, Plan, Step, Attempt, Edit, Verification, Decision —
and reads the next action from a declarative table
(`scripts/dev_session_workflow.json`). It never edits files or runs tests.

```
Session -has_task-> Task
Session -has_plan-> Plan
Session -has_step-> Step
Step    -attempt-> Attempt
Attempt -edit-> Edit
Attempt -verification-> Verification
Session -decision-> Decision
```

Typical loop:

```text
dev_session_start("fix gap_awareness")
→ next: orient

dev_session_record(sid, "plan", {steps: ["read rule", "fix seed"]})
→ next: plan_step

dev_session_record(sid, "step")
→ next: act

dev_session_record(sid, "edit", {files: ["seeds/gap_awareness.json"]})
→ next: verify

dev_session_record(sid, "verification",
                   {passed: true, command: "pytest ...", exit_code: 0})
→ next: plan_step / finish
```

A failed verification yields `diagnose` until `max_attempts` is reached, then
`blocked`. `dev_session_state` returns the graph and derived facts; `finish`
closes it with an outcome. Sessions live at
`.ozagia/sessions/<id>.json` and are written atomically. The CLI mirrors
the tools: `session-start`, `session-record`, `session-state`, `session-next`,
`session-finish`, `session-list`.

## Editing is a graph operation, not a diff

A diff is a lossy text rendering of a semantic change. The canonical edit is
an **op list against graph targets**; `diff_view` is emitted only so a human
can review it. The edit layer refuses a raw `diff`/`patch` input outright.

### The lossless structure already exists in the substrate

This is not a new code model. The substrate already has the pieces:

| Piece | What it provides |
|---|---|
| `domains/ts_ingest.py` | Rust/Lua `CstNode` graph; leaves carry exact `text`; `TableWalker.flat_text(root)` reconstructs the source. Comments/whitespace are leaves, so the CST is byte-exact. |
| `domains/py_cst_ingest.py` | The Python twin (added 2026-11-14): `tokenize` token leaves + explicit `trivia` leaves, ingested as `CstNode` under `child` edges. `flat_text` round-trips byte-for-byte, comments included. |
| `domains/ast_to_term.py` | The semantic `AstNode` overlay. It now also carries `lineno`/`col_offset`/`end_lineno`/`end_col_offset` (additive), so a semantic target has a span. |
| `domains/ast_term_rules.py` | AST→Term correspondence expressed as graph rules; not a Python emitter. |
| `domains/render_python.py` + `prog_*` | Hub-IR renderer and `ProgEval`; the path for graph-only edits once the IR covers the construct. |
| `src/ozagia/edit/lossless.py` | The edit-side bridge: token/trivia or line leaves, `render()` concatenates them, `replace()` would edit a leaf range. Every adapter asserts the leaf structure round-trips the source before editing. |

The point: **the CST owns every byte; the AST owns the addresses.** A leaf
outside the edited span is returned untouched — comments, blank lines,
indentation, trailing spaces and line endings included.

### Python: anything the AST supports

`dev_ast` returns the AST graph for a file as structural paths with types,
line spans and previews. Paths are the edit targets:

```text
body[3]                  the 4th top-level statement (a FunctionDef)
body[3].body[1]          its 2nd body statement (a Return)
body[3].body[1].value    the returned expression
body[3].args.args[1]     the 2nd positional argument
body[3].decorator_list[0] its first decorator
```

Generic node ops (any Python construct the AST parses):

| Op | Target | Effect |
|---|---|---|
| `replace_node` | AST path | replace that node's exact span |
| `insert_before_node` / `insert_after_node` | AST path | insert before/after; statements are re-indented |
| `delete_node` | AST path | delete a statement or a list element (comma cleanup); required single fields are refused |
| `wrap_node` | AST path | expression: prefix/suffix; statement: a block prefix ending in `:` and optional suffix |

Semantic sugar (same transaction, shorter scripts):

| Op | Target | Effect |
|---|---|---|
| `replace_symbol` | symbol qualname | replace the whole definition, decorators included |
| `replace_body` | symbol qualname | replace the body; the tool re-applies the body indent |
| `insert_import` | file | add `import x` / `from x import y` after the last import |
| `delete_symbol` | symbol qualname | delete the definition (and one trailing blank line) |
| `insert_before_symbol` / `insert_after_symbol` | symbol qualname | insert text at the symbol anchor |
| `replace_span` | line/col span | replace an explicit span |
| `rename_symbol` | symbol qualname | lexical NAME-token rename in the file, count reported |

### Python: hub-IR-authored replacements

Where the replacement is *authored code*, the replacement itself can be a hub
`Prog*` Term-JSON tree. The existing graph renderer
(`domains/render_python.render_ir` over the `RenderRule` seed) produces the
Python surface, and the result is spliced into the target's lossless CST span.
Comments/trivia outside the span survive; comments inside a replaced body were
part of what was replaced.

| Op | Target | Effect |
|---|---|---|
| `replace_expression_ir` | AST path | render a `Prog*` expression term into that span |
| `replace_body_ir` | function/method path | render a list of `Prog*` statements into the body |
| `replace_function_ir` | function path | render the whole function body/signature surface |
| `fallback_check` | target/term | read-only coverage probe: `ok:false` + `blockers` means use the CST path |

IR intent is explicit (`"engine": "ir"`) or implied by an `*_ir` op. If the
renderer cannot spell a construct, the adapter returns `ok:false` with a
populated `blockers` list and leaves the file untouched; the dispatcher can
then use the CST path. No partial render, no silent text fallback. See
[`governed-edits.md`](governed-edits.md).

### Markdown: sections are the graph

`dev_ast` is Python-specific; Markdown addresses are headings. `dev_edit`
dispatches `.md`/`.markdown` to the section adapter:

| Op | Target | Effect |
|---|---|---|
| `replace_section` | section title/path | replace heading + body + nested subsections |
| `replace_section_body` | section title/path | replace direct body, keep heading |
| `append_to_section` | section title/path | append at the end of the whole section |
| `insert_section_before` / `insert_section_after` | section title/path | insert a new section |
| `delete_section` | section title/path | delete the whole section |
| `replace_frontmatter` | file | replace/insert the leading `---` block |
| `replace_span` | line/col span | explicit span |

### JSON: document paths

`.json` dispatches to a **span-preserving** path adapter. A seed manifest is a
document tree; only the target value is re-rendered, so long descriptions,
key order and indentation elsewhere are byte-identical.

| Op | Path example | Effect |
|---|---|---|
| `set` | `["version"]` | set a scalar/object value |
| `merge` | `["nodes", 0, "attrs"]` | set each key of an object |
| `append` | `["nodes"]` / `["rules"]` | append to an array |
| `delete` | `["nodes", 1]` | delete an element/key |
| `replace_span` | line/col | explicit span |

### Rust/Lua: `CstNode` subtree edits

`.rs`/`.lua` dispatch to the lossless `CstNode` graph from
`domains/ts_ingest.py`. Paths are child positions (`child[2].child[0]`);
leaves carry exact text, so comments/whitespace outside the target survive.
The real backend uses `tree-sitter` + the language grammar (installed in this
`.venv`); when those are absent, the caller can supply a synthetic nested CST
via `cst_graph` (the same graph contract, caller as world adapter), or the edit
is refused honestly.

Reproduce the environment with:

```bash
uv pip install --python .venv/bin/python -r requirements-dev.txt
```

(`tree-sitter`, `tree-sitter-python`, `tree-sitter-rust`, `tree-sitter-lua`).

| Op | Target | Effect |
|---|---|---|
| `replace_node` | CST path | replace a subtree's flat text |
| `insert_before_node` / `insert_after_node` | CST path | insert raw text |
| `delete_node` | CST path | delete a subtree (conservative blank-line cleanup) |
| `wrap_node` | CST path | prefix + subtree + suffix |
| `replace_span` | char/byte/line span | explicit span |

No symbol/definition addressing yet; CST paths plus `base_sha256` are the
stable address. See [`cst_edit.md`](cst_edit.md).

### Format dispatch

| Format | Adapter | Status |
|---|---|---|
| `.py` | AST paths + lossless Python CST; hub-IR-authored replacements via `*_ir` / `engine:"ir"` | v0 |
| `.md` / `.markdown` | section graph + line leaves | v0 |
| `.json` | document paths + span-preserving leaves | v0 |
| `.rs` | `edit/rust_edit.py` symbol ops plus `CstNode` graph | symbol/body/import/rename ops with parse gate; CST ops for node paths |
| `.lua` | `ts_ingest` `CstNode` graph | v0 CST ops; tree-sitter backend or a supplied synthetic graph |
| `.yaml` / `.toml` / others | — | refused rather than falling back to a text patch |

Adding a format means adding a parser + renderer for that format's block graph
and sharing the transaction contract. It does not add a new text-patch
convention.

Example script (preview by default):

```json
{
  "file": "domains/teach.py",
  "base_sha256": "<optional optimistic-concurrency check>",
  "ops": [
    {"op": "replace_node",
     "target": "body[12].body[1].value",
     "text": "_teach_impl(agent, type_, attrs)"}
  ]
}
```

CLI:

```bash
# preview: no write, returns changes + diff_view + before/after hashes
.venv/bin/python -m ozagia.core.memory ast domains/teach.py
.venv/bin/python -m ozagia.core.memory edit \
    --file domains/teach.py --script /tmp/edit.json

# apply: atomic write, backup under var/ocelot_dev_edits/backups,
# append an `edit` entry to the journal
.venv/bin/python -m ozagia.core.memory edit \
    --file domains/teach.py --script /tmp/edit.json --apply
```

Safety properties:

- **Preview first.** `apply=false` is the default; nothing is written.
- **Stale-base refusal.** Pass `base_sha256` (returned by `dev_file` or a
  previous preview) and the edit refuses if the file changed.
- **Parse gate.** Python results must `ast.parse`/`compile`; Markdown must
  have balanced fences; JSON must parse; a broken edit never reaches disk.
- **Lossless gate.** The leaf structure must reconstruct the source exactly
  before the edit; leaves outside the edit are byte-identical after it.
- **Atomic write + backup.** The original goes to
  `.ozagia/edits/backups/<ts>_<sha>_<name>`; the new text is written to
  a temp file and `os.replace`d.
- **Path safety.** The resolved path must stay under the repo root.
- **Recorded transaction.** The journal entry contains the op list, before/after
  hashes, backup path, and task label. The snapshot is marked stale; rebuild
  after the transaction.

What remains for the full graph-only edit path: route the generic AST ops
through the hub IR (`Prog*` + Rust `Render` rules) where the IR covers the
construct, and wire the existing `ts_ingest` CST for Rust/Lua. The current
layer is honest: semantic targets in, lossless CST out, diff as a view.

## Honest limits (v0)

- **Snapshot, not live.** Rebuild after structural changes; the snapshot does
  not watch the filesystem.
- **Imports + literal mentions, not a full call graph.** `File -imports-> File`
  and `Test -tests_module-> File` are resolved mechanically. There is no
  type-aware call graph or reference index yet.
- **Test coverage is a link, not a guarantee.** A test is linked when it
  imports the module, mentions a repo path, or mentions `seeds/<id>.json`.
  Direct symbol-mention matching is a text heuristic when the symbol name is
  distinctive.
- **Docs default to `docs/features` + root docs** to keep the build fast.
  Use `--docs all` when you need the research archive.
- **Seed items include every typed node in a manifest**, including large
  lexical/qualia tables. This is why the snapshot is ~137k nodes. If that
  becomes slow, add a `--seed-item-types` filter; do not hand-edit the dump.
- **Edit adapters are v0.** Python has symbol + generic AST-node ops; Markdown
  has section ops; JSON has path ops; HCL and YAML have their own adapters;
  Rust has a symbol-addressed adapter (`edit/rust_edit.py`) and the `CstNode`
  subtree adapter; Lua has the CST adapter only. Formats without an adapter
  (TOML, arbitrary text)
  are refused rather than silently patched. Rename is lexical and reported as
  such; scope-aware rename is a later graph pass.
- **Symbol graph is syntactic.** Callers and callees come from name, import and
  local-scope resolution only. `obj.method()` resolves by name, under the name
  rules. Dynamic dispatch, `getattr` and star re-exports are not followed. Tags are not extracted from a
  file that starts with a UTF-8 BOM (observed with tree-sitter), so such a file
  has no symbols in the graph. The tag cache is the exception for Python: since
  tag schema v3 its stdlib AST path drops one leading BOM, so Python tags match
  with or without it. The snapshot's own Python parse (`_python_parse`, which
  makes the Symbol nodes) also drops one leading BOM, so a BOM-prefixed Python
  file has the same Symbol nodes as the same file without one.
- **Precise mode is only as complete as the language server.** See the note in
  *Symbol graph and precise mode*.
- **Symbol graph CLI verbs.** `symbol-callers`, `symbol-callees`,
  `symbol-graph-impact` and `symbol-resolve` run the syntactic graph. `python -m
  ozagia.core.memory symbol-impact` is the existing LSP call-impact verb,
  not the symbol graph. The MCP tool is `dev_symbol_graph_impact`.
- **No LLM in the server.** It is deterministic and offline. The LLM is the
  coding agent's business; this surface only gives it better input.
- **No evaluation yet.** The next measurement is the A-vs-baseline ablation:
  same task, same model, with/without `dev_context`, compare success,
  regressions, tokens and latency. Until that is measured, this is a
  convenience, not a claim.

## Source

- `src/ozagia/core/memory.py` — builder, query layer, CLI.
- `src/ozagia/integrations/mcp/server.py` — stdlib MCP stdio server.
- `src/ozagia/edit/code_edit.py` — graph-addressed Python edit algebra
  (symbol + generic AST node ops, preview/apply, parse gate, backup).
- `scripts/ocelot_ir_edit.py` — hub-IR-authored Python replacements rendered
  by `domains/render_python`, spliced into the lossless CST.
- `src/ozagia/edit/cst.py` — Rust/Lua `CstNode` subtree edits (tree-sitter
  backend or a caller-supplied synthetic graph).
- `src/ozagia/core/repo_map.py` — tree-sitter tags, reference graph, personalized
  PageRank, token-budgeted repo map, and impact queries.
- `src/ozagia/eval/retrieval.py` + `evaluation/repo_map/` — the retrieval
  evaluation harness, explicit task set, and measured results.
- `src/ozagia/core/architecture.py` — deterministic hubs/cycles/coupling/
  dead-code/test-ratio report over the same graph.
- `src/ozagia/index/scip.py` — SCIP JSON normalization and repo-map edges.
- `src/ozagia/core/search.py` — BM25 + graph-PageRank lexical search.
- `src/ozagia/lsp.py` — stdio LSP client, server registry, diagnostics
  cache, symbol impact and rename preview.
- `src/ozagia/edit/markdown.py`, `src/ozagia/edit/json_edit.py` — the
  Markdown section and JSON path adapters.
- `src/ozagia/edit/dispatch.py` — format dispatcher.
- `src/ozagia/edit/lossless.py` — the leaf/trivia bridge shared by adapters.
- `src/ozagia/core/session.py` + `scripts/dev_session_workflow.json` — the
  replayable dev-session graph and its declarative transition table
  ([`session.md`](session.md)).
- `domains/py_cst_ingest.py` — Python `CstNode`/trivia ingestion, the twin of
  `domains/ts_ingest.py`; `flat_text` is byte-exact.
- `tests/test_dev_memory_migrated.py` — synthetic-repo gate.
- `docs/research/engine_substrate/GRAPH_INTERROGATE.md` — the read-only graph
  interrogation precedent this reuses (`GraphInterrogator` / DSL evaluator).
