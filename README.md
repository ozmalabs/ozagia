# ozagia

[Install a release](docs/install.md) · [Use the local console](docs/console.md) · [Inspect the project runner](docs/unattended_project_runner.md) · [Release and plan status](docs/roadmap.md)

For a first look, start with the installed version and its help. Source-tree experiments, live evaluation and unattended execution have separate prerequisites. No demo or design example authorizes a change to another project.

**Ozma advanced graph integration agent.** A live code graph for LLM coding
agents: index a repository into typed nodes (files, symbols, tests, docs,
imports, call edges), keep it current while the agent edits, and put it in the
agent's path. MIT licensed.

Ozagia uses [OzmaDelta](docs/unattended_project_runner.md#native-ozmadelta) for
outcome history, project dependencies and verified completion. The SDK binding
ships with Ozagia and runs locally without network access or installation flags.

### Experimental native workspace

Explore projects, sessions, inference routing, code graphs and Pack reviews
with the [native intent workspace](docs/results/native-workspace.md). Try
`ozagia-workspace --demo --terminal` in an interactive terminal. For the Qt
desktop, follow the [Linux build instructions](docs/results/native-host.md),
then run `ozagia-workspace --demo --section delivery` to follow one issue
through review and local Git publication. Demo changes disappear on exit by
default. [Opt in to saving named board views](docs/results/native-workspace-seventh.md)
to keep grouping and filter preferences between launches.
Local inspection is read-only and intended for trusted operators.
Use `ozagia-workspace --ollama` to [inspect local models](docs/results/native-workspace-fourteenth.md)
at `127.0.0.1:11434`, compare disk sizes and check loaded memory without sending prompts.
For a separate, opt-in [reviewed local evaluation](docs/results/native-local-read.md),
use `ozagia-local-read --live --qt` with `OZAGIA_EVAL_LIVE=1`. Add `--ask` to
choose an installed model and submit one disposable question. Code timelines
can [observe a trusted Unix socket](docs/results/native-feed.md) from the
[project worker feed](docs/results/native-feed-server.md).

For a [combined native inference workspace](docs/results/native-workspace-eighteenth.md), run
`OZAGIA_EVAL_LIVE=1 ozagia-inference --live --model gemma3:4b --state-dir "$HOME/.ozagia-example-chat"`.
It includes model comparison, conversation history, remaining token units and reviewed memory controls.
For a [persistent local conversation](docs/results/native-chat-owner.md) alone, run
`OZAGIA_EVAL_LIVE=1 ozagia-chat --live --model gemma3:4b --state-dir "$HOME/.ozagia-example-chat"`.
Messages are saved in plaintext in a private directory. The separate
[model controls](docs/results/native-models.md) use
`OZAGIA_EVAL_LIVE=1 ozagia-local-models --live --qt` to review a load or unload.
See [signed runtime startup](docs/results/native-runtime.md) for optional
verification before Qt loads, and [local notification delivery](docs/results/native-notify.md)
to receive redacted project events independently of the workspace.

### Native graphs and document editing

Discover the operations available for a file with `dev_file` (`path` and
`action: "capabilities"`) or the CLI:

```bash
ozagia-edit --root . --file report.md --action capabilities
ozagia-edit --root . --file report.md --action inspect
ozagia-edit --root . --file report.md --action history
```

`inspect`, `graph` and `observe` return the current graph and revision.
`validate` checks provider readability or code projection consistency. `history`
lists the latest 100 local edit receipts even after deletion. Preview with
`dev_edit` or `--script`, then add **both** `base_sha256` and `review` from
the preview to the original script before applying. This is a breaking change
for callers that previously applied unpinned scripts. The review hash binds the
checkout, target, operations, base, candidate and current identity. It proves
consistency; local automated admission does not authenticate a human approval.
See [governed edits](docs/governed-edits.md) for recovery and multi-file work.

Markdown and Word use the bundled SDK representation registry. Other trusted
packages can register `ozma.representation.v1` entry points for new extensions
without changing Ozagia. Restart after installation. Providers run in-process;
only install trusted code. Existing code and reserved adapter extensions take
precedence. The SDK also reads its bounded single-sheet XLSX profile without
evaluating formulas. See the [provider contract and example](https://github.com/ozmalabs/ozma-sdk/blob/2f53eaa/docs/representation-providers.md).

The ordinary index records an OzmaDS `org.ozma.data.code-graph/1` head for
supported source files under the parse limit. `dev_file` exposes `attrs.code_graph`;
use `code_graph: true` or `DevMemory.code_graph(path)` for the validated document.
Rust uses `language: rust` and its grammar ships as a default dependency. Other
languages without a grammar can retain an opaque byte projection. A standalone `.ozgraph` file
holds a native JSON graph. A root `program.json` with graph authority owns the
source projection named by its tree. Check `drift` before editing. Ordinary
indexing never converts or overwrites source files. Source-derived graphs are
reconstructed on demand and reject stale heads. Reindex after changing providers.

Installed SDK language packages register an `ozma.code_graph.v1` Python entry
point named for the file extension. The provider takes `(relative_path, bytes)`
and returns a lossless source-authority graph. Install only trusted providers.
No Ozagia changes are required for discovery, validated reads and compatible
`identifier` / `integer` token edits. Supply `graph_head` and an op such as
`{"op":"rename","id":"NODE","before":"old","after":"new"}`. Semantic rename,
compiler checks and cross-file references remain language-specific.

For Word, `dev_file` returns `base_sha256` and editable direct WordprocessingML
runs. `dev_edit` and `ozagia-edit --root ROOT --script edit.json` preview the
same operations. Preview this script first, add the two pins, then use
`apply: true` in MCP or `--apply` on the CLI:

```json
{"file":"report.docx","ops":[{"op":"replace_run","paragraph":0,"run":0,"before":"Draft","after":"Approved"}]}
```

Indices start at zero. Signed packages and tracked or field-bearing target paragraphs are
refused. `replace_run` edits plain runs directly. Use `suggest_run` with the same
fields plus `author` for Word Track Changes in the existing package. Both keep
run formatting and unrelated parts. `lxml` is installed by default.
For `.md` and `.markdown`, use e.g. `{"op":"replace_section_body","section":"Status","text":"Approved"}`.
Applied scripts return an OzmaDelta `delta_point` and a backup; `delta_error`
reports an unavailable edit ledger after a successful write. Keep local state
private because it contains document edits and backups.

Status: alpha. The library, the MCP server, the OpenCode capture plugin and
the agent harnesses work; the Claude Code, Codex and Kiro hooks are implemented
but untested against a live host. Measurements are in `docs/results/`; plans in `docs/plans/`; release sequencing
and the current plan audit in [`docs/roadmap.md`](docs/roadmap.md).
A generated reference for this repository's own shape (layout, modules, docs,
entry points and commands) is [`REPO_SHAPE.md`](REPO_SHAPE.md), produced by
`ozagia overview` ([docs/repo_shape.md](docs/repo_shape.md)).

The [Ozma protocol research](docs/research/ozma_protocol/README.md) is
preserved here as a design basis for Ozagia's future model interfaces. Its
historical drafts and implementation are reference material, not a claim of
current protocol conformance.

## Install

```bash
curl -fsSL https://ozagia.com/install | bash
cd /path/to/your/repo
ozagia                     # Ozagia's conversational terminal in this workspace
```

The installer puts a self-contained ozagia (its own Python, with the
tree-sitter parsers) and a pinned OpenCode release under `~/.ozagia`, checks
every download's sha256, and adds `~/.ozagia/bin` to PATH. Linux (x64, arm64,
glibc) and macOS (arm64, x64). `ozagia self check --tui` verifies the install;
`ozagia self upgrade` and `ozagia self uninstall` manage it. See
[docs/install.md](docs/install.md); releases are made as in
[docs/release.md](docs/release.md).

