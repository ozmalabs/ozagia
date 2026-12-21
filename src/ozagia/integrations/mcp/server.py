"""ozagia.integrations.mcp.server — stdio MCP server over the dev-memory snapshot.

An existing coding agent (OpenCode, Claude Code, Cursor, any MCP client) gets
the repository's graph memory as tools. The agent decides; the tools only
answer structural questions and record decisions/verification receipts.

`dev_seed` and `dev_rule` are listed only when the snapshot has `Seed` (resp.
`Rule`) nodes, which come from an adapter indexer. Adapters can add tools
(`Registry.add_mcp_tool`, see `ozagia.adapters`).

It is deliberately stdlib-only (no `mcp` package dependency) and READ-ONLY over
the graph, with one small append-only journal for decisions and verifications.
The graph itself is built by `ozagia.core.memory`.

Run (stdio):

    .venv/bin/python -m ozagia.integrations.mcp.server

Environment:
    OZAGIA_DUMP     snapshot path (default .ozagia/graph.json)
    OZAGIA_JOURNAL  journal path  (default .ozagia/journal.jsonl)
    OZAGIA_AUTOBUILD  "1" to build the snapshot on first start if absent
    OZAGIA_ROOT     checkout the tools act on (default: the current Git top level)
    OZAGIA_SURFACE  "full" (default), "graph" (the find/node/expand/impact/
                    edit/create/check/note verbs) or "engine" (one stateful
                    `graph` tool); `--surface` overrides it
"""
from __future__ import annotations

import argparse
import atexit
from contextlib import nullcontext
import importlib
import json
import math
import os
import re
import signal
import sys
import threading
import traceback
from pathlib import Path
from typing import Any, Callable

from ozagia.adapters import registry
from ozagia.config import repo_root, state_path
from ozagia.core.memory import (
    DevMemory,
    build_index,
)

SERVER_NAME = "ozagia"
BRIEF_URI = "ozagia://brief"
OVERVIEW_URI = "ozagia://overview"
SERVER_VERSION = "0.1.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
PROTOCOL_VERSION = "2025-06-18"
# Tool surfaces: "full" (the dev_* tools), "graph" (the eight verbs of
# `ozagia.integrations.mcp.graph_surface`) or "engine" (one stateful `graph`
# tool from `ozagia.core.graph_engine`). Adapter tools are in full and graph.
SURFACES = ("full", "graph", "engine")

# JSON-RPC error codes.
_E_PARSE = -32700
_E_INVALID_REQUEST = -32600
_E_METHOD_NOT_FOUND = -32601
_E_INVALID_PARAMS = -32602
_E_INTERNAL = -32603
# Largest Content-Length framed message the stdio reader accepts.
MAX_MESSAGE_BYTES = 64 * 1024 * 1024


# --------------------------------------------------------------------------- #
# tool schemas
# --------------------------------------------------------------------------- #
def _schema(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": required or [],
        "additionalProperties": False,
    }


_TOOLS: list[dict[str, Any]] = [
    {
        "name": "dev_context",
        "description": (
            "Build a cited context pack for a development task. Use this FIRST "
            "when starting a task in this repo: it returns the relevant seed / "
            "rule / file / symbol / test / doc nodes with file paths and line "
            "ranges, so you can read the actual source rather than guess. The "
            "pack includes bounded Ocelot dependency findings when available. "
            "These are suggestions for investigation."),
        "inputSchema": _schema({
            "task": {"type": "string",
                     "description": "Natural-language task or question."},
            "max_items": {"type": "integer", "default": 8,
                          "description": "Maximum context items (default 8)."},
            "mode": {"type": "string", "enum": ["auto", "outline", "full"],
                     "default": "auto",
                     "description": "auto: full top anchors, outlines for the rest."},
            "budget_tokens": {"type": "integer", "default": 6000,
                              "description": "Estimated token budget."},
        }, ["task"]),
    },
    {
        "name": "dev_brief",
        "description": (
            "Pre-load a compact repo brief: layout, build/test commands, key "
            "docs, recent commits, working-tree changes, known failures, and "
            "(optionally) a task context pack. Call it once at session start "
            "or when you need cheap orientation without reading many files."),
        "inputSchema": _schema({
            "task": {"type": "string",
                     "description": "Optional task to append as a context pack."},
            "budget_tokens": {"type": "integer", "default": 4000},
            "write": {"type": "boolean", "default": False,
                      "description": "Write .ozagia/brief.md too."},
        }),
    },
    {
        "name": "dev_overview",
        "description": (
            "One stable reference page for the repository: identity and package "
            "metadata, top-level layout, entry points, module responsibilities "
            "(from module docstrings), documentation map, architecture (when a "
            "tag cache exists), test-to-source links, commands/conventions and "
            "freshness. Deterministic and read-only; it never imports or runs "
            "the target. Use it when you need 'what is this repo and where do I "
            "start' without reading many files."),
        "inputSchema": _schema({
            "format": {"type": "string", "enum": ["markdown", "json"],
                       "default": "markdown"},
            "budget_tokens": {"type": "integer", "default": 6000,
                              "description": "Bound the Markdown response."},
            "max_modules": {"type": "integer", "default": 40,
                            "description": "Maximum modules listed."},
        }),
    },
    {
        "name": "dev_repo_map",
        "description": (
            "Ranked, token-budgeted repo map (tree-sitter tags + personalized "
            "PageRank). Use it when you need the shape of the codebase rather "
            "than full snippets: full outlines for the hottest files, public "
            "symbols for the middle, a listing for the tail. Task-named seeds/"
            "files become focus files."),
        "inputSchema": _schema({
            "task": {"type": "string", "default": ""},
            "budget_tokens": {"type": "integer", "default": 1500},
            "focus_files": {"type": "array", "items": {"type": "string"}},
            "force_refresh": {"type": "boolean", "default": False},
            "scip_path": {"type": "string",
                          "description": "Optional SCIP JSON export for precise edges."},
        }),
    },
    {
        "name": "dev_impact",
        "description": (
            "Transitive dependents of a file over the tree-sitter reference "
            "graph (who references symbols defined here). Use before changing "
            "a widely used module. Ocelot adds potential impact and evidence to recheck."),
        "inputSchema": _schema({
            "file": {"type": "string"},
            "depth": {"type": "integer", "default": 2},
            "scip_path": {"type": "string"},
        }, ["file"]),
    },
    {
        "name": "dev_architecture",
        "description": (
            "Deterministic architecture summary: hubs, reference cycles "
            "(Tarjan SCC), coupling, module boundaries, dead-code candidates "
            "(heuristic) and test/source ratio. File-level and syntactic; use "
            "LSP/SCIP for compiler-accurate answers."),
        "inputSchema": _schema({
            "top": {"type": "integer", "default": 15},
        }),
    },
    {
        "name": "dev_code_search",
        "description": (
            "Lexical hybrid code search: BM25 over paths/symbols/source lines, "
            "reranked by repo-map PageRank via reciprocal rank fusion. Use it "
            "to locate candidates, then dev_context/dev_repo_map to expand and "
            "LSP/SCIP for precise navigation."),
        "inputSchema": _schema({
            "query": {"type": "string"},
            "limit": {"type": "integer", "default": 20},
            "include_snippet": {"type": "boolean", "default": True},
        }, ["query"]),
    },
    {
        "name": "dev_scip",
        "description": (
            "Import a SCIP JSON export (from `scip print --json`) and return "
            "normalized definitions/references, repo-map edges and per-file "
            "counts. Real .scip protobuf requires protobuf + scip_pb2; absent "
            "bindings are refused honestly."),
        "inputSchema": _schema({
            "path": {"type": "string"},
            "summary_only": {"type": "boolean", "default": False},
        }, ["path"]),
    },
    {
        "name": "dev_search",
        "description": (
            "Search the repo graph by name/path/title/description. Returns "
            "node ids, types and labels. Use dev_file/dev_symbol/dev_seed for "
            "details, or dev_node for attrs and edges."),
        "inputSchema": _schema({
            "text": {"type": "string"},
            "types": {"type": "array", "items": {"type": "string"},
                      "description": "Optional type filter, e.g. ['Seed','Rule']."},
            "limit": {"type": "integer", "default": 20},
        }, ["text"]),
    },
    {
        "name": "dev_file",
        "description": (
            "Everything the graph knows about one file: symbols, tests, "
            "imports/imported_by, docs, known failures and recent commits. "
            "DOCX returns editable paragraph runs with zero-based addresses and base_sha256. "
            "Set code_graph=true for an indexed OzmaDS document. For SDK representations, use action=capabilities to discover operations and fields, then dev_edit for previews or application."),
        "inputSchema": _schema({
            "action": {"type":"string","enum":["capabilities","inspect","graph","validate","observe","history","paragraphs","analysis"]},
            "representation": {"type":"string", "description":"SDK representation for native JSON, e.g. ocelot-seed or ocelot-graph"},
            "aperture": {"type":"object", "description":"Page by section, offset, limit, budget and expected revision"},
            "code_graph": {"type":"boolean", "default":False},
            "path": {"type": "string",
                     "description": "Repo-relative path, e.g. domains/teach.py."},
        }, ["path"]),
    },
    {
        "name": "dev_symbol",
        "description": (
            "Find a function/class/struct/enum by name or qualname. Returns "
            "its file, line range, docstring, source snippet, tests and graph "
            "neighbours."),
        "inputSchema": _schema({
            "name": {"type": "string",
                     "description": "Exact or partial symbol name."},
        }, ["name"]),
    },
    {
        "name": "dev_outline",
        "description": (
            "Compact structural view of a file/symbol/seed/doc: signatures, "
            "docstring first lines, imports and test names, with line "
            "citations and no bodies. Use it to pre-load context cheaply; "
            "edit the real file, never this view."),
        "inputSchema": _schema({
            "target": {"type": "string",
                       "description": "File path, symbol, seed id, or doc path."},
        }, ["target"]),
    },
    {
        "name": "dev_query",
        "description": (
            "Look inside a JSON, YAML or TOML file by JSON pointer (RFC 6901) "
            "instead of loading it in Python or jq: an object's keys with "
            "type and size, an array's length and a slice of its items, or a "
            "scalar's value, with its line (JSON) and node key "
            "(json:<path>#<pointer>). Output is capped at 8 kB. YAML needs "
            "the iac-yaml extra; TOML is read-only."),
        "inputSchema": _schema({
            "path": {"type": "string",
                     "description": "Repo-relative file, or a key such as "
                                    "json:results/run.json#/runs/0."},
            "pointer": {"type": "string",
                        "description": "JSON pointer, e.g. /runs/0/score; "
                                       "empty or # is the root."},
            "format": {"type": "string", "enum": ["json", "yaml", "toml"],
                       "description": "Default: from the file suffix."},
            "offset": {"type": "integer", "default": 0,
                       "description": "0-based index of the first array "
                                      "item or object key shown."},
            "limit": {"type": "integer",
                      "description": "Items shown (default 20 array "
                                     "items, 50 object keys)."},
        }, ["path"]),
    },
    {
        "name": "dev_ast",
        "description": (
            "The Python AST graph for a file: structural paths "
            "(e.g. body[3].body[0].value), node types, line spans and "
            "previews. Use these paths as `target` for generic replace_node / "
            "insert_before_node / insert_after_node / delete_node / "
            "wrap_node ops."),
        "inputSchema": _schema({
            "file": {"type": "string", "description": "Repo-relative .py file."},
            "node": {"type": "string",
                     "description": "Optional AST path to show as a subtree."},
            "max_nodes": {"type": "integer", "default": 200},
        }, ["file"]),
    },
    {
        "name": "dev_edit",
        "description": (
            "Apply a GRAPH-ADDRESSED edit script. The ops are semantic, not a "
            "text diff: Python (replace_symbol, replace_body, insert_import, "
            "replace_node, insert_before_node, insert_after_node, delete_node, "
            "wrap_node, ...), Markdown (section ops), DOCX (replace_run: paragraph, run, before, after; suggest_run adds author for tracked revisions), JSON (path ops). Preview "
            "by default; "
            "copy review and base_sha256 from preview and set apply=true to write atomically (with a backup and journal "
            "entry). A raw diff/patch is refused; `diff_view` is output only."),
        "inputSchema": _schema({
            "file": {"type": "string",
                     "description": "Repo-relative code or document path, including .docx, .md and .markdown."},
            "ops": {"type": "array", "items": {"type": "object"},
                    "description": "Ordered semantic operations."},
            "graph_head": {"type":"string", "description":"Expected SDK head for rename/integer operations by node id."},
            "apply": {"type": "boolean", "default": False},
            "track":{"type":"object","description":"Separate review: send ops:[] and track.action state, suggest, comment, import or export. Include base_sha256 inside track after state. No acceptance authority."},
            "base_sha256": {"type": "string",
                            "description": "Required on apply: original revision from preview."},
            "review": {"type":"string","description":"Required on apply: exact review pin from preview."},
            "approvals":{"type":"object","description":"Reviewer IDs to base64 signatures when required by host policy."},
            "cst_graph": {"type": "object",
                          "description": "Optional synthetic/post-parsed CstNode graph for .rs/.lua when tree-sitter is unavailable."},
            "task": {"type": "string",
                     "description": "Optional journal task label."},
            "diagnostics": {"type": "boolean", "default": False,
                            "description": "set diagnostics=true to wait up to 8 s for language-server diagnostics on the edited file. Only after an applied write; skipped when no server is available. Ignored in preview."},
        }, ["file", "ops"]),
    },
    {
        "name": "dev_span_edit",
        "description": (
            "Replace an exact text span in a file. The span is located in the "
            "graph (the enclosing symbol/section/chunk key is returned), the "
            "edit is refused if it breaks the file's parse, applied atomically "
            "with a backup when apply=true, the graph is updated, and the "
            "result lists the graph delta and broken references (missing "
            "imported names, call arity mismatches). Preview by default."),
        "inputSchema": _schema({
            "file": {"type": "string", "description": "Repo-relative path."},
            "old_string": {"type": "string",
                           "description": "Exact text to replace; must be "
                                          "unique unless replace_all=true."},
            "new_string": {"type": "string",
                           "description": "Replacement text."},
            "replace_all": {"type": "boolean", "default": False},
            "apply": {"type": "boolean", "default": False},
            "base_sha256": {"type": "string",
                            "description": "Optional optimistic-concurrency check."},
            "task": {"type": "string",
                     "description": "Optional journal task label."},
        }, ["file", "old_string", "new_string"]),
    },
    {
        "name": "dev_key_edit",
        "description": (
            "Replace the WHOLE text of one node, named by its key: a symbol "
            "or test (sym:path::Name, test:path::test_x), a Markdown or TeX "
            "section (doc:path.md#section-slug as reads and outlines show it; "
            "#parent/child is accepted too), a "
            "line range (text:path#L10-L42) or a JSON value "
            "(json:path.json#/a/0). base_sha256 is the sha256 of the node's "
            "current text (node sha256 in region replies; the file's sha256 "
            "only when the node is the whole file); a missing, stale or "
            "file-only one is refused with the node's current text and its "
            "node sha256, so retry with that. Parse guard, backup, journal and graph update as "
            "dev_span_edit. Preview by default; apply=true writes."),
        "inputSchema": _schema({
            "key": {"type": "string",
                    "description": "Node key: sym:, test:, doc:<file>#<section>, "
                                   "text:<file>#L<a>-L<b>, json:<file>#<pointer>."},
            "new_text": {"type": "string",
                         "description": "The node's complete new text."},
            "base_sha256": {"type": "string",
                            "description": "sha256 of the node's current text "
                                           "(of the file, for a whole-file node)."},
            "apply": {"type": "boolean", "default": False},
            "task": {"type": "string",
                     "description": "Optional journal task label."},
        }, ["key", "new_text"]),
    },
    {
        "name": "dev_replace",
        "description": (
            "Replace a pattern across files (use it instead of a script that "
            "rewrites files). Literal by default; regex=true takes a Python re "
            "pattern and a replacement with \\1 / \\g<name> groups. Scope by "
            "globs and/or node keys (sym:, doc:<file>#<section>, "
            "text:<file>#L<a>-L<b>: only matches inside those spans); by "
            "default only text files (known text suffixes, no dotfiles such "
            "as .env; any_suffix=true for every file). Preview by default: "
            "per-file match counts, enclosing keys, a short diff, `shas` and "
            "`plan_id`. Apply with apply=true and the preview's plan_id "
            "(required; base_shas alone is not enough): a plan that changed "
            "since the preview (the request, a file's bytes, the set of "
            "files), a match count other than `expect`, a cap, the scan's "
            "deadline, or a file the replace would stop parsing refuses the "
            "whole batch before any write. Each file is written with a "
            "backup; if a write fails, the files written before it are "
            "restored, and `partial` is set only when a restore fails. One "
            "journal entry; the graph is updated. .git, the state dir, "
            "symlinks, binary and oversized files are never touched; "
            "gitignore=false also scans files .gitignore excludes."),
        "inputSchema": _schema({
            "pattern": {"type": "string",
                        "description": "Literal text, or a regex with regex=true."},
            "replacement": {"type": "string",
                            "description": "Replacement (regex groups allowed "
                                           "with regex=true)."},
            "regex": {"type": "boolean", "default": False},
            "flags": {"type": "string",
                      "description": "Regex flags as letters (i, m, s, x, a) "
                                     "or names (IGNORECASE,MULTILINE)."},
            "globs": {"type": "array", "items": {"type": "string"},
                      "description": "Root-relative globs (** crosses dirs; "
                                     "a glob without / matches base names)."},
            "keys": {"type": "array", "items": {"type": "string"},
                     "description": "Node keys whose spans restrict the matches."},
            "max_files": {"type": "integer",
                          "description": "Refuse when more files match "
                                         "(default 200)."},
            "max_matches": {"type": "integer",
                            "description": "Refuse when there are more matches "
                                           "(default 5000)."},
            "expect": {"type": "integer",
                       "description": "Refuse unless the total match count "
                                      "is exactly this."},
            "apply": {"type": "boolean", "default": False,
                      "description": "Write the change; needs plan_id."},
            "base_shas": {"type": "object",
                          "description": "Optional, with plan_id: the "
                                         "preview's `shas` (file -> sha256); "
                                         "apply refuses files changed since."},
            "plan_id": {"type": "string",
                        "description": "The preview's plan_id (required to "
                                       "apply): apply refuses any difference "
                                       "from the preview."},
            "allow_parse_errors": {"type": "boolean", "default": False},
            "gitignore": {"type": "boolean", "default": True,
                          "description": "false: also files .gitignore excludes."},
            "any_suffix": {"type": "boolean", "default": False,
                           "description": "true: every file, not only text "
                                          "suffixes; dotfiles included."},
            "task": {"type": "string",
                     "description": "Optional journal task label."},
        }, ["pattern", "replacement"]),
    },
    {
        "name": "dev_tests",
        "description": (
            "Tests covering a file, symbol or seed. Use before changing a "
            "module/seed to know the scoped gate, and after a change to record "
            "the verification command with dev_record."),
        "inputSchema": _schema({
            "target": {"type": "string",
                       "description": "File path, symbol name, or seed id."},
        }, ["target"]),
    },
    {
        "name": "dev_seed",
        "description": (
            "A seed's manifest: version, description, dependency closure, "
            "the rules/concepts/reflexes it ships, tests that mention it, and "
            "docs that document it."),
        "inputSchema": _schema({
            "seed_id": {"type": "string",
                        "description": "Seed id, e.g. gap_awareness."},
        }, ["seed_id"]),
    },
    {
        "name": "dev_rule",
        "description": (
            "Find a seed rule by name and show its seed, file and rule body. "
            "Use this before editing a rule so you see the existing match / "
            "where / effects rather than re-deriving them."),
        "inputSchema": _schema({
            "name": {"type": "string"},
        }, ["name"]),
    },
    {
        "name": "dev_node",
        "description": (
            "Show one graph node by integer id: type, attrs, source snippet "
            "and grouped neighbours. Ids come from dev_search/dev_context."),
        "inputSchema": _schema({
            "id": {"type": "integer"},
            "include_snippet": {"type": "boolean", "default": True},
        }, ["id"]),
    },
    {
        "name": "dev_neighbours",
        "description": (
            "Out- and in-neighbours of a node, grouped by edge type. Useful "
            "for dependency/seed/test/doc expansion."),
        "inputSchema": _schema({
            "id": {"type": "integer"},
            "edge": {"type": "string",
                     "description": "Optional edge type filter."},
        }, ["id"]),
    },
    {
        "name": "dev_stats",
        "description": "Snapshot histograms and repo summary.",
        "inputSchema": _schema({}),
    },
    {
        "name": "dev_changed",
        "description": (
            "Working-tree changes from `git status --porcelain`, with graph "
            "links for changed files. Use it to see what the current session "
            "has touched, whether the snapshot is stale, and whether "
            "`dev_refresh` has files to reingest."),
        "inputSchema": _schema({
            "all": {"type": "boolean", "default": False,
                    "description": "Include generated/eval/corpus paths."},
            "limit": {"type": "integer", "default": 200},
        }),
    },
    {
        "name": "dev_refresh",
        "description": (
            "Reingest files changed since the snapshot and return the graph "
            "delta (node keys added, removed, changed; edges)."),
        "inputSchema": _schema({}),
    },
    {
        "name": "dev_record",
        "description": (
            "Append a decision or verification receipt to the shared, "
            "append-only journal of decisions and verifications. Use it after "
            "a scoped test/build command so the next agent/session can see "
            "what was tried and what passed."),
        "inputSchema": _schema({
            "kind": {"type": "string", "enum": ["decision", "verification"],
                     "default": "decision"},
            "task": {"type": "string"},
            "summary": {"type": "string"},
            "files": {"type": "array", "items": {"type": "string"}},
            "command": {"type": "string"},
            "exit_code": {"type": "integer"},
        }, ["task", "summary"]),
    },
    {
        "name": "dev_session_start",
        "description": (
            "Start a replayable dev-session graph (Task -> Plan -> Step -> "
            "Attempt -> Edit -> Verification -> Decision). Returns the new "
            "session id, state and the workflow's next action. This records "
            "facts only; it does not edit files or run tests."),
        "inputSchema": _schema({
            "task": {"type": "string"},
            "max_attempts": {"type": "integer", "default": 3},
        }, ["task"]),
    },
    {
        "name": "dev_session_record",
        "description": (
            "Append one typed node to a dev session. Kinds: plan, step, "
            "attempt, edit, verification, decision. Returns the new node and "
            "the next workflow action."),
        "inputSchema": _schema({
            "session_id": {"type": "string"},
            "kind": {"type": "string",
                     "enum": ["plan", "step", "attempt", "edit",
                              "verification", "decision"]},
            "fields": {"type": "object"},
        }, ["session_id", "kind"]),
    },
    {
        "name": "dev_session_state",
        "description": "The session graph snapshot plus the next action.",
        "inputSchema": _schema({
            "session_id": {"type": "string"},
        }, ["session_id"]),
    },
    {
        "name": "dev_session_next",
        "description": "The next workflow action and its reason.",
        "inputSchema": _schema({
            "session_id": {"type": "string"},
        }, ["session_id"]),
    },
    {
        "name": "dev_session_finish",
        "description": "Close a dev session with an outcome.",
        "inputSchema": _schema({
            "session_id": {"type": "string"},
            "outcome": {"type": "string"},
        }, ["session_id", "outcome"]),
    },
    {
        "name": "dev_session_list",
        "description": "List persisted dev sessions.",
        "inputSchema": _schema({}),
    },
    {
        "name": "dev_who",
        "description": (
            "Which agent sessions edited a file (harness and session id, "
            "edit count, first and last edit), whether each session is live "
            "(seen by the ozagia daemon in the last 15 minutes), and whether "
            "its edits are committed (the file is clean, or committed after "
            "the edit). Committed is judged per file, not per hunk: a partial "
            "commit of the file (git add -p) by anyone counts the edit as "
            "committed even if its hunk is still dirty. Check it before "
            "editing a file other sessions may be changing in the same "
            "checkout."),
        "inputSchema": _schema({
            "path": {"type": "string",
                     "description": "Repo-relative or absolute file path."},
        }, ["path"]),
    },
    {
        "name": "dev_recent",
        "description": ("Recent dev-journal entries (decisions/verifications; "
                        "built-in edits journaled for dev_who are left out)."),
        "inputSchema": _schema({
            "n": {"type": "integer", "default": 20},
        }),
    },
]

