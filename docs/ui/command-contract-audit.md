# Installed command inventory and contract audit

Static entrypoint index for the current checkout. The command/target pairs below are generated from `[project.scripts]` in `pyproject.toml`. Runtime `--help` output was captured for every installed script using Python 3.13; see the [snapshot index](cli-help/index.tsv), the [44 root-subcommand snapshots](cli-help/root-subcommands/index.tsv), and their per-command files.

**Coverage:** 41 installed commands. This establishes names and Python targets, not complete behavior parity.

**Runtime help probe:** all 41 entrypoints exited 0 and produced stdout under
Python 3.13. A second probe invoked `ozagia <subcommand> --help` for all 44
visible root subcommands; all exited 0. Snapshots include byte counts and
SHA-256 digests. These probes verify parser startup and capture the top-level
help contract; they do not exercise operation handlers, writes, auth, or error
paths.

**Nested-help crawl:** the initial 563-file set included 294 false paths for
`agent-service`, `project`, and `install`. Those parsers take a positional
action choice, so repeated parent help did not establish a nested invocation.
The false paths were removed; the index now has 269 snapshots. An independent
source/usage review found 16 intermediate parsers and 253 apparent leaf help
snapshots in that set. The crawl hit its 500 new-probe limit with 385 queued
candidates, so operation coverage remains incomplete.

| Command | Current target | Migration boundary |
|---|---|---|
| `ozagia` | `ozagia.cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-memory` | `ozagia.core.memory:main` | ozagia-store / index / CLI (split pending) |
| `ozagia-view` | `ozagia.view_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-status` | `ozagia.status_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-session-profile` | `ozagia.session_profile_cli:main` | ozagia-profile |
| `ozagia-settings` | `ozagia.settings_cli:main` | ozagia-settings / config |
| `ozagia-tasks` | `ozagia.tasks_cli:main` | ozagia-work / process |
| `ozagia-task-library` | `ozagia.task_library_cli:main` | ozagia-work / process |
| `ozagia-research-ui` | `ozagia.research_ui_cli:main` | ozagia-research |
| `ozagia-log-inspect` | `ozagia.log_inspect_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-models` | `ozagia.models_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-testing` | `ozagia.testing_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-actions` | `ozagia.actions_cli:main` | ozagia-work / process |
| `ozagia-repo-scan` | `ozagia.repo_scan_cli:main` | ozagia-store / index / CLI (split pending) |
| `ozagia-upstream` | `ozagia.upstream_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-module-build` | `ozagia.module_build_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-ocelot-code` | `ozagia.ocelot_code_cli:main` | ozagia-ocelot / host adapter |
| `ozagia-hooks` | `ozagia.hooks_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-console` | `ozagia.console:main` | ozagia-console / Axum gateway |
| `ozagia-security` | `ozagia.security_cli:main` | ozagia-security |
| `ozagia-secrets` | `ozagia.secrets_cli:main` | ozagia-security |
| `ozagia-library-hints` | `ozagia.library_hints_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-toolchain` | `ozagia.toolchain_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-languages` | `ozagia.languages_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-supply-chain` | `ozagia.supply_chain_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-review` | `ozagia.code_review_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-ocelot` | `ozagia.integrations.ocelot.__main__:main` | ozagia-ocelot / host adapter |
| `ozagia-ocelot-workspace` | `ozagia.integrations.ocelot.workspace_cli:main` | ozagia-ocelot / host adapter |
| `ozagia-worktree` | `ozagia.worktree_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-resources` | `ozagia.resources_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-files` | `ozagia.files_cli:main` | ozagia-cli + domain crate (see module ledger) |
| `ozagia-mcp` | `ozagia.integrations.mcp.server:main` | ozagia-mcp |
| `ozagia-research` | `ozagia.research.service:main` | ozagia-research |
| `ozagia-edit` | `ozagia.edit.code_edit:main` | ozagia-edit |
| `ozagia-symbols` | `ozagia.core.symbol_graph:main` | ozagia-store / index / CLI (split pending) |
| `ozagia-eval` | `ozagia.eval.agent:main` | ozagia-eval (support) |
| `ozagia-eval-retrieval` | `ozagia.eval.retrieval:main` | ozagia-eval (support) |
| `ozagia-eval-benchmarks` | `ozagia.eval.hf_benchmarks:main` | ozagia-eval (support) |
| `ozagia-bench` | `ozagia.eval.bench:main` | ozagia-eval (support) |
| `ozagia-profile` | `ozagia.profile_cli:main` | ozagia-profile |
| `ozagia-recipe` | `ozagia.deepseek_recipe.__main__:main` | ozagia-recipe |

## Contract findings

- Parser declarations establish option names, some defaults, and required arguments. Invalid argparse syntax generally exits with status 2; application exits and exception-to-status mapping vary by command.
- Root `ozagia`, `ozagia-memory`, and `ozagia-research` dispatch broad subcommand/operation sets. Top-level parser summaries do not define their per-operation schemas or effects.
- Mutation gates vary: `--apply`, `--confirm`, `--write`, `--allow-exec`, grant/approval, and live/network opt-ins appear across commands. These flags are not a unified authorization contract.
- Read/inspect commands can still write caches, reports, graph state, journals, or logs. The parser audit does not prove effects from option names alone.
- Stdout/stderr schemas, all return codes, target-path confinement, secret redaction, auth identity, and known external callers still need operation-level tracing.
- Do not remove aliases until Rust CLI output, exit behavior, side effects, installer/update behavior, and package data meet per-command parity and rollback requirements.

## Source-first dispatch routes still missing from the parser index

Nested help does not cover every executable route. The root `main()` rewrites
`check iac`, dispatches selected commands to other modules, handles hidden
`profile-run`, applies special `--` argument handling, and parses `install`
with `parse_known_args` (`src/ozagia/cli.py:2133`). `agent-service` dispatches
from a positional `op` choice (`src/ozagia/harness/agent_service.py:486`);
`project` similarly dispatches a positional `action`, and `install` a
positional `target`. These need source-first operation rows; they are not
represented as nested parser paths by the retained help index.

The next inventory revision should enumerate `[project.scripts]`, root
dispatch routes, aliases, delegates, and special argument rewrites first.
Then associate each canonical operation with its parser, handler, effects,
gates, output, exit cases, callers, tests and confidence. Help snapshots verify
parser contracts for these source-established operations; they do not define
the operation inventory.

The [source-derived dispatch route table](cli-dispatch-routes.tsv) now lists
the nine `project` positional actions, eleven `agent-service` operations, four
installer targets, and root rewrites/delegates/delimiter handling. These rows
establish dispatch targets and selected constraints from source. Effects,
authorization, output/error behavior, and rollback remain explicitly open.

This artifact is an entrypoint index and help snapshot, not a full command contract. D1 remains open until nested subcommand arguments/defaults, output/error/exit behavior, callers and effects are recorded per operation.

The [parser operation inventory](cli-operation-inventory.tsv) consolidates all
41 installed entrypoints, 44 root subcommands and 269 remaining nested
snapshots (354 rows). Fifteen nested paths have a captured descendant; 254 have
none in the bounded set. One additional intermediate parser was identified
from usage shape during independent review. A path with no captured descendant
is not necessarily a true leaf. Each row records parser usage and snapshot
digest; effects, outputs, authorization gates and non-help exit cases remain
unaudited. Positional-action operations and main-dispatch rewrites still need
source-first rows.