## What it does

- **Graph index**: files, symbols, tests, docs, imports, git history and known
  failures as one graph snapshot, with project-specific nodes added by
  adapters.
- **Retrieval**: ranked repo map (PageRank over references), fused lexical and
  graph code search, symbol-level callers, callees and impact, architecture
  summary. Optional language-server refinement (pyright, rust-analyzer).
- **Graph-addressed edits**: Python symbol and AST ops, Rust/Lua CST ops,
  Markdown section ops, JSON path ops, HCL block/attribute ops and optional
  comment-preserving YAML path ops. Preview by default, base hash check,
  atomic write, backup. A diff is output only, never input.
- **Review**: deterministic review of a commit range (`ozagia-review`) or of the
  whole repository (`ozagia review-repo`: import cycles, test gaps, dead
  symbols, stale doc references, security hygiene, ops sources, lock files),
  with stable finding ids and graph keys. No model calls.
- **Deep review**: `ozagia deep-review` composes an offline-by-default,
  subject-based report across security, performance, failure modes, data
  structures, scalability, architecture, tests, dependencies, operations,
  docs/API and correctness; per-subject coverage, bounded `evidence/` excerpts,
  `findings.json`, a manifest, baseline deltas and a caller-selected
  `--fail-on` gate.
  `--profile change` (alias `review-change`) is a compact `HEAD~1..HEAD` range
  preset; `--range` adds change-set review and `--profile-report` adds measured
  profile evidence. External scanners run only when named with `--security-tool`;
  `--security-network` is a separate opt-in, and per-tool provenance is
  recorded. Dependencies include local licence/version inventory, optional
  exact-version matching or OSV-style introduced/fixed ranges against an
  explicit local advisory file (range matching supports Node/Rust strict
  SemVer, `v`-prefixed Go and Python PEP 440; Ruby, Composer and Maven are
  exact-version only; Ruby matches only Bundler `GEM` source pins, not
  Git/path pins), and `sbom.json` with CVE state
  unknown. `ozagia-status` has a read-only `reviews`
  section. An optional `--model-pass` (requires `--live` and
  `OZAGIA_EVAL_LIVE=1`) writes advisory, unverified, role-mapped candidates to
  `model-review.json` under time/request/token/cost budgets, with optional
  Ocelot candidate clustering; candidates never block. ([docs/deep_review.md](docs/deep_review.md))