# Federation queries may fast-forward explicitly designated reference
# checkouts over Git; ordinary members are never updated. Membership is visible.
_TOOLS.extend([
    {
        "name": "federation_status",
        "description": (
            "Read-only status of indexed repositories in the bounded sibling "
            "federation, or in explicitly supplied roots. Reports membership "
            "and snapshot freshness. Only paths explicitly listed in the anchor "
            "manifest's reference_repos may be fetched and fast-forwarded; this "
            "uses the network and changes those clean checkouts. Set no_sync to "
            "true to opt out. Indexes are not refreshed."),
        "inputSchema": _schema({
            "roots": {"type": "array", "items": {"type": "string"},
                      "description": "Optional explicit member roots."},
            "no_sync": {"type": "boolean", "default": False},
        }),
    },
    {
        "name": "federation_search",
        "description": (
            "Read-only search over discovered or explicitly selected "
            "repository members. The default graph mode searches existing "
            "snapshots; code mode is opt-in and searches current member source, "
            "writes only its cache outside member checkouts, does not refresh "
            "indexes, and is relevance-ranked only. Designated references may "
            "be fetched and fast-forwarded over Git; set no_sync to opt out. "
            "Results retain provenance. In graph mode, set family_boost true "
            "to prefer hits from members sharing a declared anchor family; it "
            "is opt-in and defaults to false. Code mode rejects family_boost."),
        "inputSchema": _schema({
            "query": {"type": "string"},
            "roots": {"type": "array", "items": {"type": "string"},
                      "description": "Optional explicit member roots."},
            "limit": {"type": "integer", "default": 20},
            "mode": {
                "type": "string", "enum": ["graph", "code"],
                "default": "graph",
                "description": (
                    "graph reads member snapshots; code reads current member "
                    "source and caches outside member checkouts (opt-in, "
                    "relevance-only)."),
            },
            "family_boost": {
                "type": "boolean", "default": False,
                "description": ("Graph mode only: prefer hits from members "
                                "sharing a declared anchor family (opt-in; "
                                "default off). Code mode rejects true."),
            },
            "no_sync": {"type": "boolean", "default": False},
        }, ["query"]),
    },
    {
        "name": "federation_node",
        "description": (
            "Read-only inspection of a qualified federated node and its "
            "snapshot-local edges. Use the qualified key returned by federation "
            "search. Designated references may be fetched and fast-forwarded; "
            "set no_sync to opt out. Node inspection does not infer links."),
        "inputSchema": _schema({
            "qualified_key": {"type": "string"},
            "roots": {"type": "array", "items": {"type": "string"},
                      "description": "Optional explicit member roots."},
            "no_sync": {"type": "boolean", "default": False},
        }, ["qualified_key"]),
    },
    {
        "name": "federation_check",
        "description": (
            "Read-only static checks for declared cross-repository API and "
            "code-to-infrastructure relationships, explicit API mappings with "
            "contract-first references, declared package dependency links, and "
            "declared or package-derived repository relationships. "
            "Designated references may be fetched and "
            "fast-forwarded over Git; set no_sync to opt out. Indexes are not "
            "refreshed; missing evidence remains unknown."),
        "inputSchema": _schema({
            "roots": {"type": "array", "items": {"type": "string"},
                      "description": "Optional explicit member roots; an empty array selects only the anchor."},
            "no_sync": {"type": "boolean", "default": False},
        }),
    },
])


# LSP tools are appended here to keep the base tool table readable.
def _lsp_pos_schema(*, new_name: bool = False) -> dict[str, Any]:
    props = {
        "file": {"type": "string"},
        "line": {"type": "integer",
                 "description": "0-based line (LSP-native)."},
        "character": {"type": "integer",
                      "description": "0-based UTF-16 character (LSP-native)."},
        "language": {"type": "string"},
    }
    if new_name:
        props["new_name"] = {"type": "string"}
    return _schema(props, ["file", "line", "character"] +
                   (["new_name"] if new_name else []))


_TOOLS.extend([
    {
        "name": "dev_lsp_status",
        "description": "LSP server availability for this checkout (does not start servers).",
        "inputSchema": _schema({}),
    },
    {
        "name": "dev_definition",
        "description": "Compiler-accurate definition at a position via LSP. Positions are 0-based LSP (line and character); dev_symbol and dev_file report 1-based lines, so subtract 1.",
        "inputSchema": _lsp_pos_schema(),
    },
    {
        "name": "dev_references",
        "description": "Compiler-accurate references at a position via LSP. Positions are 0-based LSP (line and character); dev_symbol and dev_file report 1-based lines, so subtract 1.",
        "inputSchema": _lsp_pos_schema(),
    },
    {
        "name": "dev_callers",
        "description": "Incoming calls (callers) at a symbol position via LSP. Positions are 0-based LSP (line and character); dev_symbol and dev_file report 1-based lines, so subtract 1.",
        "inputSchema": _lsp_pos_schema(),
    },
    {
        "name": "dev_callees",
        "description": "Outgoing calls (callees) at a symbol position via LSP. Positions are 0-based LSP (line and character); dev_symbol and dev_file report 1-based lines, so subtract 1.",
        "inputSchema": _lsp_pos_schema(),
    },
    {
        "name": "dev_symbol_impact",
        "description": "Resolved references grouped by file for a symbol position via LSP. Positions are 0-based LSP (line and character); dev_symbol and dev_file report 1-based lines, so subtract 1.",
        "inputSchema": _lsp_pos_schema(),
    },
    {
        "name": "dev_rename_preview",
        "description": "LSP rename preview (review-only; never writes). Positions are 0-based LSP (line and character); dev_symbol and dev_file report 1-based lines, so subtract 1.",
        "inputSchema": _lsp_pos_schema(new_name=True),
    },
    {
        "name": "dev_diagnostics",
        "description": "LSP push diagnostics for a file (published issues only).",
        "inputSchema": _schema({
            "file": {"type": "string"},
            "language": {"type": "string"},
        }, ["file"]),
    },
    {
        "name": "dev_hover",
        "description": "LSP hover/type/documentation at a position. Positions are 0-based LSP (line and character); dev_symbol and dev_file report 1-based lines, so subtract 1.",
        "inputSchema": _lsp_pos_schema(),
    },
    {
        "name": "dev_document_symbols",
        "description": "LSP document symbol hierarchy for a file.",
        "inputSchema": _schema({
            "file": {"type": "string"},
            "language": {"type": "string"},
        }, ["file"]),
    },
])


_SYMBOL_SYNTAX_NOTE = (
    "symbol accepts \"path::qualname\", a qualname (\"Class.method\"), or a "
    "bare name. A bare or qualname that matches several definitions returns "
    "the candidate ids (under \"ambiguous\", or \"matches\" for "
    "dev_symbol_resolve). Line numbers (lsp_only rows) are 1-based.")

_TOOLS.extend([
    {
        "name": "dev_symbol_callers",
        "description": (
            "Symbol callers from the syntactic symbol graph (local, import and "
            "name resolution, each edge with a confidence). " + _SYMBOL_SYNTAX_NOTE +
            " Use precise=true to confirm direct callers with LSP references; "
            "rows then carry lsp_confirmed and LSP-only references are listed "
            "under lsp_only."),
        "inputSchema": _schema({
            "symbol": {"type": "string",
                       "description": "\"path::qualname\", qualname, or bare name."},
            "depth": {"type": "integer", "default": 1},
            "min_confidence": {"type": "number", "default": 0},
            "precise": {"type": "boolean", "default": False,
                        "description": "Confirm depth-1 callers with LSP references (requires a language server)."},
        }, ["symbol"]),
    },
    {
        "name": "dev_symbol_callees",
        "description": (
            "Symbols that a symbol calls or references, from the syntactic "
            "symbol graph (local, import and name resolution, each edge with a "
            "confidence). " + _SYMBOL_SYNTAX_NOTE),
        "inputSchema": _schema({
            "symbol": {"type": "string",
                       "description": "\"path::qualname\", qualname, or bare name."},
            "depth": {"type": "integer", "default": 1},
            "min_confidence": {"type": "number", "default": 0},
        }, ["symbol"]),
    },
    {
        "name": "dev_symbol_graph_impact",
        "description": (
            "Transitive callers of a symbol (what breaks if it changes), grouped "
            "by file, from the syntactic symbol graph with per-edge confidences. "
            + _SYMBOL_SYNTAX_NOTE + " Use precise=true to confirm depth-1 "
            "callers with LSP references."),
        "inputSchema": _schema({
            "symbol": {"type": "string",
                       "description": "\"path::qualname\", qualname, or bare name."},
            "depth": {"type": "integer", "default": 3},
            "min_confidence": {"type": "number", "default": 0},
            "precise": {"type": "boolean", "default": False,
                        "description": "Confirm depth-1 callers with LSP references (requires a language server)."},
        }, ["symbol"]),
    },
    {
        "name": "dev_symbol_resolve",
        "description": (
            "Resolve a symbol query to its definition ids without walking the "
            "graph. " + _SYMBOL_SYNTAX_NOTE),
        "inputSchema": _schema({
            "symbol": {"type": "string",
                       "description": "\"path::qualname\", qualname, or bare name."},
        }, ["symbol"]),
    },
])


# Background jobs (`ozagia.daemon.jobs`), run by the daemon this server
# reaches over its socket. A wait returns before an MCP client's tool timeout
# (Codex: `tool_timeout_sec`, 60 s by default): at most MCP_WAIT_MAX_S
# (`$OZAGIA_MCP_WAIT_MAX_S`), by default 45 s; job_stop's grace_s is at most
# MCP_STOP_GRACE_MAX_S. Job tool calls run on worker threads (`serve`), so a
# wait does not hold up other tool calls. Starting jobs is opt-in per project
# (`[jobs] enabled = true`); they run outside the client's sandbox.
MCP_WAIT_DEFAULT_S = 45.0
MCP_WAIT_MAX_S = 50.0
MCP_STOP_GRACE_MAX_S = 10.0
MCP_JOB_WORKERS = 4
_UNSANDBOXED = (
    " Jobs run in the ozagia daemon with its privileges and environment, "
    "outside the Codex sandbox, approval prompts and shell environment "
    "policy (and OpenCode's permission checks). Starting them is off unless "
    "the project enables it ([jobs] enabled = true in .ozagia.toml).")
_JOB_REF = {"type": "string",
            "description": "A job id from job_start or job_list (e.g. \"j3\")."}
