# A graph-owned Rust library

This is an Ozagia provider pilot for the [OzmaDS code-graph draft](https://github.com/ozmalabs/ozma-sdk/blob/main/spec/prose/profiles/ozmads-code-graph.md). The SDK owns the representation, revisions and byte projection. `src/ozagia/program_graph/_sdk.py` is a generated offline copy of `python/ozma_sdk/ozmads_code_graph.py`; check it from the Ozagia root with `python3 scripts/sync_ozmads_code_graph.py /path/to/ozma-sdk --check`. Omit `--check` to refresh it after reviewing an SDK change. This keeps the pilot usable before publication of the draft SDK package. For a trusted pre-draft pilot document add `"schema": "org.ozma.data.code-graph/1"` at the top level and verify `pg status` before editing. The SDK read contract does not authorize local writes.

`program.json` owns **only `src/lib.rs`**. It contains ordered syntax nodes, token bytes, parent revisions and a head digest. Cargo consumes the checked-in projection. `tests/contract.rs`, the manifests and `contracts.json` are separately reviewed inputs. Changing the admission limit must not silently change the expected behavior.

Use Ozagia's development environment with Tree-sitter Python and Rust installed. Run these commands from the Ozagia root. Work in a disposable copy, because this walkthrough deliberately breaks the contract. The graph editor requires Python 3.12+, and applying edits requires POSIX directory locking. Cargo is only needed for the explicit validation commands.

```bash
demo=$(mktemp -d)
cp -R examples/program-graph "$demo/crate"
pg() { .venv/bin/python -m ozagia.program_graph --root "$demo/crate" "$@"; }
validate() { cargo test --manifest-path "$demo/crate/Cargo.toml" --locked --offline; }
pg status
pg project | cmp - "$demo/crate/src/lib.rs"
validate
head=$(pg status | jq -r .head)
token=$(pg status | jq -r '.tokens[] | select(.kind=="integer_literal") | .id')
pg edit integer "$token" 8 9 --expected "$head"
pg edit integer "$token" 8 9 --expected "$head" --apply
cargo metadata --manifest-path "$demo/crate/Cargo.toml" --offline --locked --format-version 1 > "$demo/meta.json"
pg plan "$demo/meta.json" --target "$(rustc -vV | sed -n 's/^host: //p')" --toolchain "$(rustc -V)"
validate  # admission_boundary must fail on nine
pg restore "$head" --expected "$(pg status | jq -r .head)" --apply
validate
```

`status` reports head, history, token IDs, indexed Rust declarations and source hash. Exit 1 indicates drift. Ordinary edits refuse drift. Save any external changes first; `reconcile --expected HEAD --source-sha256 HASH` previews replacing the current source with the graph projection. Add `--apply` only after reviewing it. Each file is backed up and replaced atomically through Ozagia's edit transaction. The graph is written first; if the second write fails, rerun status and reconcile. The pair is not a single filesystem transaction. `project` writes raw bytes to stdout even when the projection is absent. If a projection is missing, recreate it explicitly from that output before using status.

`inspect PATH` imports a file to stdout as a **source-owned** snapshot. It never enrolls the file for writes. Missing parsers and unsupported formats yield opaque byte leaves. A stored tree can still be projected without a parser. Review graph and projection together in Git; a head hash detects incidental corruption but does not authenticate an author.

## Concurrent proposals

For interactive development, open `pg session --cargo` in two terminals using the **same** demo root. Use a third terminal for `pg watch`. The watcher streams JSON on changes to local claims, graph HEAD and drift, sampled every 100 ms. A claim is visible synchronously to the next cooperating proposer. You can reserve a leaf before implementing a change. The first declaration has priority on overlapping reads/writes; independent workers can validate in parallel. Start sessions without `--cargo` for coordination only. Only enable Cargo for a trusted example: private directories isolate files, not execution permissions.

Each session prints its ID and starting `base`. Send one JSON object per line. Substitute values from `pg status` for `ID` and the received session base for `BASE`:

```jsonl
{"action":"reserve","reads":[],"writes":["ID"]}
{"action":"propose","operations":[{"op":"integer","id":"ID","before":"8","after":"9"}]}
{"action":"clashes"}
{"action":"validate"}
```

This edit should fail the boundary test. While another session is running, revise your proposal with `propose`, yield one contested leaf with `{"action":"refresh","drop":["ID"]}`, accept current HEAD and replay remaining changes with `{"action":"refresh"}`, or yield everything with `{"action":"close"}`. A proposal replaces the previous set. Dropping a read explicitly withdraws that assumption. Never drop a read the change still relies on. `refresh` invalidates previous validation. To try a passing edit, rename **both** `count` identifiers to `total` in one proposal. Once reviewed, send `{"action":"publish","expected":"BASE","apply":true}`. Validation and publication are separate requests so agents can review the proposal; publish validates automatically if needed.

Each session owns an in-memory starting snapshot. Every Cargo run gets a new temporary crate and target directory. The first passing publisher to acquire the final root lock advances `program.json` HEAD. Git HEAD is untouched. If a different session advanced HEAD, the later publisher checks its declared dependencies, replays independent edits and tests the combination outside the lock. If HEAD changes again, publication retries up to four times. Rejected combinations leave the winner intact. The Python API also supports `first.preview_together(second, runner)` to check a combination **before either publishes**. This speculative check gives no publication credit. The low-level `edit`, `restore`, `merge` and `reconcile` commands are manual maintenance operations outside the live protocol.

The board stores IDs, revision and process ownership under the configured Ozagia state directory. All participants need the same local state directory and host. Use one controller per session. EOF or close releases claims; dead PIDs are pruned on the next board access. A reused PID can delay cleanup. Crashed sessions lose unpublished proposals. This pilot snapshots only the fixed manifest, lock, contracts, integration test and graph-owned library. Other layouts, additional build inputs, changed test files, undeclared reads and mutable toolchain environments require review. Keep the same toolchain and environment throughout a session.

### One-shot merge

`pg merge proposals.json --expected HEAD` takes a list of up to three proposals against the same head. Each has `expected_revision`, `scope`, `reads`, `writes` and `operations`. Declare leaf IDs explicitly (256 IDs per scope, 64 operations per proposal). Example operation: `{"op":"rename","id":"TOKEN_ID","before":"count","after":"total"}`. Select both declaration and use for a parameter rename. Missing reads cannot be inferred. Write/write and read/write intersections reject the batch. A successful preview has one candidate revision; `--apply` commits it after checking the base again. Run the compiler and tests even for disjoint edits.

IDs survive supported token edits and rollback. A fresh parse assigns IDs by file path and structural position; identity across arbitrary external moves, insertions or parser versions is unproven. Only identifier and unsigned decimal substitutions preserving parse structure are supported. No automatic reference propagation, semantic equivalence proof, generated macro editing or cross-file atomicity is provided. The linear history stores full trees and is capped by the 64 MiB graph file limit. Use this as a small local experiment.