- **Evals**: a leakage-checked retrieval eval, a break/fix agent eval with
  selectable agent backends (OpenCode, Claude Code), and an index bench.
- **Profiles**: `ozagia profile` reads existing cProfile, Speedscope/py-spy,
  Chrome/Node CPU, folded `perf`, OTLP trace/metric and Prometheus text
  artifacts; joins active frames to graph symbols, callers and impact; and
  reports hotspots, paths, service operations, metrics and baseline changes.
  `ozagia profile run --allow-exec` collects one explicitly approved cProfile,
  py-spy or Node run under the resource policy. Offline by default
  ([docs/profiling.md](docs/profiling.md)).

## Ways to use it

| depth | how | status |
|---|---|---|
| Library | `from ozagia.core.memory import DevMemory, build_index` | works |
| MCP server | `ozagia mcp`: any MCP client (OpenCode, Claude Code, Cursor, ...) gets the graph tools next to its own | works |
| Engine surface | `OZAGIA_SURFACE=engine`: one stateful `graph` tool with compact rows, token budgets, `known` deltas and bounded fork-isolated background speculation with a thread fallback ([docs/graph_engine.md](docs/graph_engine.md)) | new; no model-task gain measured |
| External tools | `ozagia-toolchain`, the daemon `toolchain` op, MCP `dev_tools` and a session-brief block: capability readiness and missing-tool diagnosis for documents/PDF/OCR/office, media, browser/research, data, ops, design and communication work; optional `pdf`/`ocr`/`image`/`office`/`media`/`data` extras; install previews with approval, network and sudo gates ([docs/toolchain.md](docs/toolchain.md)) | discovery only; never installs |
| OpenCode plugin | captures `read`/`grep`/`glob`/`edit`/`write`/`shell` and carries out their intent on the graph daemon; `ozagia install opencode` | works (OpenCode 2.3, live smoke runs) |
| Claude Code hooks | partial capture: graph context after each tool, git ref refusal; `ozagia install claude` | implemented, untested live |
| Codex hooks | graph context after shell commands and patches, git ref refusal, a session brief, the MCP server and an `AGENTS.md` section; `ozagia install codex` ([docs/codex.md](docs/codex.md)) | implemented, untested live |
| Kiro CLI hooks | git ref refusal, node-key reads answered from the graph, graph refresh after edits, a session brief, the MCP server; `ozagia install kiro` ([docs/kiro.md](docs/kiro.md)) | implemented, untested live |
| Harness | `ozagia agent`: an OpenCode session with the daemon and plugin set up and torn down for you ([docs/harness.md](docs/harness.md)); `python -m ozagia.harness.native`: a small agent loop over any OpenAI-compatible API, with or without the graph ([docs/native_loop.md](docs/native_loop.md)) | implemented; the eval's live runs use the same pieces |
| Infrastructure | Opt-in source-only Terraform, Kubernetes and related infrastructure graph/context ([docs/iac_context.md](docs/iac_context.md)) | experimental, partial static analysis |
| SRE/IaC operations | Opt-in job waiting, nested command/network relays, ops receipts, supplied live-state snapshots, offline IaC checks and dry-run preflight ([docs/sre_operations.md](docs/sre_operations.md), [docs/relay.md](docs/relay.md)) | experimental; live paths default off |
| Workspace checks | `ozagia-worktree`, `ozagia-resources`, `ozagia-files`: worktree/branch drift and commit/merge/push policy, host/disk admission checks, created-file ledger and Markdown routing ([docs/worktree.md](docs/worktree.md), [docs/resources.md](docs/resources.md), [docs/files.md](docs/files.md)) | read-only; cleanup is dry-run |
| OpenCode GUI add-in | Graph, status and test-plan side panel plus commands, backed by a server RPC over the ozagia CLIs ([docs/opencode_addin.md](docs/opencode_addin.md)) | read-only; build/typecheck verified against OpenCode 2.3 |
| Goals | `ozagia goal`: repo-level goals whose targets and criteria are graph keys, checked against the graph, the working tree and the test record; claimed by sessions, named in the daemon's after-edit lines and the session brief; `ozagia goal from-review` turns a `review-repo` finding into a goal that is met only after a later review no longer reports it ([docs/goals.md](docs/goals.md)) | new; no live harness runs yet |
| Python environments | `ozagia env [--for PATH]`, MCP `dev_environment`: the project's interpreters (venvs, the source repo's venv for a worktree, lock-file tools, command docs, PATH), what each can import, and which one can run given files; used for the eval's check interpreter and the review's import findings ([docs/environments.md](docs/environments.md)) | new; probes interpreters only with `python -I -c` |