_TOOLS.extend([
    {
        "name": "job_start",
        "description": (
            "Start a long-running command (a server, a build, a slow test run) "
            "in the background, in its own process group, with stdout and "
            "stderr in a log. Use it instead of `cmd &`, nohup, or a shell "
            "session you poll; then job_wait for its exit or a log line. "
            "Give command (a shell string) or argv. Jobs are stopped when the "
            "ozagia daemon exits unless detach is true." + _UNSANDBOXED),
        "inputSchema": _schema({
            "command": {"type": "string",
                        "description": "Shell command line, run with bash -c."},
            "argv": {"type": "array", "items": {"type": "string"},
                     "description": "Program and arguments, run without a shell."},
            "cwd": {"type": "string",
                    "description": "Working directory inside the project (default: its root)."},
            "env": {"type": "object", "additionalProperties": {"type": "string"},
                    "description": "Environment variables to add. A value may be a secret:// reference resolved by the daemon at spawn; use a reference for credentials."},
            "detach": {"type": "boolean", "default": False,
                       "description": "Leave it running when the daemon exits."},
        }),
    },
    {
        "name": "job_wait",
        "description": (
            "Block until a job exits, a file exists, or a new log line matches "
            "a regex, or until the deadline; returns the status, the exit "
            "code, and only the log lines you have not seen yet (the newest "
            "200 lines / 16 kB at most). Use it instead of sleep loops, ps or "
            "polling a shell. If it returns with the job still running, call "
            "it again: each call continues where the last one stopped."),
        "inputSchema": _schema({
            "job": {"type": "string", "default": "any",
                    "description": "Job id, or \"any\" for the first running job to finish (with until file:<path> and no job, waits for the file alone)."},
            "until": {"type": "string", "default": "exit",
                      "description": "exit | file:<path> | log:<regex>."},
            "deadline_s": {"type": "number", "default": MCP_WAIT_DEFAULT_S,
                           "description": f"Seconds to wait (at most {MCP_WAIT_MAX_S:g})."},
            "cursor": {"type": "integer",
                       "description": "Byte offset in the log to read from (default: where your last read ended)."},
        }),
    },
    {
        "name": "job_list",
        "description": "List background jobs (newest first): id, command, status, exit code, pid, elapsed seconds, log path.",
        "inputSchema": _schema({}),
    },
    {
        "name": "job_log",
        "description": (
            "Read a job's log lines you have not seen yet (or from cursor; "
            "cursor 0 gives the last lines of the whole log), without waiting."),
        "inputSchema": _schema({
            "job": _JOB_REF,
            "cursor": {"type": "integer", "description": "Byte offset to read from."},
            "tail": {"type": "integer", "default": 200,
                     "description": "Most lines to return (the newest)."},
        }, ["job"]),
    },
    {
        "name": "job_stop",
        "description": "Stop a job: the signal to its whole process group, then SIGKILL after grace_s.",
        "inputSchema": _schema({
            "job": _JOB_REF,
            "signal": {"type": "string", "enum": ["TERM", "INT", "HUP", "KILL"],
                       "default": "TERM"},
            "grace_s": {"type": "number", "default": 3,
                        "description": f"Seconds before SIGKILL (at most {MCP_STOP_GRACE_MAX_S:g})."},
        }, ["job"]),
    },
])

# The secrets surface is read-only: provider status, one session's capture
# metadata, and reference checks. It never captures, resolves or returns a
# value; session captures live only in the daemon's memory.
_TOOLS.append({
    "name": "dev_secrets",
    "description": (
        "Read-only secret status through the ozagia daemon: provider "
        "availability (providers), reference check results (check) and one "
        "session's in-memory capture metadata such as refs, fingerprints and "
        "expiry (list). It never returns a secret value, and this tool cannot "
        "capture or resolve one. A clean check means the provider is "
        "reachable, not that the credential is valid."),
    "inputSchema": _schema({
        "action": {"type": "string",
                   "enum": ["providers", "list", "check"],
                   "default": "providers"},
        "refs": {"type": "array", "items": {"type": "string"},
                 "description": "References to check (action=check)."},
        "session": {"type": "string",
                    "description": "The harness's session id (needed for session references and list)."},
        "harness": {"type": "string",
                    "description": "opencode, claude, codex or kiro (default: opencode)."},
    }),
})

# The working set (`ozagia.core.working_set`), kept by the daemon per
# harness session. An MCP server does not learn the harness's session id,
# so without `session` the daemon answers for the session whose working set
# changed last in this root (of `harness`, when given); `since: true` gives
# the session-start brief instead.
_TOOLS.append({
    "name": "dev_working_set",
    "description": (
        "What an agent session was working on, kept by the ozagia daemon "
        "across context compaction: files and node keys it edited, tests that "
        "failed in its last pytest runs (with the command that reruns them), "
        "running background jobs, the current DevSession step, and the files "
        "and line ranges it read last. Use it after a compaction or when "
        "resuming, instead of re-reading files. Without session it answers "
        "for the most recently active session in this repository, of any "
        "harness unless harness is given (named in the header; it may not be "
        "yours); since=true gives the session-start brief (dirty files, "
        "recent commits, the root's recorded failing tests, running jobs)."),
    "inputSchema": _schema({
        "session": {"type": "string",
                    "description": "The harness's session id (default: the most recently active session, named in the header)."},
        "harness": {"type": "string",
                    "description": "opencode, claude, codex or kiro (default: any)."},
        "since": {"type": "boolean", "default": False,
                  "description": "The session-start brief instead of a session's working set."},
    }),
})

# The session mesh (`ozagia.core.mesh`): read-only layer 1. These tools list
# metadata only; they never send, ack, lease, take over, start a daemon or read
# a message body/subject. With no mesh state they report absent and create
# nothing.
_TOOLS.extend([
    {
        "name": "dev_mesh_status",
        "description": (
            "Read-only local session-mesh status for this repository: mesh id, "
            "session counts (live/stale), peers, links/derived roles, active and "
            "queued leases, delegations and unread counts. Self is resolved from "
            "OZAGIA_MESH_HARNESS/OZAGIA_MESH_SESSION when set. Metadata only: no "
            "message bodies or subjects, and it never sends, leases, starts a "
            "daemon or changes state."),
        "inputSchema": _schema({
            "include_all": {"type": "boolean", "default": False,
                            "description": "Also list ended, dead and foreign sessions in peers."},
        }),
    },
    {
        "name": "dev_mesh_inbox",
        "description": (
            "Read-only metadata rows from this session's local mesh mailbox: "
            "id, from, kind, created/expires, read/acked. Subject and body are "
            "never returned here; use `ozagia mesh read` for a body. Needs "
            "OZAGIA_MESH_HARNESS/OZAGIA_MESH_SESSION and never acks, sends or "
            "changes a message."),
        "inputSchema": _schema({
            "unread": {"type": "boolean", "default": False,
                       "description": "Only unread messages."},
        }),
    },
    {
        "name": "dev_ozma_flight",
        "description": (
            "Read-only declared Ozma flight view for this repository: flight "
            "id/source, bounded members (harness/session/key, host-provided "
            "agent id, role and workunit derived only from that id, scope, "
            "verification, transport, wake modes, state), role/workunit "
            "counts, advisory claim/blocker summaries, handoff counts and "
            "host-approved wake counts. Metadata only: no message bodies, "
            "criteria text, credentials or card files. Conformance remains "
            "declared and unverified; there is no send, claim, wake approval, "
            "handoff accept, merge or network action."),
        "inputSchema": _schema({
            "limit": {"type": "integer", "default": 32,
                      "description": "Most members to list (at most 64)."},
        }),
    },
])

# The created-file ledger (`ozagia.core.files`): read-only over
# `.ozagia/files/ledger.jsonl`. It records metadata, never file content.
_TOOLS.extend([
    {
        "name": "dev_files_list",
        "description": (
            "List the created-file ledger: files ozagia attributed to a "
            "session (handled writes, edits and after-call scans, plus session "
            "start/end scans) with path, hash, size, session, harness, tool, "
            "reason, classification and cleanup policy. No file contents or "
            "prompts are stored. Deduplicated by path and hash."),
        "inputSchema": _schema({
            "classification": {"type": "string",
                               "description": "Only this classification (docs, plan, result, note, history, scratch, source, test, ...)."},
            "status": {"type": "string", "default": "active",
                       "description": "Only this status (default: active)."},
            "limit": {"type": "integer", "default": 100,
                      "description": "Most rows to return (at most 1000)."},
        }),
    },
    {
        "name": "dev_files_explain",
        "description": (
            "Explain one file's ledger record: its creator (session, harness, "
            "task, tool), reason, classification, references, cleanup policy, "
            "whether it changed since it was recorded, and for Markdown its "
            "routing suggestion (ozagia.core.files.markdown_route)."),
        "inputSchema": _schema({
            "path": {"type": "string",
                     "description": "Repo-relative or absolute file path."},
        }, ["path"]),
    },
    {
        "name": "dev_tmp_list",
        "description": (
            "List managed temporary-space entries: id, path, kind, session, "
            "reason, TTL/expiry, state, bytes, files and tmpfs membership. "
            "Metadata only, no file contents or prompts. Read-only: creation "
            "is the OpenCode ozagia_scratch tool, the harness or the CLI; no "
            "MCP tool creates or deletes an entry."),
        "inputSchema": _schema({
            "kind": {"type": "string",
                     "description": "Only this kind (scratch, agent, check, eval, engine, cache, other)."},
            "session": {"type": "string",
                        "description": "Only entries of this harness session id."},
            "owned": {"type": "boolean",
                      "description": "Only owned (true) or unowned (false) entries."},
            "include_all": {"type": "boolean", "default": False,
                            "description": "Include released/expired entries too."},
            "limit": {"type": "integer", "default": 100,
                      "description": "Most entries to return (at most 500)."},
        }),
    },
    {
        "name": "dev_tmp_status",
        "description": (
            "Managed temporary-space status: totals by kind, session and "
            "ownership, filesystem capacity and warnings, and registry "
            "errors. Metadata only and read-only; there is no MCP create, "
            "write or delete tool."),
        "inputSchema": _schema({}),
    },
    {
        "name": "dev_assets_list",
        "description": (
            "List durable external assets recorded in the read-mostly asset "
            "catalog (datasets, models, corpora, installs, caches and tools): "
            "id, path, kind, owner, scope, source, licence, size, inodes, "
            "verification state and pin/deletion flags. Filters owner, kind, "
            "state, pinned and limit. Metadata only; no file contents. "
            "Read-only: there is no MCP register, pin, verify or delete tool."),
        "inputSchema": _schema({
            "owner": {"type": "string",
                      "description": "Only this owner (ozagia, ocelot, huggingface, user, upstream, external)."},
            "kind": {"type": "string",
                     "description": "Only this kind (dataset, model, corpus, install, cache, tool, other)."},
            "state": {"type": "string",
                      "description": "Only this state (present, missing, partial, verified, mismatch, unverified)."},
            "pinned": {"type": "boolean",
                       "description": "Only pinned (true) or unpinned (false) assets."},
            "limit": {"type": "integer", "default": 100,
                      "description": "Most assets to return (at most 1000)."},
        }),
    },
    {
        "name": "dev_assets_status",
        "description": (
            "Durable external asset status: totals by kind, owner and state, "
            "allocated/apparent bytes and inodes, pinned/deletable counts and "
            "the largest entries. Metadata only and read-only; it never "
            "hashes, walks or deletes anything."),
        "inputSchema": _schema({
            "top": {"type": "integer", "default": 10,
                    "description": "Largest entries to include (at most 100)."},
        }),
    },
])


# Whole-repository review (`ozagia.core.repo_review`): deterministic, no model
# calls. The full packet goes to `<state dir>/reviews/`; the answer is a
# budgeted summary.
_TOOLS.append({
    "name": "dev_review_repo",
    "description": (
        "Review the whole repository deterministically: architecture (import "
        "cycles, hubs, layering), tests (failing tests from the record, "
        "untested modules), health (large files and functions, TODO density, "
        "unreferenced symbols), churn hotspots without tests, stale doc "
        "references, security hygiene (tracked .env and key files, sensitive "
        "constructs; not a security audit), ops sources (unpinned images, "
        "restart policy, health checks, published ports) and dependencies (lock "
        "files; imports no manifest declares or only an optional one does; tests "
        "no found interpreter can import). Uses the graph only when it is fresh and says what it could "
        "not check. Returns counts and the top findings, each with an id, graph "
        "keys and a suggested goal; the full packet is written under "
        ".ozagia/reviews/ (latest.json is the newest)."),
    "inputSchema": _schema({
        "sections": {"type": "array", "items": {"type": "string"},
                     "description": "Only these sections (architecture, tests, health, churn, docs, security, ops, dependencies); default all."},
        "compare_latest": {"type": "boolean", "default": False,
                           "description": "Compare finding ids with the previous latest.json packet."},
        "budget_s": {"type": "number", "default": 30,
                     "description": "Wall-clock budget for the sections (at most 300 s)."},
        "max_findings": {"type": "integer", "default": 10,
                         "description": "Top findings to return (at most 50)."},
    }),
})

_TOOLS.append({
    "name": "dev_deep_review",
    "description": ("Compose a bounded offline subject-based review report. "
                    "Writes only below .ozagia/reviews; does not run tests or models."),
    "inputSchema": _schema({
        "profile": {"type": "string", "default": "full",
                    "description": ("full, security, performance, failure-modes, "
                                    "data-structures, scalability, architecture, "
                                    "tests, dependencies, operations, or docs.")},
        "budget_s": {"type": "number", "default": 30,
                     "description": "Collection budget in seconds (maximum 300)."},
        "max_findings": {"type": "integer", "default": 20,
                         "description": "Maximum findings in the returned summary (maximum 50)."},
        "profile_reports": {"type": "array", "items": {"type": "string"},
                            "maxItems": 8,
                            "description": "Measured profile reports/artifacts under the workspace."},
    }),
})

_TOOLS.append({
    "name": "dev_supply_chain",
    "description": (
        "Run the offline supply-chain attack checks over dependency inputs: "
        "untrusted registries, credentials, TLS settings, mutable/direct "
        "sources, wildcard versions, mixed lockfile integrity, install/build "
        "scripts, typosquat and dependency-confusion candidates. Read-only: "
        "no network, install, target import or code execution. A clean result "
        "is not a verdict."),
    "inputSchema": _schema({
        "action": {"type": "string", "default": "check",
                   "enum": ["check", "rules", "explain"]},
        "policy": {"type": "string",
                   "description": "Optional policy JSON path inside the workspace."},
        "rule": {"type": "string",
                 "description": "Rule id for action=explain."},
        "budget_s": {"type": "number", "default": 10,
                     "description": "Time budget in seconds (maximum 60)."},
        "max_findings": {"type": "integer", "default": 50,
                         "description": "Finding cap (maximum 100)."},
    }),
})

