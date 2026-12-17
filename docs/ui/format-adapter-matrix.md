# Format, parser and extension boundary matrix

Source audit for the Rust migration inventory. This records current behavior
and explicit gaps; it is not runtime parity evidence. Source paths are relative
to the repository root.

## Edit formats

All built-in edit adapters route reads and writes through `edit/txn.py` for
confined reads, base-hash checks, encoding/newline preservation, backups and
atomic replacement. The adapter's parser refusal remains part of its contract.

| Suffix | Current edit boundary | Dependency and missing behavior |
|---|---|---|
| `.py` | `edit/code_edit.py` AST/symbol edits; registered Python edit engine can intercept | Stdlib AST. A named unregistered engine errors; it does not fall back to another engine. |
| `.md`, `.markdown` | `edit/markdown.py` section edits | No optional parser identified. |
| `.json` | `edit/json_edit.py` path edits using source spans | No optional parser identified. |
| `.tf`, `.tofu`, `.hcl` | `edit/hcl.py` block/attribute scanner | No HCL library required by this adapter. |
| `.yaml`, `.yml` | `edit/yaml_edit.py` round-trip edits | Requires `ruamel.yaml`; missing dependency is an explicit `ozagia[edit-yaml]` error. |
| `.rs` | `edit/rust_edit.py` symbol edits, otherwise `edit/cst.py` | Parse-checked CST writes require tree-sitter and Rust grammar. Synthetic CST graphs are accepted; without parser/graph, writes are refused. |
| `.lua` | `edit/cst.py` | Same parser requirement and synthetic graph path as Rust. |
| `.toml`, `.cfg`, `.ini` | Explicit refusal | Structural graph editing is refused. |
| Other suffixes | Unknown adapter | Unsupported-file error. |

## Index formats and optional parsers

`index/tag_languages.py` maps Python to stdlib AST. Tree-sitter tags cover
Rust, Lua, TypeScript/TSX, JavaScript/JSX, Go, Java, C/C++, Kotlin and Swift.
Rust and Kotlin use bundled tag queries; other grammars expect the package's
`queries/tags.scm`. Missing/broken grammar, query or parser yields empty tags
from `extract_tags()`; `extract_tags_status()` reports the error and
`backend_status()` reports availability. Rust may still get additive import
tags from `index/rust_symbols.py` when tree-sitter extraction fails.

`index/text_nodes.py` treats Python, Rust, Lua, Markdown, JSON and tag-language
suffixes as structured, but this does not mean every suffix has a full parser.
Other tracked text becomes line chunks; YAML and TOML are text-only examples.
SCIP JSON export works without protobuf bindings. Binary `.scip` requires
`scip_pb2` plus protobuf; missing bindings raise
`ScipProtobufUnavailableError` and are reported by `scip_protobuf_status()`.

## Dynamic Python adapter boundary

`adapters.py` exposes edit engines, graph indexers, graph queries and MCP
tools. It discovers installed `ozagia.adapters` entry points, modules in
project config, then `$OZAGIA_ADAPTERS` (`module:attr`). Configured module paths
and the target root are temporarily added to `sys.path`. Each `register`
failure is captured in `Registry.errors` and later adapters continue. Cache
keys include root, config source signatures and the environment setting.

These adapters execute Python in the Ozagia process. Path scoping and exception
isolation are present; a sandbox or Rust ABI is not established. Rust needs an
explicit compatibility contract for callable edit engines, indexer context,
query callbacks and MCP tool handlers. `integrations/mcp/server.py` loads
adapter tools, reports registry errors, rejects names colliding with built-in
schemas, and validates arguments against JSON schema before calling handlers.
Research tools are mode-specific; SRE and outcomes providers are separate.

## Rust migration evidence still required

- Run parser parity fixtures per language and format, including malformed,
  unknown-field, BOM and newline cases.
- Record parser and grammar versions, optional feature mapping, and exact
  unavailable/refusal behavior in the Rust distribution.
- Prove edit adapters preserve transaction semantics and do not add a text
  patch fallback.
- Decide the supported Python adapter compatibility period, trust boundary,
  process isolation, and replacement ABI before removing Python loading.
- Verify MCP registration and schema behavior across built-in and adapter
  tools, including collisions and partial adapter failures.

Evidence is static source review; no tests or builds were run for this matrix.