## Quick start (from source)

```bash
uv pip install -e '.[all]'          # or: pip install -e '.[all]'
cd /path/to/your/repo
ozagia index                        # builds or refreshes .ozagia/graph.json
ozagia-memory search "retry backoff"
ozagia-memory context "make the retry loop give up after five attempts"
```

Add `.ozagia/` to the repository's `.gitignore`.

OpenCode with the graph in its path (needs `opencode` on PATH):

```bash
ozagia agent --prompt "make tests/test_retry.py pass" -m vllm/qwen3.8-27b
ozagia agent --clone --prompt-file task.txt   # in a throwaway clone of HEAD
ozagia agent                                  # the interactive TUI
ozagia agent --opencode-ui                    # alternatively use OpenCode's own UI
```

Each session builds or refreshes the snapshot, starts the graph daemon,
installs the plugin, runs OpenCode, and removes the plugin and stops the
daemon afterwards, also on Ctrl-C. See [docs/harness.md](docs/harness.md).
For the Ozagia workspace UI, see the [console guide](docs/console.md) for
keyboard shortcuts, mouse controls, and terminal requirements.
When developing or reviewing a terminal UI in this checkout, OpenCode can
load the vendored design skill with `@tui-design`. Use it alongside
`@ozagia-tui-ux` for Ozagia-specific interaction rules.