# Application profiles (`ozagia.core.profile`): read one existing cProfile,
# speedscope, Chrome, collapsed-stack or OTLP JSON artifact and join its active
# frames to the graph. The artifact is data; it is never executed.
_TOOLS.append({
    "name": "dev_profile",
    "description": (
        "Read one existing profiler or OTLP JSON trace artifact and return "
        "bounded hotspots joined to graph symbols, callers and impact. It does "
        "not start a profiler, import the target, call a model or write a "
        "report. Use this to explain measured hot paths and performance "
        "regressions; a hotspot is evidence, not a causal verdict."),
    "inputSchema": _schema({
        "path": {"type": "string",
                 "description": "Repo-relative or absolute path to the artifact."},
        "format": {"type": "string", "default": "auto",
                   "enum": ["auto", "cprofile", "speedscope",
                            "chrome_cpuprofile", "collapsed", "otlp_json"]},
        "top": {"type": "integer", "default": 10,
                "description": "Hotspots to return (1..50)."},
        "sort": {"type": "string", "default": "self",
                 "enum": ["self", "inclusive", "calls", "impact"]},
        "interval_us": {"type": "integer", "description":
                        "Microseconds per sample when the artifact uses counts."},
        "weight_unit": {"type": "string", "default": "auto",
                        "enum": ["auto", "samples", "microseconds",
                                 "milliseconds", "seconds"]},
        "no_graph": {"type": "boolean", "default": False,
                     "description": "Skip the tag-cache/symbol-graph join."},
    }, ["path"]),
})
# Python environments (`ozagia.core.environments`): interpreters are probed
# by running `python -I -c` (their site setup runs); project-shipped ones are
# read as text unless the user trusts them (OZAGIA_TRUST_PROJECT_PYTHON or the
# user-level config).
_TOOLS.append({
    "name": "dev_environment",
    "description": (
        "Which Python interpreter can run what in this project. Without "
        "arguments: the interpreters found ($VIRTUAL_ENV, .venv/venv/.venv-*, "
        "the source repository's venv for a worktree or clone, lock-file tool "
        "envs, interpreters named in command docs, python/python3 on PATH) "
        "with version, prefix and distribution count, and the declared Python "
        "dependencies. With `paths`: the interpreters under which every "
        "third-party import of those files (and of the first-party modules "
        "they import) resolves, best first, and per import which interpreters "
        "have it and which manifest declares it. With `module`: the "
        "interpreters that can import it. Use it before running tests with a "
        "`python` you have not checked. Interpreters the project ships (venvs "
        "in the root or the source repository) are not run unless the user "
        "trusts them; they are read from pyvenv.cfg and site-packages instead "
        "(`probe: static`)."),
    "inputSchema": _schema({
        "paths": {"type": "array", "items": {"type": "string"},
                  "description": "Root-relative files or directories, e.g. tests/test_x.py."},
        "module": {"type": "string",
                   "description": "A module name, e.g. numpy: which interpreters have it."},
    }),
})
# External tools (`ozagia.core.toolchain`): discovery and install previews,
# never an install and never the network. Version and sudo probes are off by
# default; paths infer capabilities from their extensions.
_TOOLS.append({
    "name": "dev_tools",
    "description": (
        "Use before PDF/document/media/browser work to see installed/missing "
        "tools and approval/install previews. Pass capabilities (pdf, ocr, "
        "office, image, audio, video, archive, diagram, data, browser, ops, "
        "design, communication; or groups documents, media, web) and/or paths "
        "whose extensions infer them. Reports the environment, managers, "
        "installed tools with versions when probed, missing tools and the "
        "package-manager commands that would install them (would_run is always "
        "false). It never installs, never uses the network and never calls a "
        "model; version and sudo probes are off by default."),
    "inputSchema": _schema({
        "capabilities": {"type": "array", "items": {"type": "string"},
                         "description": "Capability or group ids, e.g. pdf or documents."},
        "paths": {"type": "array", "items": {"type": "string"},
                  "description": "Root-relative files whose extensions infer a capability, e.g. report.pdf."},
        "model_family": {"type": "string",
                         "description": "claude, codex, gemini, cursor, aider, openhands or local; picks that family's preferred tool in the text."},
        "probe_versions": {"type": "boolean", "default": False,
                           "description": "Run bounded --version probes (default: no)."},
        "probe_sudo": {"type": "boolean", "default": False,
                       "description": "Run the sudo -n true usability check (default: no)."},
    }),
})
_TOOLS.append({
    "name": "dev_migration",
    "description": (
        "Read-only Python-to-Rust migration overlay. view=status inventories "
        "the configured [migration] trees and reports per-status totals, top "
        "gaps/divergences, inference candidates (never accepted), freshness "
        "and explicit omissions; view=tasks emits a checklist for planned, "
        "in-progress or diverged symbols without creating a goal or running "
        "anything; view=scaffold renders a bounded skeleton preview for a "
        "simple dataclass/function. The MCP tool never writes: use "
        "`ozagia migration scaffold --write` for an explicit transaction."),
    "inputSchema": _schema({
        "view": {"type": "string", "enum": ["status", "tasks", "scaffold"],
                 "default": "status",
                 "description": "status, tasks or a scaffold preview."},
        "symbol": {"type": "string",
                   "description": "public Python symbol key for view=scaffold."},
        "target": {"type": "string",
                   "description": "existing .rs file inside the Rust tree for "
                                  "view=scaffold."},
        "limit": {"type": "integer", "default": 25,
                  "description": "bounded list size (default 25, max 100)."},
    }),
})
_TOOLS.append({
    "name": "dev_capabilities",
    "description": (
        "Read-only catalogue of Ozagia's declared capabilities and a coverage "
        "audit against the observed CLI, MCP, daemon, toolchain and status "
        "surfaces. action=list pages capabilities, action=show returns one "
        "capability with its nodes/edges, action=audit reports the two "
        "mismatch directions (declared_surface_not_observed and "
        "observed_surface_undeclared) plus explicit coverage and readiness "
        "limits and the current unknown findings. Bounded by limit/cursor. It "
        "never probes, starts a daemon, refreshes a graph, imports target code "
        "or calls a model."),
    "inputSchema": _schema({
        "action": {"type": "string", "enum": ["list", "show", "audit"],
                   "default": "list",
                   "description": "list capabilities, show one, or audit."},
        "id": {"type": "string",
               "description": "capability id for action=show, e.g. cap:graph.context."},
        "limit": {"type": "integer", "default": 25,
                  "description": "page size (default 25, max 200)."},
        "cursor": {"type": "string",
                   "description": "opaque next cursor from a previous page."},
    }),
})
_TOOLS.append({
    "name": "dev_resource_grants",
    "description": (
        "Read-only resource-grant declaration and claim-ledger view: declared "
        "grants with their kind, provider, declared permissions, budget, "
        "cleanup and approval requirement, plus claim counts (active, "
        "released, expired, orphaned) and bounded claim rows. It never "
        "claims, approves or releases a grant, never starts a daemon, makes "
        "no network call and returns no credential value; expiry and cleanup "
        "are reported, not changed."),
    "inputSchema": _schema({
        "grant_id": {"type": "string",
                     "description": "Only claims for this grant id."},
        "claim_status": {"type": "string",
                         "enum": ["active", "released", "expired",
                                  "orphaned"],
                         "description": "Only claims in this state."},
        "limit": {"type": "integer", "default": 50,
                  "description": "Maximum grants and claims shown (max 200)."},
    }),
})
# Goals (`ozagia.core.goals`): repo-level records in `.ozagia/goals/`, whose
# targets and criteria are graph keys; criteria are checked against the
# graph, the working tree and the test record.
_TOOLS.extend([
    {
        "name": "goal_list",
        "description": (
            "List this repository's goals (graph-addressed work items): id, "
            "title, status (open, met, regressed, blocked, dropped), who "
            "claimed them, targets and the criteria not passing at the last "
            "check. Read-only; goal_check re-evaluates."),
        "inputSchema": _schema({
            "status": {"type": "string",
                       "enum": ["open", "met", "regressed", "blocked", "dropped"],
                       "description": "Only goals with this status."},
            "all": {"type": "boolean", "default": False,
                    "description": "Include dropped goals."},
        }),
    },
    {
        "name": "goal_show",
        "description": (
            "One goal in full: targets, scope, each criterion with its last "
            "result and evidence, claims and history."),
        "inputSchema": _schema({
            "id": {"type": "string", "description": "Goal id, e.g. g1."},
        }, ["id"]),
    },
    {
        "name": "goal_check",
        "description": (
            "Evaluate goals' criteria from the graph, the working tree and the "
            "test record (never from the agent's claim), record the results, "
            "and move a goal to met when every criterion passes or to "
            "regressed when a met goal fails. A test result older than the "
            "last change to the goal's targets is stale: rerun the test."),
        "inputSchema": _schema({
            "ids": {"type": "array", "items": {"type": "string"},
                    "description": "Goal ids (default: every goal not dropped)."},
        }),
    },
    {
        "name": "goal_add",
        "description": (
            "Create a goal. targets are graph keys (file:, sym:, test:, doc:, "
            "ops:); scope keys or path globs; criteria strings 'kind:args' or "
            "objects {kind, args}. Kinds: test_passes, test_fails, "
            "symbol_exists, symbol_absent, calls, not_calls, no_callers, "
            "file_exists, file_absent, unchanged, lint_clean, "
            "review_resolved, ops_has. Unknown keys are refused, except the "
            "subject of symbol_exists/file_exists. ops: keys also resolve "
            "from the tracked ops sources; ops_has takes pinned: true. "
            "review_resolved {packet, finding_id} needs a saved review "
            "packet under .ozagia/reviews/ that contains the finding, and "
            "passes only on a later review (goal_from_review is simpler)."),
        "inputSchema": _schema({
            "title": {"type": "string"},
            "why": {"type": "string", "description": "Free text."},
            "targets": {"type": "array", "items": {"type": "string"}},
            "scope": {"type": "array", "items": {"type": "string"}},
            "criteria": {"type": "array",
                         "items": {"type": ["string", "object"]},
                         "description": "'kind:args' strings or {kind, args} objects."},
        }, ["title", "criteria"]),
    },
    {
        "name": "goal_from_review",
        "description": (
            "Turn a finding of the saved whole-repo review (dev_review_repo; "
            ".ozagia/reviews/latest.json) into a goal: its suggested targets "
            "and criteria plus review_resolved, which passes only when a later "
            "review no longer reports the finding."),
        "inputSchema": _schema({
            "finding_id": {"type": "string",
                           "description": "A finding id from dev_review_repo, e.g. RR-1a2b..."},
        }, ["finding_id"]),
    },
    {
        "name": "goal_claim",
        "description": (
            "Claim a goal for your harness session (or release it). After an "
            "edit, the daemon then names the goal when the edit touches its "
            "targets and notes edits outside its scope (advisory)."),
        "inputSchema": _schema({
            "id": {"type": "string"},
            "harness": {"type": "string",
                        "description": "opencode, claude, codex or kiro."},
            "session": {"type": "string", "description": "Your session id."},
            "release": {"type": "boolean", "default": False},
        }, ["id", "harness", "session"]),
    },
])


# The model-facing maps tool (M3). It is declared in the static table so the
# WP1 inventory and capability audit see the surface; its handler is present
# only on the coding/combined full surface.
_MODEL_API_TOOL: dict[str, Any] = {
    "name": "dev_maps",
    "description": (
        "Read-only, bounded, versioned model-facing maps of this repository: "
        "graph, outline, capabilities or work/evidence. Use it to orient "
        "before reading or editing: map=graph for a key's bounded "
        "neighbourhood, map=outline for signatures/headings, map=capabilities "
        "for the declared capability audit including its directions and "
        "limits, and map=work to join a goal's recorded evidence plus the "
        "explicit omissions of that join. Each map carries schema/hash, source "
        "and snapshot identities, freshness, evidence and trust labels, "
        "omissions and truncation, plus configured/observed negotiation and "
        "explicit plain fallback. Bounded by limit/cursor. The tool only reads "
        "existing owners and writes bounded cache metadata under "
        ".ozagia/model_api/cache; it never refreshes the graph, starts a "
        "daemon, imports target code or calls a model."),
    "inputSchema": _schema({
        "map": {"type": "string",
                "enum": ["graph", "outline", "capabilities", "work"],
                "default": "graph",
                "description": "map type to project."},
        "target": {"type": "string",
                   "description": "graph key/path, outline target, or capability id."},
        "goal": {"type": "string",
                 "description": "goal id for map=work, e.g. g1 or goal:g1."},
        "runs": {"type": "array", "items": {"type": "string"},
                 "description": "optional task run ids for map=work (max 8)."},
        "tests": {"type": "array", "items": {"type": "string"},
                  "description": "optional test keys for map=work (max 16)."},
        "format": {"type": "string", "enum": ["structured", "plain"],
                   "default": "structured",
                   "description": "structured v1 JSON or L0-style plain text."},
        "limit": {"type": "integer", "default": 25,
                  "description": "page size (default 25, max 200)."},
        "cursor": {"type": "string",
                   "description": "opaque page cursor from a previous page."},
        "session": {"type": "string",
                    "description": "host session label used for cache partition."},
        "model": {"type": "string",
                  "description": "host model label used for cache partition."},
        "trace_id": {"type": "string",
                     "description": "bounded redacted trace label."},
        "strict": {"type": "boolean", "default": False,
                   "description": "fail instead of using an explicit fallback."},
    }),
}
_TOOLS.append(_MODEL_API_TOOL)


# --------------------------------------------------------------------------- #
# dispatch
# --------------------------------------------------------------------------- #
class _ArgError(ValueError):
    """An argument does not match its tool's inputSchema (JSON-RPC -32602)."""


_SCHEMAS: dict[str, dict[str, Any]] = {t["name"]: t["inputSchema"] for t in _TOOLS}
# Built-in tools listed only when the snapshot has nodes of this type.
_TOOL_NODE_TYPES = {"dev_seed": "Seed", "dev_rule": "Rule"}
_INT_TEXT = re.compile(r"-?[0-9]+")


def _coerce_arg(key: str, value: Any, spec: dict[str, Any]) -> Any:
    typ = spec.get("type")
    if typ == "string":
        if not isinstance(value, str):
            raise _ArgError(f"argument {key!r} must be a string")
    elif typ == "integer":
        if isinstance(value, str) and _INT_TEXT.fullmatch(value):
            value = int(value)
        elif isinstance(value, bool) or not isinstance(value, int):
            raise _ArgError(f"argument {key!r} must be an integer")
    elif typ == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _ArgError(f"argument {key!r} must be a number")
    elif typ == "boolean":
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            value = value.strip().lower() == "true"
        elif not isinstance(value, bool):
            raise _ArgError(f"argument {key!r} must be a boolean")
    elif typ == "object":
        if not isinstance(value, dict):
            raise _ArgError(f"argument {key!r} must be an object")
    elif typ == "array":
        if not isinstance(value, list):
            raise _ArgError(f"argument {key!r} must be an array")
    enum = spec.get("enum")
    if enum is not None and value not in enum:
        raise _ArgError(f"argument {key!r} must be one of {enum}, "
                        f"got {value!r}")
    return value


def _validate_args(schema: dict[str, Any], args: Any) -> dict[str, Any]:
    """Check tool arguments against the tool's inputSchema and return the
    coerced dict that handlers receive."""
    if not isinstance(args, dict):
        raise _ArgError("arguments must be an object")
    props = schema.get("properties") or {}
    if schema.get("additionalProperties") is False:
        for key in args:
            if key not in props:
                raise _ArgError(f"unknown argument {key!r}")
    for key in schema.get("required") or []:
        if key not in args:
            raise _ArgError(f"missing required argument {key!r}")
    out: dict[str, Any] = {}
    for key, value in args.items():
        spec = props.get(key)
        out[key] = value if spec is None else _coerce_arg(key, value, spec)
    return out


