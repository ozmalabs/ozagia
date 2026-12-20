# Program graph pilot — local results, 2026-12-20

[Plan](../plans/2026-12-20_program_graph.md) · [Example and live session commands](../../examples/program-graph/README.md)

## Representation and validation

From Ozagia, `.venv/bin/python scripts/program_graph_bench.py --cargo` exercised Git-tracked Python and Rust files under `src/ozagia` and `rust` at 4f3c1fa7 in the working checkout. 687 files (18,627,309 bytes) went through Tree-sitter, ordered nodes, sorted JSON serialization, JSON import and byte projection. **Zero byte mismatches, zero opaque fallbacks**, 38.634 s in one run. New untracked pilot files were outside that corpus. This measures preservation, not semantic equivalence. Missing parser support falls back to opaque bytes; the benchmark treats fallback as incomplete coverage.

The fixed Rust example passed before mutation. Five iterations changed the bound from 8 to 9 in the canonical graph, applied it, observed the expected `admission_boundary` failure, appended a restore revision and passed again. The benchmark checks revision and projection agreement and records the revision, Cargo context and result. A preliminary harness read a nonexistent `applied` flag and timed already-edited code as a baseline; its conclusions were discarded.

| Iteration | Unchanged Cargo (ms) | Graph edit through test failure (ms) | Restored Cargo (ms) |
|---|---:|---:|---:|
| 1 | 35.11 | 138.33 | 119.38 |
| 2 | 33.47 | 127.52 | 119.68 |
| 3 | 35.43 | 131.37 | 124.74 |
| 4 | 33.41 | 136.29 | 120.49 |
| 5 | 34.42 | 140.43 | 121.86 |

Median edit-to-result was 136.29 ms on this tiny crate. These measurements use warm Cargo artifacts; concurrent live sessions intentionally use separate directories. No Rust compiler speedup is inferred. Keep compilation through ordinary Cargo. A new backend would need independent evidence for correctness, cross-target support and incremental compilation cost.

## Integration and sessions

- Ozagia's Rust symbol index maps declaration names to syntax IDs. Exact spans support stale and ambiguous evidence; caller-provided symbol evidence carries provenance. Cargo workspace resolution includes active features, toolchain and target context. A scratch two-crate test verifies that a renamed supplier breaks the predicted downstream build. Python import analysis remains conservative. No borrow-checker or complete call graph is claimed.
- The dependency planner condenses cycles into validation waves. Up to three scoped proposal lists can be merged into one revision. A validation result is attached to a revision and context; the library trusts the caller's result. Contracts select tests, not formal proofs.
- Concurrent Cargo tests use two snapshots containing a cost function `2 + 4` with a maximum of seven. Each separate `+1` passes. A combined speculative run fails before publication. The first publisher succeeds and the second is rejected when the rebased candidate fails. A compatible pair passes and preserves both changes. Another test advances HEAD during validation. Live reservation, conflict reporting, release across process boundaries, stale inputs, rollback, and recovery from an interrupted second file write have focused tests.
- Authority is limited to one Rust library in the example. Imported files remain source-owned. The revision chain is linear, and local claims are cooperative. Cross-host collaboration, long-term storage compaction, identity through arbitrary moves, implicit propagation of references and automatic integration with external editors remain future work.