When OpenCode exposes its V2 session context hook, the plugin also uses the
current request and recent conversation to retrieve a small, source-attributed
graph hint before a model call. It omits hints when the snapshot cannot be
verified as fresh. The hint is capped at 1,600 characters (an approximate,
model-dependent token budget), and can recur on later model calls; its effect
on total tokens and elapsed time depends on the task. Prompts and history are
not written to the daemon journal. The hook is optional and falls back if the
daemon or hook is unavailable.

MCP (OpenCode `opencode.json`):

```json
{
  "mcp": {
    "ozagia": {
      "type": "local",
      "command": ["/path/to/venv/bin/python", "-m", "ozagia.integrations.mcp.server"],
      "environment": {"OZAGIA_ROOT": "/path/to/your/repo"}
    }
  }
}
```

## Configuring a repository

Without configuration ozagia indexes the whole checkout, skipping the usual
build and cache directories. A `.ozagia.toml` at the root narrows the source
directories, sets the docs to index, extra import roots and skip names, and
names adapters. The full schema is in `src/ozagia/config.py`.

```toml
[index]
source_dirs = ["src", "tools"]
test_dirs = ["tests"]
docs = ["README.md", "docs/**/*.md"]

[adapters]
modules = ["tools.my_adapter:register"]
```

An adapter is a `register(registry)` function that adds indexers (extra node
and edge types), edit engines, MCP tools or graph queries. See
`src/ozagia/adapters.py`. Ocelot's adapter
(`tools/ozagia_ocelot_adapter.py` in https://github.com/ozmalabs/ocelot) is a
worked example: it adds seed manifests and rules as graph nodes.

## Research mode

Use `ozagia-mcp --mode research --root /path/to/workspace` for source-backed
research graphs, or `--mode combined` to expose research and coding tools
together. Coding mode remains the default. Research mode includes bibliography
import/export, open-access artifact fetch with content hashes, PDF/TEI text
extraction, BM25 and optional hybrid vector search, citation-graph traversal,
citation-context candidates, evidence tables, screening decisions,
manuscript bundles with citation checks, structured review plans with
multi-model runs and reconciliation, steelman/red-team arguments, structured
extraction with effect sizes, risk-of-bias/certainty appraisal, contradiction
scanning, living-review alerts and a theory-competition ledger with graded
compatibility and shared-evidence analysis. See
[research mode](docs/research.md) for setup, optional dependencies and
model/Lean limitations, [structured review](docs/research/review.md) for the
review matrix, [synthesis](docs/research/synthesis.md) for
extraction/appraisal/alerts, [theory competition](docs/research/theory.md) for
rivals and evidence basis, [paper review](docs/research/paper_review.md) for the
end-to-end structured review, [PDF extraction](docs/research/pdf.md) for
claim candidates, [source formats](docs/research/sources.md) for books, notes,
websites and epistemic holdings, and
[external providers](docs/research/providers.md) for the opt-in scraper
boundary.

## Origin

ozagia was extracted, with its history, from the Ocelot repository, where it
was built as Ocelot's dev tooling. Most docs under `docs/` still use Ocelot as
the example repository, and `docs/results/` holds the measurements made on
Ocelot.

## Development

See `AGENTS.md`.
