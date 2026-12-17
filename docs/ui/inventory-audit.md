# Rust migration inventory audit procedure

[Inventory map](migration-inventory.md) · [DAG](implementation-dag.md)

This is an audit checklist, not evidence of completeness. Static search generates candidates; runtime discovery, tests and owner review close the inventory.

## 1. Establish source and module baseline

- Record accepted commit, working-tree status and interpreter/toolchain context.
- Enumerate `find src/ozagia -type f -name '*.py' | sort`; separately enumerate tests, scripts, evaluation, examples and add-ins. Classify shipped runtime vs development/support code.
- Inspect package and nested `__main__.py`, `main`, argparse dispatchers, imports and dynamic registration. A `main()` does not necessarily imply an installed command.
- Record every package/module with owner, consumers, Rust crate target, compatibility-only decision and exclusions.

## 2. Commands and external interfaces

- Parse `[project.scripts]` from `pyproject.toml`, reconcile targets against `src/ozagia/__main__.py` and nested package entry points. For each capture args, defaults, stdout/stderr, exit codes, files/network/process side effects, auth, tests and callers. Enumerate repository scripts and CI invocations separately.
- Discover HTTP routes/methods/statuses and auth modes; include static/unknown paths, SSE, downloads, OIDC, WebAuthn, internal HTTP engine, sockets, daemon RPC, MCP tools, LSP, adapters and public Python extension APIs.
- For each endpoint/tool document protocol version, caller/principal, request/response schema, errors, streaming, idempotency and compatibility clients. Validate through runtime route/help/tool listing as well as source and tests.

## 3. Persistence, writers and effects

- Search writes (`write_text`, `write_bytes`, writable `open`, atomic replace/rename, database statements, subprocesses), then trace wrappers and callers. Search misses are not proof of no write.
- Record every format: path/store, readers, **each writer**, authority, version, lock/atomicity/backup, principal/project scope, unknown-field behavior and conversion/rollback.
- Include session/journal/transcript/receipt/checkpoint, tasks/goals, graph/index, config, credential/keyring, caches, preferences, research/evidence, reports and project-local data.
- Trace external effects separately: model/provider/network, cloud, editor/host files, process execution, notifications and signing. Classify read-only, reversible mutation and irreversible/external effect.
- Define the one-writer transition and prove backup/restore, interrupted writes, idempotency and rollback before migration.

## 4. Capability and test map

For each user capability link route/command, modules, data, auth/capabilities, UI destinations, progress/cancel, failure/recovery, optional dependency, tests and parity fixture. Map formats: TOML/JSON/JSONL/YAML/HCL/Markdown/source/PDF/office/media/evaluation; distinguish lossless edits from generated output.

Map every `pyproject.toml` extra and its transitive/system tools to Rust features or an external optional executable. Verify missing dependency behavior—especially assurance/security must fail closed, never downgrade silently. Preserve integration protocol, installation, update and rollback contracts for MCP, LSP, adapters, hooks, language servers, OpenCode/Codex/Ocelot and federation.

## 5. Reproducible candidate searches

```sh
find src/ozagia -type f -name '*.py' | sort
grep -R -nE 'BaseHTTPRequestHandler|do_(GET|POST|PUT|DELETE)|argparse|add_parser|add_tool|endpoint' src/ozagia --include='*.py'
grep -R -nE 'write_text|write_bytes|\.open\(|os\.replace|os\.rename|os\.unlink|mkdir\(|subprocess\.|requests\.|urlopen|INSERT|UPDATE|DELETE' src/ozagia --include='*.py'
```

Run supported `--help`, runtime route/tool registries and tests; trace indirect writes and reconcile external consumers with maintainers. Record negative search results as “not found in this pass”, not absence.

**Completeness blocker:** dynamic registrations, indirect library writes, user plugin/configuration paths and undocumented external consumers require runtime validation and owner confirmation. This procedure itself has not performed those checks.