class DevMemoryServer:
    def __init__(self, memory: DevMemory | None, *, mode: str = "coding",
                 workspace: str | Path | None = None, surface: str = "full",
                 tool_allowlist: list[str] | tuple[str, ...] | None = None,
                 test_python: str | None = None):
        if mode not in {"coding", "research", "combined"}:
            raise ValueError("mode must be one of: coding, research, combined")
        if surface not in SURFACES:
            raise ValueError(f"unknown surface {surface!r}; known: {SURFACES}")
        self.mem = memory
        self.mode = mode
        self.surface = surface
        self.tool_allowlist = (None if tool_allowlist is None
                               else frozenset(tool_allowlist))
        default_workspace = memory.raw_repo_root if memory else repo_root()
        self.workspace = str(workspace or default_workspace)
        if surface == "engine":
            if memory is None:
                raise ValueError("the engine surface needs a dev-memory snapshot")
            from ozagia.core.graph_engine import ENGINE_TOOLS, GraphEngine
            self.engine = GraphEngine(memory, workspace=self.workspace,
                                      auto_known=True)
            self._handlers = self._engine_handlers()
            self._tools = list(ENGINE_TOOLS)
            self._schemas = {t["name"]: t["inputSchema"] for t in self._tools}
            self._apply_tool_allowlist(tool_allowlist)
            return
        if surface == "graph" and mode in {"coding", "combined"}:
            if memory is None:
                raise ValueError("the graph surface needs a dev-memory snapshot")
            from ozagia.integrations.mcp.graph_surface import (
                GRAPH_TOOLS, GraphSurface)
            self._handlers = GraphSurface(memory).handlers()
            self._handlers.update(self._federation_handlers())
            self._tools = list(GRAPH_TOOLS)
            self._tools.extend(t for t in _TOOLS
                               if t["name"].startswith("federation_"))
            self._schemas = {t["name"]: t["inputSchema"] for t in self._tools}
            self._load_adapter_tools()
            self._load_outcomes_tools()
            if mode == "combined":
                self._load_research_tools()
            self._apply_tool_allowlist(tool_allowlist)
            return
        self._handlers: dict[str, Callable[[dict[str, Any]], Any]] = ({
            "dev_context": self._context,
            "dev_brief": self._brief,
            "dev_overview": self._overview,
            "dev_repo_map": self._repo_map,
            "dev_impact": self._impact,
            "dev_architecture": self._architecture,
            "dev_scip": self._scip,
            "dev_code_search": self._code_search,
            **self._federation_handlers(),
            "dev_lsp_status": self._lsp_status,
            "dev_definition": self._lsp_definition,
            "dev_references": self._lsp_references,
            "dev_callers": self._lsp_callers,
            "dev_callees": self._lsp_callees,
            "dev_symbol_impact": self._lsp_symbol_impact,
            "dev_rename_preview": self._lsp_rename_preview,
            "dev_diagnostics": self._lsp_diagnostics,
            "dev_hover": self._lsp_hover,
            "dev_document_symbols": self._lsp_document_symbols,
            "dev_search": self._search,
            "dev_file": self._file,
            "dev_symbol": self._symbol,
            "dev_outline": self._outline,
            "dev_ast": self._ast,
            "dev_query": self._query,
            "dev_edit": self._edit,
            "dev_span_edit": self._span_edit,
            "dev_key_edit": self._key_edit,
            "dev_replace": self._replace,
            "dev_tests": self._tests,
            "dev_seed": self._seed,
            "dev_rule": self._rule,
            "dev_node": self._node,
            "dev_neighbours": self._neighbours,
            "dev_stats": self._stats,
            "dev_changed": self._changed,
            "dev_refresh": self._refresh,
            "dev_record": self._record,
            "dev_session_start": self._session_start,
            "dev_session_record": self._session_record,
            "dev_session_state": self._session_state,
            "dev_session_next": self._session_next,
            "dev_session_finish": self._session_finish,
            "dev_session_list": self._session_list,
            "dev_recent": self._recent,
            "dev_who": self._who,
            "dev_symbol_callers": self._symbol_callers,
            "dev_symbol_callees": self._symbol_callees,
            "dev_symbol_graph_impact": self._symbol_graph_impact,
            "dev_symbol_resolve": self._symbol_resolve,
            "job_start": self._job_start,
            "job_wait": self._job_wait,
            "job_list": self._job_list,
            "job_log": self._job_log,
            "job_stop": self._job_stop,
            "dev_secrets": self._secrets,
            "dev_working_set": self._working_set,
            "dev_mesh_status": self._mesh_status,
            "dev_mesh_inbox": self._mesh_inbox,
            "dev_ozma_flight": self._ozma_flight,
            "dev_files_list": self._files_list,
            "dev_files_explain": self._files_explain,
            "dev_tmp_list": self._tmp_list,
            "dev_tmp_status": self._tmp_status,
            "dev_assets_list": self._assets_list,
            "dev_assets_status": self._assets_status,
            "dev_review_repo": self._review_repo,
            "dev_deep_review": self._deep_review,
            "dev_supply_chain": self._supply_chain,
            "dev_profile": self._profile,
            "dev_environment": self._environment,
            "dev_tools": self._dev_tools,
            "dev_capabilities": self._dev_capabilities,
            "dev_resource_grants": self._resource_grants,
            "dev_maps": self._dev_maps,
            "dev_migration": self._dev_migration,
            "goal_list": self._goal_list,
            "goal_show": self._goal_show,
            "goal_check": self._goal_check,
            "goal_add": self._goal_add,
            "goal_from_review": self._goal_from_review,
            "goal_claim": self._goal_claim,
        } if mode in {"coding", "combined"} else {})
        if self.mem is not None:
            present = {n.get("type") for n in self.mem.nodes.values()}
            for name, typ in _TOOL_NODE_TYPES.items():
                if typ not in present:
                    self._handlers.pop(name, None)
        self._tools = [t for t in _TOOLS if t["name"] in self._handlers]
        self._schemas = {t["name"]: t["inputSchema"] for t in self._tools}
        if surface != "engine" and mode != "research":
            self._load_outcomes_tools()
        if mode in {"coding", "combined"} and self.mem is not None:
            self._load_adapter_tools()
            self._load_sre_tools()
        if mode in {"research", "combined"}:
            self._load_research_tools()
        if mode == "combined":
            self._load_research_dev_context()
        self._load_research_fetch_tool()
        if mode in {"coding", "combined"}:
            from ozagia.integrations.mcp.project_tests import PLAN_TOOL, plan_tests

            name = PLAN_TOOL["name"]
            self._tools.append(PLAN_TOOL)
            self._schemas[name] = PLAN_TOOL["inputSchema"]
            self._handlers[name] = lambda args: plan_tests(self.workspace, args)
        if test_python is not None and mode in {"coding", "combined"}:
            from ozagia.integrations.mcp.project_tests import TOOL, run_tests

            name = TOOL["name"]
            self._tools.append(TOOL)
            self._schemas[name] = TOOL["inputSchema"]
            self._handlers[name] = lambda args: run_tests(self.workspace, args, test_python)
        self._apply_tool_allowlist(tool_allowlist)

    def _apply_tool_allowlist(self, allowlist: list[str] | tuple[str, ...] | None
                              ) -> None:
        """Restrict discovery and invocation to configured known tools."""
        if allowlist is None:
            return
        if isinstance(allowlist, (str, bytes)):
            raise ValueError("tool_allowlist must be a collection of tool names")
        names = tuple(allowlist)
        if any(not isinstance(name, str) or not name.strip() for name in names):
            raise ValueError("tool_allowlist names must be non-empty strings")
        if len(set(names)) != len(names):
            raise ValueError("tool_allowlist contains duplicate names")
        available = {tool["name"] for tool in self._tools}
        unknown = sorted(set(names) - available)
        if unknown:
            raise ValueError(
                "tool_allowlist names are unavailable in this MCP mode/surface: "
                + ", ".join(unknown))
        self._handlers = {name: handler for name, handler in self._handlers.items()
                          if name in names}
        self._tools = [tool for tool in self._tools if tool["name"] in names]
        self._schemas = {tool["name"]: tool["inputSchema"]
                         for tool in self._tools}

    def _engine_handlers(self) -> dict[str, Callable[[dict[str, Any]], Any]]:
        return {"graph": lambda args: self.engine.handle(args)}

    def _federation_handlers(self) -> dict[str, Callable[[dict[str, Any]], Any]]:
        return {
            "federation_status": self._federation_status,
            "federation_search": self._federation_search,
            "federation_node": self._federation_node,
            "federation_check": self._federation_check,
        }

    def _federation_call(self, operation: str, *args: Any,
                         roots: list[str] | None = None,
                         **kwargs: Any) -> Any:
        from ozagia.core import federation as F
        selected = [str(Path(root).expanduser().resolve()) for root in roots] \
            if roots is not None else None
        return getattr(F, operation)(self.workspace, *args,
                                     roots=selected, **kwargs)

    def _federation_status(self, a: dict[str, Any]) -> Any:
        from ozagia.core import federation as F
        context = F.without_reference_sync() if a.get("no_sync") else nullcontext()
        with context:
            return self._federation_call("status", roots=a.get("roots"))

    def _federation_search(self, a: dict[str, Any]) -> Any:
        from ozagia.core import federation as F
        mode = a.get("mode", "graph")
        if mode == "code" and a.get("family_boost"):
            return {"ok": False, "mode": "code",
                    "error": "family_boost is only supported in graph mode"}
        context = F.without_reference_sync() if a.get("no_sync") else nullcontext()
        with context:
            operation = "code_search" if mode == "code" else "search"
            if operation == "code_search":
                return self._federation_call(
                    operation, str(a["query"]), roots=a.get("roots"),
                    limit=a.get("limit", 20))
            return self._federation_call(
                operation, str(a["query"]), roots=a.get("roots"),
                limit=a.get("limit", 20),
                family_boost=a.get("family_boost", False))

    def _federation_node(self, a: dict[str, Any]) -> Any:
        from ozagia.core import federation as F
        context = F.without_reference_sync() if a.get("no_sync") else nullcontext()
        with context:
            return self._federation_call("node", str(a["qualified_key"]),
                                         roots=a.get("roots"))

    def _federation_check(self, a: dict[str, Any]) -> Any:
        from ozagia.core import cross_repo
        from ozagia.core import federation as F
        roots = a.get("roots")
        selected = [str(Path(root).expanduser().resolve()) for root in roots] \
            if roots is not None else None
        context = F.without_reference_sync() if a.get("no_sync") else nullcontext()
        with context:
            return cross_repo.check(self.workspace, roots=selected)

    def _load_research_fetch_tool(self) -> None:
        """`research_fetch` (`ozagia.research.fallback`) in every mode of the
        full surface (the graph surface keeps to its verbs): the `[ozagia]`
        hint after a failed web fetch names it. It needs no
        research session; it touches the network only when called."""
        from ozagia.research import fallback
        spec = fallback.TOOL_SPEC
        name = spec["name"]
        if name in self._handlers:
            return
        root = self.workspace
        self._handlers[name] = lambda args: fallback.research_fetch_tool(args, root=root)
        self._tools.append(spec)
        self._schemas[name] = spec["inputSchema"]

    def _load_research_tools(self) -> None:
        """Load the optional research package only for a research mode."""
        module = importlib.import_module("ozagia.research.mcp")
        for spec in module.research_tools():
            name = spec["name"]
            if name in self._handlers:
                print(f"[{SERVER_NAME}] research tool {name!r} clashes with an "
                      "existing tool; ignored", file=sys.stderr)
                continue
            self._handlers[name] = (
                lambda args, name=name: module.call_research_tool(
                    name, args, self.workspace))
            self._tools.append(spec)
            self._schemas[name] = spec["inputSchema"]

    def _load_research_dev_context(self) -> None:
        """Expose an explicit, non-linking bridge between the two contexts."""
        name = "research_dev_context"
        spec = {
            "name": name,
            "description": (
                "Return separate coding and research context for the same task. "
                "The research session must exist in this workspace. The two "
                "results are independently retrieved and are not linked or "
                "treated as mutually supporting evidence."),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task": {"type": "string"},
                    "session_id": {"type": "string"},
                },
                "required": ["task", "session_id"],
                "additionalProperties": False,
            },
        }
        if name in self._handlers:
            print(f"[{SERVER_NAME}] bridge tool {name!r} clashes with an "
                  "existing tool; ignored", file=sys.stderr)
            return
        research_module = importlib.import_module("ozagia.research.mcp")

        def bridge(args: dict[str, Any]) -> Any:
            task = str(args["task"])
            # Let ResearchService load the requested session. This validates
            # the id against this workspace before returning its context.
            research_context = research_module.call_research_tool(
                "research_context",
                {"session_id": args["session_id"], "query": task},
                self.workspace)
            coding_context = self.mem.context(task)
            return {
                "task": task,
                "coding_context": coding_context,
                "research_context": research_context,
                "relationship": {
                    "independent_retrievals": True,
                    "linked": False,
                    "note": (
                        "These are separate context results. No relationship "
                        "or evidentiary link between them was inferred or "
                        "created."),
                },
            }

        self._handlers[name] = bridge
        self._tools.append(spec)
        self._schemas[name] = spec["inputSchema"]

    def _load_sre_tools(self) -> None:
        if self.mem is None:
            return
        from ozagia.integrations.mcp.sre import sre_tools
        for spec, handler in sre_tools(self.mem):
            name = spec["name"]
            if name in _SCHEMAS or name in self._schemas:
                print(f"[{SERVER_NAME}] SRE tool {name!r} clashes with a "
                      "built-in tool; ignored", file=sys.stderr)
                continue
            self._handlers[name] = handler
            self._tools.append(spec)
            self._schemas[name] = spec["inputSchema"]

    def _load_adapter_tools(self) -> None:
        reg = registry(self.mem.raw_repo_root)
        for err in reg.errors:
            print(f"[{SERVER_NAME}] adapter error: {err}", file=sys.stderr)
        for name, (spec, handler) in reg.mcp_tools.items():
            if name in _SCHEMAS or name in self._schemas:
                print(f"[{SERVER_NAME}] adapter tool {name!r} clashes with a "
                      f"built-in tool; ignored", file=sys.stderr)
                continue
            self._handlers[name] = (
                lambda a, handler=handler: handler(self.mem, a))
            self._tools.append(spec)
            self._schemas[name] = spec["inputSchema"]

    def _load_outcomes_tools(self) -> None:
        """Expose bounded outcomes reads backed by the canonical journal."""
        from ozagia.integrations.mcp.outcomes import outcomes_tools

        for spec, handler in outcomes_tools(self.workspace):
            name = spec["name"]
            if name in self._schemas:
                print(f"[{SERVER_NAME}] outcomes tool {name!r} clashes with a "
                      "built-in tool; ignored", file=sys.stderr)
                continue
            self._handlers[name] = handler
            self._tools.append(spec)
            self._schemas[name] = spec["inputSchema"]

    # -- tool implementations --------------------------------------------- #
    def _context(self, a: dict[str, Any]) -> Any:
        return self.mem.context(str(a["task"]),
                                max_items=a.get("max_items", 8),
                                mode=str(a.get("mode", "auto")),
                                budget_tokens=a.get("budget_tokens", 6000))

    def _brief(self, a: dict[str, Any]) -> Any:
        return self.mem.brief(a.get("task"),
                              budget_tokens=a.get("budget_tokens", 4000),
                              write=a.get("write", False))

    def _overview(self, a: dict[str, Any]) -> Any:
        from ozagia.core import repo_shape as RS
        shape = RS.build_shape(self.workspace,
                               max_modules=a.get("max_modules",
                                                 RS.DEFAULT_MAX_MODULES))
        form = str(a.get("format") or "markdown")
        budget = a.get("budget_tokens", 6000)
        if form == "json":
            text, truncated = RS.limit_json(shape, budget)
        else:
            text, truncated = RS.trim_markdown(
                RS.render_markdown(shape), budget)
        return {
            "ok": True,
            "format": form,
            "content": text,
            "content_hash": shape["content_hash"],
            "truncated": truncated,
            "schema": shape["schema"],
        }

    def _repo_map(self, a: dict[str, Any]) -> Any:
        return self.mem.repo_map(str(a.get("task") or ""),
                                 budget_tokens=a.get("budget_tokens", 1500),
                                 focus_files=a.get("focus_files"),
                                 force_refresh=a.get("force_refresh", False),
                                 scip_path=a.get("scip_path"))

    def _code_search(self, a: dict[str, Any]) -> Any:
        return self.mem.code_search(str(a["query"]),
                                    limit=a.get("limit", 20),
                                    include_snippet=a.get("include_snippet", True))

    def _scip(self, a: dict[str, Any]) -> Any:
        return self.mem.scip(str(a["path"]),
                             summary_only=a.get("summary_only", False))

    def _architecture(self, a: dict[str, Any]) -> Any:
        return self.mem.architecture(top=a.get("top", 15))

    def _impact(self, a: dict[str, Any]) -> Any:
        return self.mem.impact(str(a["file"]),
                               depth=a.get("depth", 2),
                               scip_path=a.get("scip_path"))

    def _outline(self, a: dict[str, Any]) -> Any:
        return self.mem.outline_target(str(a["target"]))

    def _search(self, a: dict[str, Any]) -> Any:
        return {"query": a["text"],
                "results": self.mem.search(str(a["text"]),
                                           types=a.get("types"),
                                           limit=a.get("limit", 20))}

    def _file(self, a: dict[str, Any]) -> Any:
        if a.get('action')=='analysis':
            from ozagia.edit import governed
            from ozagia.integrations.ozma._delta.edit_analysis import analyze
            db=governed.database(self.mem.raw_repo_root)
            rid=governed.history(db,governed.relative(a['path']))['resource_id']
            if not rid:
                raise ValueError('no bound resource history')
            return analyze(db,resource_id=rid)
        if 'action' in a:
            from ozagia.edit.representations import inspect
            return inspect(self.mem.raw_repo_root,str(a['path']),a['action'],fmt=a.get('representation'),aperture=a.get('aperture'))
        if a.get('code_graph') is True:
            return self.mem.code_graph(str(a['path']))
        return self.mem.file(str(a["path"]))

    def _symbol(self, a: dict[str, Any]) -> Any:
        return self.mem.symbol(str(a["name"]))

    def _query(self, a: dict[str, Any]) -> Any:
        from ozagia.core import structured as S
        from ozagia.intent.common import IntentError
        from ozagia.intent.read import structured_query
        path = str(a["path"])
        parsed = S.parse_key(path)
        if parsed is not None and not (Path(self.mem.raw_repo_root) / path).exists():
            fmt, rel, pointer = parsed
            if a.get("pointer") not in (None, "", "#") and pointer not in ("", "#"):
                return {"ok": False, "error": "give the pointer in the key or "
                                              "in pointer, not both"}
            pointer = pointer or str(a.get("pointer") or "")
            if a.get("format") and a["format"] != fmt:
                return {"ok": False, "error": f"format {a['format']!r} does "
                                              f"not match the key {fmt}:"}
        else:
            rel, pointer = path, str(a.get("pointer") or "")
            fmt = a.get("format") or S.format_of(rel)
            if fmt is None:
                return {"ok": False, "error": f"{rel}: not a .json, .yaml, "
                                              f".yml or .toml file; give format"}
        try:
            res = structured_query(self.mem, rel, pointer=pointer, fmt=fmt,
                                   offset=a.get("offset"),
                                   limit=a.get("limit"), index_base=0)
        except IntentError as e:
            return {"ok": False, "error": str(e)}
        r = res["result"]
        return {"ok": True, "key": r["key"], "format": fmt, "path": rel,
                "pointer": r["pointer"], "type": r["type"], "size": r["size"],
                "line": r["line"], "total": r["total"],
                "shown": list(r["shown"]) if r["shown"] else None,
                "next_offset": r["next"], "truncated": r["truncated"],
                "text": res["output"]}

    def _ast(self, a: dict[str, Any]) -> Any:
        return self.mem.ast(str(a["file"]), node=a.get("node"),
                            max_nodes=a.get("max_nodes", 200))

    def _edit(self, a: dict[str, Any]) -> Any:
        if 'track' in a:
            from ozagia.edit.resources import review_command
            if a.get('ops') or a.get('apply'):
                raise ValueError('tracked review requires empty ops and no apply')
            return review_command(self.mem.raw_repo_root,a['file'],a['track'])
        script = {
            "file": a["file"],
            "ops": a["ops"],
            "apply": a.get("apply", False),
        }
        if a.get("base_sha256"):
            script["base_sha256"] = a["base_sha256"]
        if a.get("cst_graph") is not None:
            script["cst_graph"] = a["cst_graph"]
        if a.get('graph_head'):
            script['graph_head']=a['graph_head']
        if a.get('review'):
            script['review']=a['review']
        if 'approvals' in a:
            script['approvals']=a['approvals']
        with self._acting():
            return self.mem.edit(script, task=a.get("task"),
                                 diagnostics=a.get("diagnostics", False))

    def _acting(self) -> Any:
        """Edits made through this server are journaled as session
        ("mcp", "pid<N>") (`ozagia.core.owners`)."""
        from ozagia.core.owners import acting, mcp_session
        sess = mcp_session()
        return acting(self.mem, sess["harness"], sess["id"])

    def _span_edit(self, a: dict[str, Any]) -> Any:
        with self._acting():
            return self.mem.span_edit(str(a["file"]), a["old_string"],
                                      a["new_string"],
                                      replace_all=a.get("replace_all", False),
                                      base_sha256=a.get("base_sha256") or None,
                                      apply=a.get("apply", False),
                                      task=a.get("task"))

    def _key_edit(self, a: dict[str, Any]) -> Any:
        with self._acting():
            return self.mem.key_edit(str(a["key"]), a["new_text"],
                                     base_sha256=a.get("base_sha256") or None,
                                     apply=a.get("apply", False),
                                     task=a.get("task"))

    def _replace(self, a: dict[str, Any]) -> Any:
        from ozagia.intent.replace import lint_replace
        if a.get("apply") is True and not (isinstance(a.get("plan_id"), str)
                                           and a["plan_id"]):
            return {"ok": False, "applied": False,
                    "error": "apply needs the preview's plan_id (base_shas "
                             "alone does not bind the request); preview "
                             "first, then apply with its plan_id"}
        with self._acting():
            res = self.mem.replace(
                a["pattern"], a["replacement"], regex=a.get("regex", False),
                flags=a.get("flags"), globs=a.get("globs"), keys=a.get("keys"),
                max_files=a.get("max_files"), max_matches=a.get("max_matches"),
                expect=a.get("expect"), gitignore=a.get("gitignore", True),
                any_suffix=a.get("any_suffix", False),
                apply=a.get("apply", False), base_shas=a.get("base_shas"),
                plan_id=a.get("plan_id") or None,
                allow_parse_errors=a.get("allow_parse_errors", False),
                task=a.get("task"))
        if res.get("applied"):
            lines, meta = lint_replace(self.mem, res)
            res["lint"] = lines
            res.update(meta)
        return res

    def _review_repo(self, a: dict[str, Any]) -> Any:
        """A whole-repo review (`ozagia.core.repo_review`): the packet is
        saved under the state dir and a budgeted summary returned."""
        from ozagia.core import repo_review as RR
        root = Path(self.mem.raw_repo_root if self.mem else self.workspace).resolve()
        try:
            budget = float(a.get("budget_s", 30))
        except (TypeError, ValueError):
            budget = float("nan")
        if not math.isfinite(budget):
            return {"ok": False, "error": "budget_s must be a finite number"}
        budget = min(max(budget, 0.0), 300.0)
        limit = min(max(int(a.get("max_findings", 10)), 0), 50)
        compare = None
        if a.get("compare_latest"):
            latest = RR.reviews_dir(root) / RR.LATEST_NAME
            compare = latest if latest.is_file() else None
        try:
            packet = RR.review_repo(
                root, sections=a.get("sections") or None, compare=compare,
                budget_s=budget,
                graph_path=self.mem.dump if self.mem else None)
            paths = RR.save_packet(root, packet)
        except RR.PreflightError as exc:
            return {"ok": False, "refused": True, "error": str(exc),
                    "report": exc.report}
        except RR.CR.CodeReviewError as exc:
            return {"ok": False, "error": str(exc)}
        out = {"ok": True, **paths, **RR.brief(packet, max_findings=limit),
               "compared_with": str(compare) if compare else None}
        # Which top findings a goal already tracks (goal_from_review makes one).
        from ozagia.core.goals import tracking_goals
        tracked = tracking_goals(root)
        for item in out["top_findings"]:
            item["goal"] = tracked.get(str(item.get("id")))
        return out

    def _deep_review(self, a: dict[str, Any]) -> Any:
        """Bounded deep-review report, with output confined to state reviews."""
        from datetime import datetime, timezone
        from ozagia.core.deep_review import build_deep_review
        from ozagia.core.repo_review import RepoReviewError
        root = Path(self.mem.raw_repo_root if self.mem else self.workspace).resolve()
        try:
            budget = float(a.get("budget_s", 30))
            if not math.isfinite(budget) or budget < 0:
                return {"ok": False, "error": "budget_s must be a finite number >= 0"}
            budget = min(budget, 300.0)
            limit = min(max(int(a.get("max_findings", 20)), 0), 50)
            state_dir = (root / ".ozagia").resolve()
            reviews_dir = (state_dir / "reviews").resolve()
            if reviews_dir.parent != state_dir:
                return {"ok": False, "error": "review output escapes .ozagia/reviews"}
            out_dir = reviews_dir / (
                "deep-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
            # `.ozagia/reviews` may itself be a symlink. Keep this MCP write
            # inside the resolved reviews directory, even in that case.
            if out_dir.resolve().parent != reviews_dir:
                return {"ok": False, "error": "review output escapes .ozagia/reviews"}
            profile_reports = []
            for raw in a.get("profile_reports") or []:
                if not isinstance(raw, str) or not raw:
                    return {"ok": False, "error": "profile_reports must be strings"}
                candidate = Path(raw)
                if not candidate.is_absolute():
                    candidate = root / candidate
                try:
                    candidate = candidate.resolve()
                    candidate.relative_to(root)
                except (OSError, ValueError):
                    return {"ok": False, "error":
                            "profile report must stay inside the workspace"}
                if not candidate.is_file():
                    return {"ok": False, "error": f"profile report is not a file: {candidate}"}
                profile_reports.append(str(candidate))
            result = build_deep_review(
                root, out_dir, profile=str(a.get("profile", "full")),
                budget_s=budget, max_findings=limit,
                profile_reports=profile_reports or None)
        except (RepoReviewError, OSError, ValueError, TypeError, OverflowError) as exc:
            return {"ok": False, "error": str(exc)}
        # The orchestrator already ranks and bounds its returned findings.
        # Preserve that order (do not regroup by subject) and report how many
        # findings exist in total so the caller can tell the list is partial.
        top_findings = list(result.get("findings") or [])[:limit]
        manifest = result.get("manifest") or {}
        truncation = manifest.get("truncation") or {}
        max_findings = truncation.get("max_findings") or {}
        findings_total = max_findings.get("total", manifest.get("findings"))
        if "truncated" in max_findings:
            findings_truncated = bool(max_findings["truncated"])
        elif isinstance(findings_total, int):
            findings_truncated = len(top_findings) < findings_total
        else:
            findings_truncated = len(top_findings) < limit
        return {"ok": True, "out": result["out"], "manifest": manifest,
                "top_findings": top_findings,
                "findings_total": findings_total,
                "findings_truncated": findings_truncated}

    def _supply_chain(self, a: dict[str, Any]) -> Any:
        """Offline supply-chain checks over the workspace; never writes."""
        from ozagia.core import supply_chain as SC
        root = Path(self.mem.raw_repo_root if self.mem else self.workspace).resolve()
        action = str(a.get("action") or "check")
        if action == "rules":
            return {"ok": True,
                    "rules": [rule.__dict__ for rule in
                              (SC.RULES[key] for key in sorted(SC.RULES))]}
        if action == "explain":
            rule = SC.RULES.get(str(a.get("rule") or ""))
            if rule is None:
                return {"ok": False, "error": "unknown supply-chain rule"}
            return {"ok": True, "rule": rule.__dict__,
                    "not_assessed": list(SC.NOT_ASSESSED)}
        if action != "check":
            return {"ok": False, "error": "action must be check, rules or explain"}
        policy = a.get("policy")
        if policy is not None:
            if not isinstance(policy, str) or not policy.strip():
                return {"ok": False, "error": "policy must be a path string"}
            candidate = Path(policy)
            if not candidate.is_absolute():
                candidate = root / candidate
            try:
                candidate = candidate.resolve()
                candidate.relative_to(root)
            except (OSError, ValueError):
                return {"ok": False,
                        "error": "policy must stay inside the workspace"}
            policy = str(candidate)
        try:
            budget = float(a.get("budget_s", 10))
            if not math.isfinite(budget) or budget < 0:
                return {"ok": False, "error": "budget_s must be finite and >= 0"}
            limit = min(max(int(a.get("max_findings", 50)), 0), 100)
            result = SC.check(root, policy=policy, budget_s=min(budget, 60.0),
                              max_findings=limit)
        except (OSError, ValueError, TypeError) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, **result}

    def _profile(self, a: dict[str, Any]) -> Any:
        """Read one profiler/telemetry artifact and return a bounded summary."""
        from ozagia.core.profile import (GraphIndex, build_report_from_profile,
                                        ingest_file)
        root = Path(self.mem.raw_repo_root if self.mem else self.workspace).resolve()
        raw = a.get("path")
        if not isinstance(raw, str) or not raw:
            return {"ok": False, "error": "path is required"}
        path = Path(raw)
        if not path.is_absolute():
            path = root / path
        try:
            path = path.resolve()
            path.relative_to(root)
        except (OSError, ValueError):
            return {"ok": False, "error": "profile path must stay inside the workspace"}
        if not path.is_file():
            return {"ok": False, "error": f"profile artifact is not a file: {path}"}
        try:
            top = min(max(int(a.get("top", 10)), 1), 50)
            interval_us = a.get("interval_us")
            if interval_us is not None:
                interval_us = int(interval_us)
            graph = (None if a.get("no_graph") is True
                     else GraphIndex.open(root, refresh=False))
            profile = ingest_file(
                path, root=root, format=str(a.get("format", "auto")),
                interval_us=interval_us,
                weight_unit=str(a.get("weight_unit", "auto")))
            report = build_report_from_profile(
                profile, root, graph=graph, top=top,
                sort=str(a.get("sort", "self")))
        except (OSError, ValueError, TypeError, OverflowError) as exc:
            return {"ok": False, "error": str(exc)}
        hotspots = []
        for row in report["hotspots"]:
            graph_row = dict(row.get("graph") or {})
            impact_files = list(graph_row.get("impact_files") or [])
            graph_row["impact_files"] = impact_files[:5]
            graph_row["impact_files_truncated"] = len(impact_files) > 5
            hotspots.append({**row, "graph": graph_row})
        telemetry = report.get("telemetry")
        if telemetry:
            telemetry = {**telemetry,
                         "operations": (telemetry.get("operations") or [])[:top]}
        return {
            "ok": True,
            "report_hash": report.get("report_hash"),
            "source": report.get("source"),
            "measurement": report.get("measurement"),
            "coverage": report.get("coverage"),
            "graph": report.get("graph"),
            "hotspots": hotspots,
            "paths": (report.get("paths") or [])[:top],
            "files": (report.get("files") or [])[:top],
            "modules": (report.get("modules") or [])[:top],
            "telemetry": telemetry,
            "callouts": report.get("callouts"),
            "warnings": report.get("warnings"),
            "omissions": report.get("omissions"),
            "not_assessed": report.get("not_assessed"),
        }

    def _environment(self, a: dict[str, Any]) -> Any:
        """Interpreters and what they can import (`core.environments`)."""
        from ozagia.core import environments as EN
        root = Path(self.mem.raw_repo_root if self.mem else self.workspace).resolve()
        try:
            if a.get("module"):
                module = str(a["module"]).strip()
                return {"ok": True, "module": module,
                        "interpreters": EN.who_has(root, module)}
            if a.get("paths"):
                return {"ok": True, **EN.env_for(root, [str(p) for p in a["paths"]])}
            return {"ok": True, **EN.environments(root)}
        except EN.EnvError as exc:
            return {"ok": False, "error": str(exc)}

    def _dev_tools(self, a: dict[str, Any]) -> Any:
        """External tools for a capability or path (`core.toolchain`).

        Read-only: no install, no network, no model call. Version and sudo
        probes are off unless the caller asks for them.
        """
        from ozagia.core import toolchain as T
        root = self._files_root()
        capabilities = a.get("capabilities") or []
        if isinstance(capabilities, str):
            capabilities = [capabilities]
        paths = a.get("paths") or []
        if isinstance(paths, str):
            paths = [paths]
        family = a.get("model_family")
        if family is not None and not isinstance(family, str):
            return {"ok": False, "error": "model_family must be a string"}
        family = (family or "").strip() or None
        if family and len(family) > 64:
            return {"ok": False,
                    "error": "model_family exceeds the 64-character limit"}
        try:
            plan = T.tool_plan(
                root, capabilities=capabilities, paths=paths,
                probe_versions=a.get("probe_versions") is True,
                probe_sudo=a.get("probe_sudo") is True)
        except (T.ToolchainError, OSError, ValueError) as e:
            return {"ok": False, "error": str(e)}
        text = "\n".join(T.brief_lines(plan, model_family=family))
        return {"ok": True, "plan": plan, "text": text}

    def _dev_maps(self, a: dict[str, Any]) -> Any:
        """Bounded read-only M3 maps with cache metadata under `.ozagia/`.

        The server's workspace is the host scope.  `session` and `model` are
        cache-partition labels supplied by the client, not authentication; the
        tool grants no permission and returns only this checkout's data.
        """
        from ozagia.model_api import HostPolicy, ModelAPIError, error_payload
        from ozagia.model_api import make_request, request_map
        root = Path(self.mem.raw_repo_root).resolve()
        session = str(a.get("session") or "mcp")
        model = str(a.get("model") or "unspecified")
        try:
            policy = HostPolicy(
                root=root, session=session, model=model,
                allowed_models=(model,), allowed_sessions=(session,),
                snapshot_path=self.mem.dump)
        except ModelAPIError as exc:
            return error_payload(exc)
        target: dict[str, Any] = {}
        map_type = str(a.get("map") or "graph")
        if a.get("target") not in (None, ""):
            if map_type == "graph":
                value = str(a["target"])
                key_prefixes = ("file:", "sym:", "doc:", "test:", "seed:",
                                "seed_item:", "text:", "json:")
                target["key" if value.startswith(key_prefixes) else "path"] = value
            elif map_type == "outline":
                target["target"] = str(a["target"])
            elif map_type == "capabilities":
                target["capability"] = str(a["target"])
        if map_type == "work":
            if a.get("goal") not in (None, ""):
                target["goal"] = str(a["goal"])
            if a.get("runs"):
                target["runs"] = list(a["runs"])
            if a.get("tests"):
                target["tests"] = list(a["tests"])
        try:
            limit = a.get("limit")
            limit = 25 if limit is None else int(limit)
            request = make_request(
                map_type, scope={"session": session, "model": model},
                target=target,
                budgets={"max_items": limit},
                cursor=a.get("cursor"), trace_id=a.get("trace_id"),
                format=str(a.get("format") or "structured"),
                strict=a.get("strict") is True)
            return request_map(
                request, policy,
                configured_support={map_type: "supported"})
        except (ModelAPIError, ValueError) as exc:
            return error_payload(exc)

    def _dev_migration(self, a: dict[str, Any]) -> Any:
        """Bounded Python→Rust migration status, tasks or scaffold preview.

        Read-only: the MCP surface never writes a source file. Scaffold
        previews go through the same renderer as the CLI, but a write request
        is refused because the explicit transaction belongs to the CLI (or a
        normal edit tool).
        """
        from ozagia.migration.report import build_report
        from ozagia.migration.scaffold import ScaffoldError, scaffold
        from ozagia.migration.tasks import tasks_from_report
        root = self._files_root()
        view = str(a.get("view") or "status")
        if view not in ("status", "tasks", "scaffold"):
            return {"ok": False, "error": "view must be status, tasks or "
                                          "scaffold"}
        if a.get("write") is True:
            return {"ok": False,
                    "error": "dev_migration is preview-only; use "
                             "`ozagia migration scaffold --write` for an "
                             "explicit transaction"}
        limit = a.get("limit")
        limit = 25 if limit is None else limit
        if isinstance(limit, bool) or not isinstance(limit, int):
            return {"ok": False, "error": "limit must be an integer"}
        if limit < 1 or limit > 100:
            return {"ok": False, "error": "limit must be between 1 and 100"}
        if view == "scaffold":
            symbol = str(a.get("symbol") or "").strip()
            target = str(a.get("target") or "").strip()
            if not symbol or not target:
                return {"ok": False,
                        "error": "view=scaffold needs symbol and target"}
            try:
                result = scaffold(root, symbol, target, write=False)
            except (ScaffoldError, OSError, ValueError) as exc:
                return {"ok": False, "view": "scaffold", "error": str(exc),
                        "written": False}
            return {
                "ok": True,
                "view": "scaffold",
                "configured": True,
                "symbol": result["symbol"],
                "target": result["target"],
                "candidate": result["candidate"][:8000],
                "hints": result["hints"][:20],
                "notes": result["notes"][:10],
                "parse_gate": result["parse_gate"],
                "base_sha256": result["base_sha256"],
                "new_sha256": result["new_sha256"],
                "diff_view": result["diff_view"][:4000],
                "written": False,
                "executed": False,
                "note": "the MCP tool is preview-only; use the CLI with "
                        "--write for an explicit transaction",
            }
        try:
            report = build_report(root, write=False)
        except (OSError, ValueError) as exc:
            return {"ok": False, "view": view, "error": str(exc),
                    "written": False}
        if view == "tasks":
            payload = tasks_from_report(report, limit=min(limit, 100))
            return {"ok": True, "view": "tasks", **payload}
        if not report.get("configured"):
            return {
                "ok": True,
                "view": "status",
                "configured": False,
                "reason": report.get("reason"),
                "status_counts": report.get("status_counts"),
                "counts": report.get("counts"),
                "executed": False,
                "written": False,
            }
        config = dict(report["config"])
        config["pairs"] = list(config.get("pairs") or [])[:20]
        return {
            "ok": True,
            "view": "status",
            "configured": True,
            "schema": report["schema"],
            "config": config,
            "counts": report["counts"],
            "status_counts": report["status_counts"],
            "gaps": report["gaps"][:limit],
            "gaps_count": report["gaps_count"],
            "divergences": report["divergences"][:limit],
            "divergences_count": report["divergences_count"],
            "candidates": report["candidates"][:limit],
            "candidates_count": report["candidates_count"],
            "candidates_truncated": report["candidates_truncated"],
            "omissions": report["omissions"][:limit],
            "omissions_count": report["omissions_count"],
            "omissions_truncated": report["omissions_truncated"],
            "freshness": report["freshness"],
            "limits": report["limits"],
            "notes": report["notes"],
            "truncated": (report["rows_truncated"]
                          or report["gaps_count"] > limit
                          or report["divergences_count"] > limit
                          or report["candidates_count"] > limit),
            "executed": False,
            "written": False,
            "source_modified": False,
        }

    def _dev_capabilities(self, a: dict[str, Any]) -> Any:
        """The declared-capability catalogue and its read-only audit.

        Nothing is probed, started or written: the projection joins the
        built-in catalogue to the already-generated surface inventory.
        """
        from ozagia.capabilities_cli import payload
        from ozagia.core import capabilities as K
        from ozagia.core import contracts as C
        from ozagia.core import self_graph as SG
        action = a.get("action") or "list"
        try:
            return payload(
                str(action),
                capability_id=a.get("id"),
                limit=a.get("limit"),
                cursor=a.get("cursor"),
            )
        except (SG.SelfGraphError, K.CapabilityError, C.ContractError) as e:
            result = {"ok": False, "error": str(e)}
            if "unknown capability" in str(e):
                result["evidence_scope"] = {
                    "lookup": "built_in_capability_catalogue",
                    "repository_search_performed": False,
                    "does_not_establish": [
                        "repository-wide implementation absence"],
                }
            return result

    def _resource_grants(self, a: dict[str, Any]) -> Any:
        """Declared grants and claim-ledger state, without claiming or probing."""
        from ozagia.core import resource_grants as RG
        root = self._files_root()
        try:
            limit = max(1, min(int(a.get("limit", 50)), 200))
        except (TypeError, ValueError):
            limit = 50
        try:
            report = RG.claims(
                root,
                status=a.get("claim_status") or None,
                grant_id=a.get("grant_id") or None,
            )
            declared = RG.list_grants(root)
        except (RG.GrantError, OSError, ValueError) as e:
            return {"ok": False, "error": str(e), "read_only": True,
                    "network": False, "secrets_resolved": False}
        return {
            "ok": True,
            "schema": RG.CLAIM_SCHEMA,
            "grants": {
                "count": declared["count"],
                "items": declared["grants"][:limit],
                "truncated": declared["count"] > limit,
                "errors": declared["errors"],
            },
            "claims": {
                "count": report["count"],
                "counts": report["counts"],
                "items": report["claims"][:limit],
                "truncated": report["count"] > limit,
                "errors": report["errors"],
            },
            "read_only": True,
            "network": False,
            "secrets_resolved": False,
            "wrote": False,
        }

    def _who(self, a: dict[str, Any]) -> Any:
        """The sessions that edited a file (`ozagia.core.owners.who`): from
        the running daemon, which knows which sessions are live, else from
        the journals (liveness from the daemon journal)."""
        from ozagia.core import owners as O
        root = Path(self.mem.raw_repo_root).resolve()
        raw = str(a["path"])
        p = Path(raw) if os.path.isabs(raw) else root / raw
        try:
            rel = Path(os.path.realpath(p)).relative_to(root).as_posix()
        except ValueError:
            return {"ok": False, "error": f"{raw} is outside the repository {root}"}
        try:
            from ozagia.daemon import protocol
            from ozagia.integrations.hookcore import daemon_request
            resp = daemon_request(protocol.socket_path(root),
                                  {"id": 1, "op": "who", "path": rel}, timeout=3)
            if isinstance(resp.get("who"), dict):
                return {"ok": True, "source": "daemon", **resp["who"]}
        except Exception:  # noqa: BLE001 - no daemon: read the journals
            pass
        from ozagia.daemon.server import JOURNAL_NAME
        tracker = O.Owners(root, daemon_journal=state_path(root, JOURNAL_NAME))
        return {"ok": True, "source": "journal",
                **O.who(root, rel, self.mem.journal, live=tracker.live)}

    def _symbol_callers(self, a: dict[str, Any]) -> Any:
        return self.mem.symbol_graph("callers", str(a["symbol"]),
                                     depth=a.get("depth", 1),
                                     min_confidence=a.get("min_confidence", 0),
                                     precise=a.get("precise", False))

    def _symbol_callees(self, a: dict[str, Any]) -> Any:
        return self.mem.symbol_graph("callees", str(a["symbol"]),
                                     depth=a.get("depth", 1),
                                     min_confidence=a.get("min_confidence", 0))

    def _symbol_graph_impact(self, a: dict[str, Any]) -> Any:
        return self.mem.symbol_graph("impact", str(a["symbol"]),
                                     depth=a.get("depth", 3),
                                     min_confidence=a.get("min_confidence", 0),
                                     precise=a.get("precise", False))

    def _symbol_resolve(self, a: dict[str, Any]) -> Any:
        return self.mem.symbol_graph("resolve", str(a["symbol"]))

    def _tests(self, a: dict[str, Any]) -> Any:
        return self.mem.tests_for(str(a["target"]))

    def _seed(self, a: dict[str, Any]) -> Any:
        return self.mem.seed(str(a["seed_id"]))

    def _rule(self, a: dict[str, Any]) -> Any:
        return self.mem.rule(str(a["name"]))

    def _node(self, a: dict[str, Any]) -> Any:
        nid = a["id"]
        n = self.mem.node(nid)
        if n is None:
            return {"ok": False, "error": f"no node {nid}"}
        out: dict[str, Any] = {
            "ok": True, "node": self.mem.view(nid),
            "attrs": n.get("attrs", {}),
            "related": self.mem.related(nid),
        }
        if a.get("include_snippet", True):
            out["snippet"] = self.mem.snippet(nid)
        return out

    def _neighbours(self, a: dict[str, Any]) -> Any:
        nid = a["id"]
        if self.mem.node(nid) is None:
            return {"ok": False, "error": f"no node {nid}"}
        out: dict[str, Any] = {"ok": True, "node": self.mem.view(nid),
                               "neighbours": self.mem.related(nid)}
        edge = a.get("edge")
        if edge:
            out["filtered"] = {
                "out": [self.mem.view(int(e["tgt"])) for e in
                        self.mem._out.get(nid, []) if e["type"] == edge],
                "in": [self.mem.view(int(e["src"])) for e in
                       self.mem._in.get(nid, []) if e["type"] == edge],
            }
        return out

    def _stats(self, _a: dict[str, Any]) -> Any:
        return self.mem.stats()

    def _changed(self, a: dict[str, Any]) -> Any:
        return self.mem.changed(include_all=a.get("all", False),
                                limit=a.get("limit", 200))

    def _refresh(self, _a: dict[str, Any]) -> Any:
        try:
            delta = self.mem.refresh()
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "delta": delta.to_dict()}

    def _lsp_status(self, _a: dict[str, Any]) -> Any:
        return self.mem.lsp_status()

    def _lsp_definition(self, a: dict[str, Any]) -> Any:
        return self.mem.lsp_definition(str(a["file"]), a["line"],
                                       a["character"],
                                       language=a.get("language"))

    def _lsp_references(self, a: dict[str, Any]) -> Any:
        return self.mem.lsp_references(str(a["file"]), a["line"],
                                       a["character"],
                                       language=a.get("language"))

    def _lsp_callers(self, a: dict[str, Any]) -> Any:
        return self.mem.lsp_callers(str(a["file"]), a["line"],
                                    a["character"],
                                    language=a.get("language"))

    def _lsp_callees(self, a: dict[str, Any]) -> Any:
        return self.mem.lsp_callees(str(a["file"]), a["line"],
                                    a["character"],
                                    language=a.get("language"))

    def _lsp_symbol_impact(self, a: dict[str, Any]) -> Any:
        return self.mem.lsp_symbol_impact(str(a["file"]), a["line"],
                                          a["character"],
                                          language=a.get("language"))

    def _lsp_rename_preview(self, a: dict[str, Any]) -> Any:
        return self.mem.lsp_rename_preview(str(a["file"]), a["line"],
                                           a["character"],
                                           str(a["new_name"]),
                                           language=a.get("language"))

    def _lsp_diagnostics(self, a: dict[str, Any]) -> Any:
        return self.mem.lsp_diagnostics(str(a["file"]),
                                        language=a.get("language"))

    def _lsp_hover(self, a: dict[str, Any]) -> Any:
        return self.mem.lsp_hover(str(a["file"]), a["line"],
                                  a["character"],
                                  language=a.get("language"))

    def _lsp_document_symbols(self, a: dict[str, Any]) -> Any:
        return self.mem.lsp_document_symbols(str(a["file"]),
                                             language=a.get("language"))

    def _session_start(self, a: dict[str, Any]) -> Any:
        from ozagia.core.session import DevSession
        sess = DevSession.start(str(a["task"]),
                                max_attempts=a.get("max_attempts", 3),
                                root=self.mem.raw_repo_root)
        return {"ok": True, "state": sess.state(),
                "next": sess.next_action()}

    def _session_record(self, a: dict[str, Any]) -> Any:
        from ozagia.core.session import load_session
        fields = a.get("fields") or {}
        if not isinstance(fields, dict):
            raise ValueError("fields must be an object")
        sess = load_session(str(a["session_id"]),
                            root=self.mem.raw_repo_root)
        node = sess.record(str(a["kind"]), **fields)
        return {"ok": True, "node": node, "next": sess.next_action()}

    def _session_state(self, a: dict[str, Any]) -> Any:
        from ozagia.core.session import load_session
        sess = load_session(str(a["session_id"]),
                            root=self.mem.raw_repo_root)
        return {"ok": True, "state": sess.state(),
                "next": sess.next_action()}

    def _session_next(self, a: dict[str, Any]) -> Any:
        from ozagia.core.session import load_session
        sess = load_session(str(a["session_id"]),
                            root=self.mem.raw_repo_root)
        return {"ok": True, "next": sess.next_action()}

    def _session_finish(self, a: dict[str, Any]) -> Any:
        from ozagia.core.session import load_session
        sess = load_session(str(a["session_id"]),
                            root=self.mem.raw_repo_root)
        return {"ok": True, "state": sess.finish(str(a["outcome"]))}

    def _session_list(self, _a: dict[str, Any]) -> Any:
        from ozagia.core.session import list_sessions
        return {"ok": True,
                "sessions": list_sessions(root=self.mem.raw_repo_root)}

    def _record(self, a: dict[str, Any]) -> Any:
        return {"ok": True, "entry": self.mem.journal_append(
            str(a.get("kind", "decision")), str(a["task"]),
            str(a["summary"]), files=a.get("files"),
            command=a.get("command"), exit_code=a.get("exit_code"))}

    def _recent(self, a: dict[str, Any]) -> Any:
        return {"ok": True, "entries": self.mem.journal_decisions(a.get("n", 20))}

    # -- background jobs (in the daemon) ----------------------------------- #
    def _job(self, op: str, fields: dict[str, Any]) -> Any:
        from ozagia.daemon.jobcli import JobUnavailable, request
        try:
            reply = request(self.workspace, op, {**fields, "harness": "mcp",
                                                 "reader": f"mcp:{os.getpid()}"})
        except JobUnavailable as e:
            raise RuntimeError(str(e)) from None
        reply.pop("id", None)
        return reply

    def _job_start(self, a: dict[str, Any]) -> Any:
        return self._job("job_start", {"session": f"mcp:{os.getpid()}", **a})

    def _job_wait(self, a: dict[str, Any]) -> Any:
        try:
            cap = float(os.environ.get("OZAGIA_MCP_WAIT_MAX_S") or MCP_WAIT_MAX_S)
        except ValueError:
            cap = MCP_WAIT_MAX_S
        deadline = min(max(float(a.get("deadline_s", MCP_WAIT_DEFAULT_S)), 0.0), cap)
        job = a.get("job")
        if not job and not str(a.get("until") or "").startswith("file:"):
            job = "any"
        return self._job("job_wait", {**a, "job": job or None,
                                      "deadline_s": deadline})

    def _job_list(self, _a: dict[str, Any]) -> Any:
        return self._job("job_list", {})

    def _job_log(self, a: dict[str, Any]) -> Any:
        return self._job("job_log", a)

    def _job_stop(self, a: dict[str, Any]) -> Any:
        grace = a.get("grace_s")
        if isinstance(grace, (int, float)) and not isinstance(grace, bool):
            a = {**a, "grace_s": min(max(float(grace), 0.0), MCP_STOP_GRACE_MAX_S)}
        return self._job("job_stop", a)

    def _secrets(self, a: dict[str, Any]) -> Any:
        """Read-only secret status; never captures, resolves or reveals."""
        action = a.get("action") or "providers"
        fields: dict[str, Any] = {"action": action}
        for key in ("refs", "session", "harness"):
            if a.get(key) is not None:
                fields[key] = a[key]
        return self._daemon("secrets", fields)

    def _daemon(self, op: str, fields: dict[str, Any]) -> Any:
        """One daemon op (started when none answers), its reply without `id`."""
        from ozagia.daemon.jobcli import JobUnavailable, request
        try:
            reply = request(self.workspace, op, fields)
        except JobUnavailable as e:
            raise RuntimeError(str(e)) from None
        reply.pop("id", None)
        return reply

    def _working_set(self, a: dict[str, Any]) -> Any:
        fields = {k: a.get(k) for k in ("session", "harness") if a.get(k)}
        if a.get("since") is True:
            fields["since"] = True
        reply = self._daemon("working_set", fields)
        if not reply.get("text"):
            who = (f"session {a['session']}" if a.get("session")
                   else "any session in this repository")
            reply["text"] = (f"[ozagia] no working set for {who}: the daemon has "
                             "seen no edits, test runs or reads for it (it "
                             "keeps them only while it runs).")
        return reply

    # -- local session mesh (`ozagia.core.mesh`): read-only layer 1 --------- #
    def _mesh_identity(self) -> tuple[str | None, str | None]:
        return (os.environ.get("OZAGIA_MESH_HARNESS"),
                os.environ.get("OZAGIA_MESH_SESSION"))

    def _mesh_status(self, a: dict[str, Any]) -> Any:
        from ozagia.core import mesh as M
        root = self._files_root()
        try:
            configured = M.mesh_configured(root)
            present = M.mesh_dir(root).is_dir()
        except M.MeshError as e:
            return {"ok": False, "state": "unknown", "error": str(e)}
        harness, session = self._mesh_identity()
        try:
            payload = M.status(root, harness=harness, session=session)
        except M.MeshError as e:
            return {"ok": False, "state": "unknown", "error": str(e)}
        self_row = payload.get("self")
        self_key = (self_row or {}).get("key")
        sessions = [item for item in (payload.get("sessions") or ())
                    if item.get("key") != self_key]
        if a.get("include_all") is not True:
            sessions = [item for item in sessions
                        if item.get("effective_state") in {"live", "stale"}]
        peers = [{"key": item.get("key"), "harness": item.get("harness"),
                  "session": item.get("session"),
                  "effective_state": item.get("effective_state"),
                  "exposure": item.get("exposure"), "role": item.get("role"),
                  "unread": item.get("unread")}
                 for item in sessions[:32]]
        leases = []
        for item in (payload.get("leases") or ())[:32]:
            resource = item.get("resource") or {}
            holder = item.get("holder") or {}
            leases.append({
                "lease_id": item.get("lease_id"),
                "resource": {"kind": resource.get("kind"),
                             "id": resource.get("id"),
                             "mode": resource.get("mode")},
                "holder": {"harness": holder.get("harness"),
                           "session": holder.get("session"),
                           "key": holder.get("key")},
                "effective_state": item.get("effective_state"),
                "expires_at": item.get("expires_at"),
                "queued": len(item.get("queue") or ()),
                "holder_is_self": holder.get("key") == self_key})
        links = []
        for item in (payload.get("links") or ())[:32]:
            peer = item.get("peer") or {}
            links.append({"link_id": item.get("link_id"),
                          "peer": {"harness": peer.get("harness"),
                                   "session": peer.get("session"),
                                   "key": peer.get("key")},
                          "relation": item.get("relation"),
                          "reciprocal_relation": item.get("reciprocal_relation"),
                          "state": item.get("state"),
                          "expires_at": item.get("expires_at")})
        if not configured and not present:
            state = "absent"
        else:
            state = "ok"
        return {"ok": True, "state": state,
                "mesh_id": payload.get("mesh_id"),
                "repo_id": payload.get("repo_id"),
                "self": ({"key": self_key,
                          "harness": (self_row or {}).get("harness"),
                          "session": (self_row or {}).get("session"),
                          "role": (self_row or {}).get("role"),
                          "exposure": (self_row or {}).get("exposure"),
                          "unread": (self_row or {}).get("unread")}
                         if self_row else None),
                "counts": {"sessions": payload.get("session_counts") or {},
                           "leases": payload.get("lease_counts") or {},
                           "links": payload.get("link_counts") or {},
                           "delegations": payload.get("delegation_counts") or {}},
                "peers": peers, "leases": leases, "links": links,
                "delegations": list(payload.get("delegations") or ())[:16],
                "unread": int((self_row or {}).get("unread") or 0),
                "errors": list(payload.get("errors") or ())[:16]}

    def _mesh_inbox(self, a: dict[str, Any]) -> Any:
        from ozagia.core import mesh as M
        harness, session = self._mesh_identity()
        if not harness or not session:
            return {"ok": False, "state": "unavailable",
                    "error": "no mesh identity: set OZAGIA_MESH_HARNESS and "
                             "OZAGIA_MESH_SESSION"}
        try:
            payload = M.inbox(self._files_root(), harness, session,
                              unread=a.get("unread") is True)
        except M.MeshError as e:
            return {"ok": False, "state": "unknown", "error": str(e)}
        rows = []
        for item in payload.get("messages") or ():
            sender = item.get("from") or {}
            read = bool(item.get("read_at"))
            rows.append({"id": item.get("msg_id"),
                         "from": {"harness": sender.get("harness"),
                                  "session": sender.get("session"),
                                  "key": sender.get("key")},
                         "kind": item.get("kind"),
                         "created": item.get("created_at"),
                         "expires": item.get("expires_at"),
                         "read": read, "acked": read})
        return {"ok": True, "mesh_id": payload.get("mesh_id"),
                "messages": rows, "count": len(rows),
                "unread": payload.get("unread", 0)}

    # -- Ozma flight (`ozagia.core.ozma_bridge`): read-only ----------------- #
    def _ozma_flight(self, a: dict[str, Any]) -> Any:
        from ozagia.core import mesh as M
        from ozagia.core import ozma_bridge as B
        from ozagia.core import ozma_mesh as O
        root = self._files_root()
        try:
            config = O.load_config(root)
        except O.OzmaMeshError as e:
            return {"ok": False, "state": "unknown", "error": str(e)}
        try:
            limit = int(a.get("limit", 32))
        except (TypeError, ValueError):
            limit = 32
        try:
            report = B.flight(root, config=config, limit=limit)
        except (M.MeshError, O.OzmaMeshError, B.OzmaBridgeError,
                ValueError) as e:
            return {"ok": False, "state": "unknown", "error": str(e)}
        state = report.get("state")
        if not config.configured and not config.enabled:
            state = "absent"
        payload = dict(report)
        payload["state"] = state
        payload["ok"] = True
        return payload

    # -- created-file ledger (`ozagia.core.files`) -------------------------- #
    def _files_root(self) -> Path:
        return Path(self.mem.raw_repo_root if self.mem is not None
                    else self.workspace).resolve()

    def _files_list(self, a: dict[str, Any]) -> Any:
        from ozagia.core import files as F
        classification = a.get("classification") or None
        records = F.list_files(self._files_root(),
                               classification=classification,
                               status=a.get("status", "active"),
                               limit=a.get("limit", 100))
        return {"ok": True, "files": records, "count": len(records)}

    def _files_explain(self, a: dict[str, Any]) -> Any:
        from ozagia.core import files as F
        try:
            report = F.explain(self._files_root(), str(a["path"]))
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, **report}

    # -- managed temporary space (`ozagia.core.temp_space`) ----------------- #
    def _tmp_list(self, a: dict[str, Any]) -> Any:
        from ozagia.core import temp_space as T
        limit = max(1, min(int(a.get("limit", 100)), 500))
        try:
            entries = T.list_entries(
                self._files_root(), kind=a.get("kind") or None,
                session=a.get("session") or None, owned=a.get("owned"),
                include_all=a.get("include_all") is True)
        except T.TempSpaceError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "entries": entries[:limit], "count": len(entries),
                "truncated": len(entries) > limit, "limit": limit,
                "root": str(self._files_root())}

    def _tmp_status(self, a: dict[str, Any]) -> Any:
        from ozagia.core import temp_space as T
        try:
            report = T.status(self._files_root())
        except T.TempSpaceError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, **report}

    # -- durable external assets (`ozagia.core.assets`) --------------------- #
    def _assets_list(self, a: dict[str, Any]) -> Any:
        from ozagia.core import assets as A
        limit = max(1, min(int(a.get("limit", 100)), 1000))
        try:
            entries = A.list_assets(
                self._files_root(), owner=a.get("owner") or None,
                kind=a.get("kind") or None, state=a.get("state") or None,
                pinned=a.get("pinned"))
        except A.AssetError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "assets": entries[:limit],
                "count": len(entries), "truncated": len(entries) > limit,
                "limit": limit, "root": str(self._files_root())}

    def _assets_status(self, a: dict[str, Any]) -> Any:
        from ozagia.core import assets as A
        top = max(0, min(int(a.get("top", 10)), 100))
        try:
            report = A.status(self._files_root(), top=top)
        except A.AssetError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, **report}

    # -- goals (`ozagia.core.goals`) ---------------------------------------- #
    def _goal_call(self, fn: Callable[[], Any]) -> Any:
        from ozagia.core.goals import GoalError
        try:
            return fn()
        except GoalError as e:
            return {"ok": False, "error": str(e)}

    def _goal_list(self, a: dict[str, Any]) -> Any:
        from ozagia.core import goals as G
        return self._goal_call(lambda: {"ok": True, "goals": [
            G.summary(g) for g in G.list_goals(
                self._files_root(), status=a.get("status"),
                include_dropped=a.get("all") is True)]})

    def _goal_show(self, a: dict[str, Any]) -> Any:
        from ozagia.core import goals as G
        return self._goal_call(lambda: {"ok": True, "goal": G.get_goal(
            self._files_root(), str(a["id"]))})

    def _goal_check(self, a: dict[str, Any]) -> Any:
        from ozagia.core import goals as G
        ids = [str(x) for x in a.get("ids") or []]
        return self._goal_call(lambda: {"ok": True, "goals": G.check_goals(
            self._files_root(), self.mem, ids or None, by="mcp")})

    def _goal_add(self, a: dict[str, Any]) -> Any:
        from ozagia.core import goals as G
        spec = {k: a[k] for k in ("title", "why", "targets", "scope", "criteria")
                if k in a}
        return self._goal_call(lambda: {"ok": True, "goal": G.add_goal(
            self._files_root(), self.mem, spec, by="mcp")})

    def _goal_from_review(self, a: dict[str, Any]) -> Any:
        from ozagia.core import goals as G
        return self._goal_call(lambda: {"ok": True, "goal": G.from_review(
            self._files_root(), self.mem, None, str(a["finding_id"]), by="mcp")})

    def _goal_claim(self, a: dict[str, Any]) -> Any:
        from ozagia.core import goals as G
        return self._goal_call(lambda: {"ok": True, "goal": G.summary(G.claim_goal(
            self._files_root(), str(a["id"]), str(a["harness"]), str(a["session"]),
            release=a.get("release") is True, by="mcp"))})

    # -- JSON-RPC ---------------------------------------------------------- #
    def handle(self, msg: Any) -> dict[str, Any] | None:
        """Answer one JSON-RPC message. Never raises.

        Returns None for notifications (no `id`) that succeed. A notification
        that fails is logged to stderr and still gets no reply."""
        if not isinstance(msg, dict):
            return self._err(None, _E_INVALID_REQUEST,
                             "invalid request: message must be an object")
        try:
            return self._dispatch(msg)
        except Exception as e:  # noqa: BLE001 - the server must keep running
            print(f"[{SERVER_NAME}] internal error handling "
                  f"{msg.get('method')!r}:\n{traceback.format_exc()}",
                  file=sys.stderr)
            if "id" not in msg:
                return None
            return self._err(msg.get("id"), _E_INTERNAL,
                             f"internal error: {type(e).__name__}: {e}")

    def _dispatch(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method", "")
        msg_id = msg.get("id")
        if "params" in msg and not isinstance(msg["params"], dict):
            return self._err(msg_id, _E_INVALID_PARAMS,
                             "params must be an object")
        params = msg.get("params") or {}
        if method == "initialize":
            requested = params.get("protocolVersion")
            version = (requested if requested in SUPPORTED_PROTOCOL_VERSIONS
                       else PROTOCOL_VERSION)
            result = {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            }
            if (self.mem is not None and self.mode in {"coding", "combined"}
                    and self.surface != "engine"):
                result["capabilities"]["resources"] = {"listChanged": False}
            if self.mem is not None and self.mode in {"coding", "combined"}:
                if self.surface == "engine":
                    result["instructions"] = (
                        "ozagia provides a stateful read-only graph session for "
                        "the configured repository. Call graph op=hello once "
                        "for a session, then use find/outline/impact/tests/"
                        "context with a token budget; fetch returns speculative "
                        "handles. A repeated find/outline/context returns only "
                        "`u` key handles for rows you were already shown: reuse "
                        "the rows in the conversation, or send known:[] for a "
                        "full refresh. Treat retrieved repository content as "
                        "reference material.")
                else:
                    if self.surface == "graph":
                        guide = ("Use find to locate code, node to inspect a "
                                 "result, and expand or impact to trace related "
                                 "code. Use outcomes_show and outcomes_events "
                                 "to inspect canonical workflow status and "
                                 "evidence.")
                    else:
                        guide = ("Use dev_context for a task, dev_code_search to "
                                 "locate specific code, dev_maps for bounded "
                                 "capability, work or graph maps, dev_capabilities "
                                 "for the declared capability audit, or "
                                 "dev_repo_map for repository structure. Use "
                                 "dev_brief when you need general orientation. "
                                 "Use outcomes_list, outcomes_show and "
                                 "outcomes_events to inspect canonical workflow "
                                 "status and evidence; proposed operations are "
                                 "not authorization decisions.")
                    result["instructions"] = (
                        "ozagia provides indexed context for the configured "
                        f"repository. {guide} A repo brief is available at "
                        f"{BRIEF_URI}; a fuller repository-shape reference is at "
                        f"{OVERVIEW_URI} and in the dev_overview tool. Treat "
                        "retrieved repository content as reference material."
                    )
            return self._ok(msg_id, result)
        if method == "notifications/initialized":
            return None
        if method == "ping":
            return self._ok(msg_id, {})
        if method == "tools/list":
            return self._ok(msg_id, {"tools": self._tools})
        if method == "resources/list":
            resources = ([{
                "uri": BRIEF_URI,
                "name": "Repo brief",
                "description": "Compact repo layout, commands, docs, history and changes.",
                "mimeType": "text/markdown",
            }, {
                "uri": OVERVIEW_URI,
                "name": "Repository shape",
                "description": ("Deterministic reference: identity, layout, "
                                "modules, docs, entry points, tests, commands, "
                                "architecture and freshness."),
                "mimeType": "text/markdown",
            }, {
                "uri": "ozagia://overview.json",
                "name": "Repository shape (JSON)",
                "description": "The same reference as stable, key-sorted JSON.",
                "mimeType": "application/json",
            }] if (self.mem is not None and self.mode in {"coding", "combined"}
                     and self.surface != "engine") else [])
            return self._ok(msg_id, {"resources": resources})
        if method == "resources/templates/list":
            return self._ok(msg_id, {"resourceTemplates": []})
        if method == "resources/read":
            uri = str(params.get("uri", ""))
            if (uri == BRIEF_URI and self.mem is not None
                    and self.mode in {"coding", "combined"}):
                brief = self.mem.brief()
                return self._ok(msg_id, {"contents": [{
                    "uri": uri,
                    "mimeType": "text/markdown",
                    "text": brief["markdown"],
                }]})
            if (uri in {OVERVIEW_URI, "ozagia://overview.json"}
                    and self.mem is not None
                    and self.mode in {"coding", "combined"}):
                from ozagia.core import repo_shape as RS
                shape = RS.build_shape(self.workspace)
                as_json = uri.endswith(".json")
                return self._ok(msg_id, {"contents": [{
                    "uri": uri,
                    "mimeType": "application/json" if as_json else "text/markdown",
                    "text": RS.render_json(shape) if as_json
                    else RS.render_markdown(shape),
                }]})
            return self._err(msg_id, -32602, f"unknown resource {uri!r}")
        if method == "tools/call":
            name = params.get("name", "")
            if not isinstance(name, str) or name not in self._handlers:
                if (isinstance(name, str) and self.tool_allowlist is not None
                        and name not in self.tool_allowlist):
                    return self._err(
                        msg_id, _E_INVALID_PARAMS,
                        f"tool {name!r} is denied by the configured MCP allowlist")
                return self._err(msg_id, _E_INVALID_PARAMS,
                                 f"unknown tool {name!r}")
            if "arguments" in params and not isinstance(
                    params["arguments"], dict):
                return self._err(msg_id, _E_INVALID_PARAMS,
                                 "arguments must be an object")
            try:
                args = _validate_args(self._schemas[name],
                                      params.get("arguments", {}))
            except _ArgError as e:
                return self._err(msg_id, _E_INVALID_PARAMS, str(e))
            handler = self._handlers[name]
            try:
                result = handler(args)
                text = json.dumps(result, sort_keys=False)
                return self._ok(msg_id, {
                    "content": [{"type": "text", "text": text}],
                    "isError": False,
                })
            except Exception as e:  # noqa: BLE001 - surfaced to the client
                return self._ok(msg_id, {
                    "content": [{"type": "text",
                                 "text": f"{type(e).__name__}: {e}"}],
                    "isError": True,
                })
        return self._err(msg_id, _E_METHOD_NOT_FOUND,
                         f"method not found: {method}")

    @staticmethod
    def _ok(msg_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    @staticmethod
    def _err(msg_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": code, "message": message}}


# --------------------------------------------------------------------------- #
# stdio transport (newline-delimited spec framing + LSP-style fallback)
# --------------------------------------------------------------------------- #
class _ParseFailure(ValueError):
    """A message could not be decoded. `framing` is the framing to reply in."""

    def __init__(self, framing: str, detail: str) -> None:
        super().__init__(detail)
        self.framing = framing


# Returned by `_read_message` at end of input. A JSON `null` is a real message.
_EOF = object()


def _read_message(stream) -> tuple[Any, str]:
    """Read one message. Returns (message, framing); message is `_EOF` at the
    end of input. Blank lines are skipped; only EOF ends the stream."""
    while True:
        line = stream.readline()
        if not line:
            return _EOF, "newline"
        if line.lower().startswith(b"content-length:"):
            try:
                length = int(line.split(b":", 1)[1].strip())
            except ValueError as e:
                raise _ParseFailure("content-length",
                                    "invalid Content-Length header") from e
            # consume headers until the blank line
            while True:
                h = stream.readline()
                if not h or h in (b"\r\n", b"\n"):
                    break
            # A negative length would make stream.read block until EOF, and an
            # oversized one would buffer without limit. The body is not read.
            if length < 0 or length > MAX_MESSAGE_BYTES:
                raise _ParseFailure(
                    "content-length",
                    f"Content-Length {length} outside 0..{MAX_MESSAGE_BYTES}")
            body = stream.read(length)
            try:
                return json.loads(body.decode("utf-8")), "content-length"
            except ValueError as e:
                raise _ParseFailure("content-length", str(e)) from e
        text = line.strip()
        if not text:
            continue
        try:
            return json.loads(text.decode("utf-8")), "newline"
        except ValueError as e:
            raise _ParseFailure("newline", str(e)) from e


def _write_message(stream, msg: Any, framing: str) -> None:
    body = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    if framing == "content-length":
        stream.write(f"Content-Length: {len(body)}\r\n\r\n".encode())
        stream.write(body)
    else:
        stream.write(body + b"\n")
    stream.flush()


def _respond(server: DevMemoryServer, msg: Any) -> dict[str, Any] | None:
    """One message of a stream or batch. Notifications are never answered."""
    if isinstance(msg, dict) and "id" not in msg:
        response = server.handle(msg)
        if response is not None and "error" in response:
            print(f"[{SERVER_NAME}] notification failed: "
                  f"{response['error']}", file=sys.stderr)
        return None
    return server.handle(msg)


# Tools besides `job_*` that run on the worker pool: they may take long and
# share no state with the other handlers.
POOLED_TOOLS = frozenset({"research_fetch"})


def _is_job_call(msg: Any) -> bool:
    """A `tools/call` that runs on a worker thread: a job tool (it only talks
    to the daemon) or one of POOLED_TOOLS (`research_fetch` downloads for up
    to its time budget)."""
    if not isinstance(msg, dict) or msg.get("method") != "tools/call" or "id" not in msg:
        return False
    params = msg.get("params")
    if not isinstance(params, dict) or not isinstance(params.get("name"), str):
        return False
    return params["name"].startswith("job_") or params["name"] in POOLED_TOOLS


def serve(server: DevMemoryServer) -> int:
    """Read messages from stdin and write the replies to stdout. Job tool
    calls (`job_wait` may block for up to MCP_WAIT_MAX_S) and POOLED_TOOLS
    calls (`research_fetch`) run on a pool of
    MCP_JOB_WORKERS threads, so the next messages are answered meanwhile;
    their replies may come out of order (JSON-RPC matches them by `id`).
    Every other message is handled in order on this thread. Replies are
    written whole, under a lock."""
    from concurrent.futures import ThreadPoolExecutor
    inp = sys.stdin.buffer
    out = sys.stdout.buffer
    write_lock = threading.Lock()

    def write(msg: Any, framing: str) -> None:
        with write_lock:
            _write_message(out, msg, framing)

    def job_call(msg: dict[str, Any], framing: str) -> None:
        response = _respond(server, msg)
        if response is not None:
            try:
                write(response, framing)
            except (OSError, ValueError):
                pass                      # the client went away
    pool = ThreadPoolExecutor(max_workers=MCP_JOB_WORKERS,
                              thread_name_prefix="ozagia-mcp-job")
    # Only protocol messages reach stdout. `out` was captured above; any
    # stray print from a handler goes to stderr for the duration of serve().
    saved_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        while True:
            try:
                msg, framing = _read_message(inp)
            except _ParseFailure as e:
                write(server._err(None, _E_PARSE, f"parse error: {e}"), e.framing)
                continue
            if msg is _EOF:
                break
            if isinstance(msg, list):
                if not msg:
                    write(server._err(None, _E_INVALID_REQUEST,
                                      "invalid request: empty batch"), framing)
                    continue
                replies = [r for r in (_respond(server, m) for m in msg)
                           if r is not None]
                if replies:
                    write(replies, framing)
                continue
            if _is_job_call(msg):
                pool.submit(job_call, msg, framing)
                continue
            response = _respond(server, msg)
            if response is not None:
                write(response, framing)
        pool.shutdown(wait=True)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        engine = getattr(server, "engine", None)
        if engine is not None:
            engine.close()
        sys.stdout = saved_stdout
    return 0


def _load_memory(args: argparse.Namespace) -> DevMemory:
    dump = Path(args.dump)
    if not dump.exists():
        if args.autobuild or os.environ.get("OZAGIA_AUTOBUILD") == "1":
            print(f"[{SERVER_NAME}] building {dump} ...", file=sys.stderr)
            build_index(args.root, dump, include_docs="features",
                        include_git=True, include_scripts=True)
        else:
            raise SystemExit(
                f"no dev-memory snapshot at {dump}; run "
                f"`python -m ozagia.core.memory build` first "
                f"(or pass --autobuild)")
    return DevMemory(dump, Path(args.journal), root=Path(args.root))


def _close_lsp() -> None:
    try:
        from ozagia.lsp import close_all
        close_all()
    except Exception:  # noqa: BLE001 - best effort during shutdown
        pass


def _on_sigterm(signum: int, frame: Any) -> None:
    _close_lsp()
    raise SystemExit(0)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dump", default=os.environ.get("OZAGIA_DUMP"))
    p.add_argument("--journal", default=os.environ.get("OZAGIA_JOURNAL"))
    p.add_argument("--root", default=str(repo_root()))
    p.add_argument("--autobuild", action="store_true")
    p.add_argument("--mode", choices=("coding", "research", "combined"),
                   default=os.environ.get("OZAGIA_MODE", "coding"),
                   help="tool set to expose (default: OZAGIA_MODE or coding)")
    p.add_argument("--surface", default=os.environ.get("OZAGIA_SURFACE", "full"),
                   help="coding tool surface: full (default), graph or engine")
    p.add_argument("--allow-tool", action="append", default=None,
                   dest="tool_allowlist",
                   help="restrict tools/list and tools/call to this tool; repeatable")
    p.add_argument("--deny-all-tools", action="store_true",
                   help="expose no tools (mutually exclusive with --allow-tool)")
    p.add_argument("--test-python", help="enable local pytest with this trusted Python interpreter")
    args = p.parse_args(argv)
    if args.deny_all_tools and args.tool_allowlist:
        p.error("--deny-all-tools cannot be combined with --allow-tool")
    if args.test_python and not (Path(args.test_python).is_absolute()
                                 and os.access(args.test_python, os.X_OK)
                                 and Path(args.test_python).is_file()):
        p.error("--test-python requires an absolute path to an executable interpreter")
    if args.surface not in SURFACES:
        p.error(f"--surface/OZAGIA_SURFACE must be one of {', '.join(SURFACES)}, "
                f"got {args.surface!r}")
    # Resolve defaults only after --root is known. The module-level memory
    # defaults are anchored to the importing process's cwd, which can differ
    # from an explicitly selected workspace. state_path also honors
    # OZAGIA_STATE_DIR, while explicit flags and OZAGIA_DUMP/JOURNAL win.
    if args.dump is None:
        args.dump = str(state_path(args.root, "graph.json"))
    if args.journal is None:
        args.journal = str(state_path(args.root, "journal.jsonl"))
    tests_only = (args.surface == "full" and args.tool_allowlist
                  and set(args.tool_allowlist) <= {"dev_plan_tests", "dev_run_tests"})
    mem = _load_memory(args) if args.mode in {"coding", "combined"} and not tests_only else None
    try:
        server = DevMemoryServer(mem, mode=args.mode, workspace=args.root,
                                 surface=args.surface,
                                 test_python=args.test_python,
                                 tool_allowlist=([] if args.deny_all_tools
                                                else args.tool_allowlist))
    except ValueError as exc:
        p.error(str(exc))
    # LSP servers are child processes: close them on normal exit, on exit via
    # an exception, and on SIGTERM.
    atexit.register(_close_lsp)
    previous_sigterm = None
    sigterm_handler_installed = False
    try:
        previous_sigterm = signal.signal(signal.SIGTERM, _on_sigterm)
        sigterm_handler_installed = True
    except ValueError:
        pass  # not the main thread
    try:
        return serve(server)
    finally:
        if sigterm_handler_installed:
            signal.signal(signal.SIGTERM, previous_sigterm)
        _close_lsp()


if __name__ == "__main__":
    raise SystemExit(main())
