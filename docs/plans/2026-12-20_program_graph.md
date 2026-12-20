# Program graph pilot — 2026-12-20

Scope: local, opt-in Python package `src/ozagia/program_graph/`. Imported files stay source-owned. Only an explicitly opted-in standalone Rust example is graph-owned. No existing index formats, live agents or release dependencies change. All IDs are strings. All operations on graph data are pure until explicit apply. Use Python stdlib plus optional existing parsers, no target imports or implicit builds.

| ID | Needs | Bound and acceptance |
|---|---|---|
| P1 | — | `syntax.py`: lossless ordered Python/Rust syntax forest, deterministic import, serialization and validation. Preserve arbitrary bytes, incomplete programs and opaque unsupported files. Test exact round trips, including Unicode, CRLF, comments, macros, cfg and invalid bytes. |
| P2 | P1 | `model.py`: revisioned graph document, typed rename and literal edits on syntax nodes, stable IDs across explicit edits, optimistic guards, inverse revision, preview and conflict tests. |
| P3 | — | `semantics.py`: compiler context + resolved Cargo dependency graph, conservative Rust/Python symbol evidence with unresolved edges explicit, context invalidation. Test real scratch Cargo feature changes and Python dynamic input. |
| P4 | P1,P2 | `storage.py`, `__main__.py`, `examples/program-graph/`: explicit graph authority for one pure Rust crate. Source preview, apply via edit transaction, drift detection, reconciliation, history and rollback. Ordinary Cargo must work. |
| P5 | — | `planning.py`: bounded agent read/write sets, conflict checks, context selection, affected reverse dependencies, strongly connected components and validation DAG. Test cycles, overlap and independent writers. |
| P6 | P2,P3,P4,P5 | Integrate planning, evidence and contracts with graph revisions, exercise a real compile/test and incremental edit, record latency, limitations and compiler integration decision. |
| P7 | P4,P5,P6 | Capture independent sessions, run each candidate privately, publish by expected revision and revalidate after intervening changes. Demonstrate a combined failure that passes in isolation. |
| P8 | P7 | Announce pre-edit intent across local processes. Show conflicts before validation, stream changes, yield contested leaves and replay the remainder. |

[Run the pilot](../../examples/program-graph/README.md) · [Evidence and decisions](../results/2026-12-20_program_graph.md)

Interfaces (each module imports independently):

- P1 `parse(path: str, data: bytes) -> dict`, `project(tree: dict) -> bytes`, `validate(tree: dict) -> None`. JSON tree `{'path':str,'language':str,'root':str,'nodes':{id:{'kind':str,'children':[id,...]}}}`. Leaves include `'data'` (ASCII base64); no offsets required. Every byte belongs to exactly one leaf. IDs deterministic on fresh parse, editable leaves retain IDs when only `data` changes. Parser-independent validation must reject malformed ownership, cycles, unreachable nodes and invalid base64. Use real Tree-sitter where installed. No package init edits by workers.
- P3 `cargo_context(metadata: dict, *, target: str, features: list[str], toolchain: str) -> dict` returns JSON with `fingerprint` and `dependencies` (consumer ID → list of supplier IDs) including Cargo resolved edges. `python_references(data: bytes) -> dict` for static and unresolved Python relations. Rust symbol resolution via existing SCIP or compiler output when available; explicitly label confidence and limitations. No implicit subprocesses in library.
- P5 `plan(dependencies: dict[str,list[str]], changed: list[str]) -> dict` returns JSON `affected` (sorted list), `waves` (list of waves, each a list of SCCs, each SCC sorted list of IDs; dependencies first). `conflicts(left: dict,right: dict) -> list[str]` sorted overlapping IDs with at least one writer, inputs have `reads` and `writes` lists. `context(dependencies: dict[str,list[str]], seeds: list[str], limit: int) -> list[str]`. Deterministic, no external deps.
- Each worker owns only its named module and `tests/test_program_graph_<module>.py`. Shared package init, transaction, integration, examples, benchmark and documentation are coordinated separately.
