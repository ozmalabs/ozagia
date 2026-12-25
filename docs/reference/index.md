# ozagia reference

> **Generated file.** Built by `scripts/docs/generate_docs.py` from `pyproject.toml`, `src/ozagia/` (ozagia `0.1.5.dev0`). Do not edit by hand: change the source code and regenerate.

Generated from the code by `scripts/docs/generate_docs.py`: the command inventory from `[project.scripts]`, the command pages from each module's argparse tree, the MCP pages from the server's tool lists, and the configuration page from the settings registry. Regenerate after changing any of them.

## Commands (60)

| command | what it does | reference |
|---|---|---|
| `ozagia` | The ozagia command: the graph, the daemon, the integrations and the agent. | [cli/ozagia.md](cli/ozagia.md) |
| `ozagia-memory` | ozagia.core.memory — a mechanical repo-memory index and query layer. | [cli/ozagia-memory.md](cli/ozagia-memory.md) |
| `ozagia-view` | render a graph snapshot through a data-defined aperture | [cli/ozagia-view.md](cli/ozagia-view.md) |
| `ozagia-status` | read-only workspace, resource, file, runtime, daemon and snapshot status | [cli/ozagia-status.md](cli/ozagia-status.md) |
| `ozagia-session-profile` | Read-only, metadata-only aggregation of daemon session activity. | [cli/ozagia-session-profile.md](cli/ozagia-session-profile.md) |
| `ozagia-settings` | inspect the typed settings registry and preview writes | [cli/ozagia-settings.md](cli/ozagia-settings.md) |
| `ozagia-tasks` | validate, preview, run and report bounded tasks | [cli/ozagia-tasks.md](cli/ozagia-tasks.md) |
| `ozagia-task-library` | browse, validate and copy built-in task classes | [cli/ozagia-task-library.md](cli/ozagia-task-library.md) |
| `ozagia-research-ui` | render a recorded research investigation as a read-only JSON or HTML view | [cli/ozagia-research-ui.md](cli/ozagia-research-ui.md) |
| `ozagia-log-inspect` | bounded, redacted inspection of explicitly listed local logs (OpenCode, daemon journal, eval results, JSONL/text) | [cli/ozagia-log-inspect.md](cli/ozagia-log-inspect.md) |
| `ozagia-models` | inspect available models and resolve a task's model | [cli/ozagia-models.md](cli/ozagia-models.md) |
| `ozagia-testing` | inspect the test policy and plan affected tests | [cli/ozagia-testing.md](cli/ozagia-testing.md) |
| `ozagia-actions` | Command line for preview-first process and connection actions. | [cli/ozagia-actions.md](cli/ozagia-actions.md) |
| `ozagia-repo-scan` | advisory, read-only repository scan | [cli/ozagia-repo-scan.md](cli/ozagia-repo-scan.md) |
| `ozagia-upstream` | consent-based, redacted local field-improvement bundles; nothing is uploaded | [cli/ozagia-upstream.md](cli/ozagia-upstream.md) |
| `ozagia-module-build` | preview-first module scaffolding from a repo-scan report | [cli/ozagia-module-build.md](cli/ozagia-module-build.md) |
| `ozagia-ocelot-code` | optional Ocelot structural clustering for code findings; Ocelot is never installed or downloaded | [cli/ozagia-ocelot-code.md](cli/ozagia-ocelot-code.md) |
| `ozagia-hooks` | opt-in Git hooks for the worktree commit/push policy | [cli/ozagia-hooks.md](cli/ozagia-hooks.md) |
| `ozagia-console` | serve a loopback-first Ozagia project console | [cli/ozagia-console.md](cli/ozagia-console.md) |
| `ozagia-workspace` | Explore Ozagia through the experimental local native intent workspace. | [cli/ozagia-workspace.md](cli/ozagia-workspace.md) |
| `ozagia-span` | Inspect one trusted, locally exported OzmaSpan occurrence without network access. | [cli/ozagia-span.md](cli/ozagia-span.md) |
| `ozagia-why` | Explain an authorized performance capture, or sample local host pressure explicitly. | [cli/ozagia-why.md](cli/ozagia-why.md) |
| `ozagia-hardware` | Read two local Linux interface counters, with explicit graph identity and no exporter. | [cli/ozagia-hardware.md](cli/ozagia-hardware.md) |
| `ozagia-storage` | Sample one Linux block device through sysfs, without issuing device I/O. | [cli/ozagia-storage.md](cli/ozagia-storage.md) |
| `ozagia-pcie` | Describe one Linux PCIe path from negotiated sysfs values, without measuring traffic. | [cli/ozagia-pcie.md](cli/ozagia-pcie.md) |
| `ozagia-gpu` | Observe one explicitly selected local NVIDIA GPU once, without generating load. | [cli/ozagia-gpu.md](cli/ozagia-gpu.md) |
| `ozagia-host-sensors` | Explicit local aggregate CPU occupancy and available memory; no process data. | [cli/ozagia-host-sensors.md](cli/ozagia-host-sensors.md) |
| `ozagia-notify` | Opt-in local notification delivery, independent of the native UI. | [cli/ozagia-notify.md](cli/ozagia-notify.md) |
| `ozagia-local-read` | One reviewed fixed or operator-entered question against a local Ollama model. | [cli/ozagia-local-read.md](cli/ozagia-local-read.md) |
| `ozagia-chat` | Review each turn of a private conversation with a trusted local Ollama service. | [cli/ozagia-chat.md](cli/ozagia-chat.md) |
| `ozagia-local-models` | Review one local Ollama load or unload from the current inventory. | [cli/ozagia-local-models.md](cli/ozagia-local-models.md) |
| `ozagia-inference` | Inspect inventory, review local chat and manage one explicitly named deployment. | [cli/ozagia-inference.md](cli/ozagia-inference.md) |
| `ozagia-worker-feed` | Stream one registered project's scoped Studio snapshots to local Linux readers. | [cli/ozagia-worker-feed.md](cli/ozagia-worker-feed.md) |
| `ozagia-managed-workspace` | Launch the signed workspace using the machine's runtime policy. | [cli/ozagia-managed-workspace.md](cli/ozagia-managed-workspace.md) |
| `ozagia-verified-workspace` | Launch the workspace with mandatory signed runtime verification. | [cli/ozagia-verified-workspace.md](cli/ozagia-verified-workspace.md) |
| `ozagia-build-native` | Build the optional Linux display host from the wheel sources and a trusted SDK checkout. | [cli/ozagia-build-native.md](cli/ozagia-build-native.md) |
| `ozagia-security` | advisory, offline security and antipattern scan | [cli/ozagia-security.md](cli/ozagia-security.md) |
| `ozagia-secrets` | secret references, provider status and redacted checks | [cli/ozagia-secrets.md](cli/ozagia-secrets.md) |
| `ozagia-library-hints` | advisory library-first hints for a diff or changed list | [cli/ozagia-library-hints.md](cli/ozagia-library-hints.md) |
| `ozagia-toolchain` | external-tool discovery, capability readiness and install previews (never installs) | [cli/ozagia-toolchain.md](cli/ozagia-toolchain.md) |
| `ozagia-languages` | per-language support packages, detection and installs | [cli/ozagia-languages.md](cli/ozagia-languages.md) |
| `ozagia-supply-chain` | offline supply-chain attack detection (never fetches, installs or executes project code) | [cli/ozagia-supply-chain.md](cli/ozagia-supply-chain.md) |
| `ozagia-review` | deterministic, graph-aware review of a BASE..HEAD diff | [cli/ozagia-review.md](cli/ozagia-review.md) |
| `ozagia-ocelot` | resolve, install and verify a separate Ocelot checkout; Ocelot is not bundled and is never downloaded implicitly | [cli/ozagia-ocelot.md](cli/ozagia-ocelot.md) |
| `ozagia-ocelot-workspace` | query an indexed Ocelot checkout: seed impact, a scoped test plan, agent context, the Rust/Python/seed bridge, research links, validation, preview-first seed/boot editing, and a read-only engine/worktree doctor | [cli/ozagia-ocelot-workspace.md](cli/ozagia-ocelot-workspace.md) |
| `ozagia-worktree` | read-only worktree, branch, drift and policy checks | [cli/ozagia-worktree.md](cli/ozagia-worktree.md) |
| `ozagia-resources` | read-only host resources, history and admission checks | [cli/ozagia-resources.md](cli/ozagia-resources.md) |
| `ozagia-files` | track created files and route Markdown without deleting | [cli/ozagia-files.md](cli/ozagia-files.md) |
| `ozagia-mcp` | ozagia.integrations.mcp.server — stdio MCP server over the dev-memory snapshot. | [cli/ozagia-mcp.md](cli/ozagia-mcp.md) |
| `ozagia-research` | Integration layer for research graph, source lookup and mechanical checks. | [cli/ozagia-research.md](cli/ozagia-research.md) |
| `ozagia-edit` | ozagia.edit.code_edit — graph-addressed structural edits for Python source. | [cli/ozagia-edit.md](cli/ozagia-edit.md) |
| `ozagia-reason` | Ozagia graph projection, bounded context selection and Ocelot transport. | [cli/ozagia-reason.md](cli/ozagia-reason.md) |
| `ozagia-pack` | Build and inspect OzmaPack snapshots and publish reviewed resource replacements. | [cli/ozagia-pack.md](cli/ozagia-pack.md) |
| `ozagia-symbols` | ozagia.core.symbol_graph — symbol-level callers, callees and impact. | [cli/ozagia-symbols.md](cli/ozagia-symbols.md) |
| `ozagia-eval` | ozagia.eval.agent — end-to-end task-success harness for coding agents. | [cli/ozagia-eval.md](cli/ozagia-eval.md) |
| `ozagia-eval-retrieval` | ozagia.eval.retrieval — deterministic, offline retrieval evaluation. | [cli/ozagia-eval-retrieval.md](cli/ozagia-eval-retrieval.md) |
| `ozagia-eval-benchmarks` | Hugging Face benchmark ingestion and retrieval verification. | [cli/ozagia-eval-benchmarks.md](cli/ozagia-eval-benchmarks.md) |
| `ozagia-bench` | ozagia.eval.bench — timing bench for the warm repo index. | [cli/ozagia-bench.md](cli/ozagia-bench.md) |
| `ozagia-profile` | Join profiler/telemetry artifacts to the repository graph | [cli/ozagia-profile.md](cli/ozagia-profile.md) |
| `ozagia-recipe` | Convert DeepSeek API requests and render V4/V4.1 prompts. | [cli/ozagia-recipe.md](cli/ozagia-recipe.md) |

## MCP tools

| surface | tools | reference |
|---|---|---|
| coding (default) | 98 | [mcp/coding.md](mcp/coding.md) |
| research | 107 | [mcp/research.md](mcp/research.md) |
| combined | 204 | [mcp/combined.md](mcp/combined.md) |
| graph (`--surface graph`) | 12 | [mcp/graph.md](mcp/graph.md) |

## Configuration

[config.md](config.md) — the settings registry and the `.ozagia.toml` model.
