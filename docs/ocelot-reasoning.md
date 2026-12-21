# Ocelot reasoning in Ozagia

`dev_context` uses Ocelot automatically for keyed task anchors. `dev_impact`
adds potential effects for an exact indexed path. Both remain read-only.
Ocelot supplies one shortest witness per reachable dependent in its bounded
Rust TypedGraph profile. Ozagia chooses context items and actions. Findings
cannot approve a proposal, certify a test or bypass verification.

The projection uses indexed keys and revision fingerprints. Unhashed nodes
use an attribute digest, with an owning file hash when available. This is a
snapshot: refresh the index after external edits. A missing edge, unsupported
predicate or clipped selection can hide affected resources. Document path
mentions depend on configured path prefixes. Up to 16 anchors, 256 nodes,
768 edges and 128 links per direction per node are projected; automatic
context reserves at most 600 estimated tokens and one sixth of its remaining
budget for explanations. A small budget can omit explanations entirely.

## Track an investigation

From an indexed checkout, use an exact relative path:

```sh
ozagia-reason --watch src/policy.py --depth 2
ozagia-reason --scope "$SCOPE" --latest
ozagia-reason --scope "$SCOPE" --point "$POINT"
```

Use the returned `scope` and `point` for the last two commands. Committed
incremental reingestion projects each watch again and runs Ocelot only when
the graph or profile changes. This is synchronous; cost grows with watch
count. Full index rebuilds and external writes alone do not trigger it.
`missing anchor` and `incomplete` retire active findings and retain the last
projection for rediscovery. Check `mem.reasoning_updates` for refresh errors.
Snapshot and ledger writes are separate: after an interruption, refresh or
repeat the watch before relying on history. A watch follows a file key;
renaming a file requires a new watch.

For an explicit cross-domain assessment, save this as `request.json`:

```json
{"schema":"org.ozma.reasoning.request/1","depth":2,"focus":["policy"],
 "nodes":[{"id":"policy","revision":"1","kind":"Requirement","maximum":900,"unit":"s"},
          {"id":"setting","revision":"2","kind":"Config","value":1800,"unit":"s"},
          {"id":"manual","revision":"3","kind":"Doc"}],
 "edges":[["setting","constrained_by","policy"],["manual","documents","setting"]]}
```

```sh
ozagia-reason --scope timeout --request request.json
ozagia-reason --scope timeout --request amended.json --expected "$POINT"
```

The caller supplies facts, identities, revisions and relations. Ocelot compares
explicit integer lower and upper bounds with identical units; differing units yield
`unknown`. Arbitrary prose and contract interpretation are outside this profile.
Explicit requests require resubmission after changes.
OzmaDelta retains the supplied graph, observations, finding points and causal
parents in checkout-specific SQLite state. Avoid putting secrets in requests.
`superseded` lists transitions for that assessment. Unchanged findings keep
their points; a historical point preserves its original inputs and result.

## Documents and alternatives

`ozagia-reason --scope expiry --document policy.md` projects explicit clauses
from Markdown or DOCX paragraphs. Keep one clause per paragraph, for example:

```text
Policy R: timeout <= 900 seconds
Setting C: timeout = 1800 seconds
Proposal A: timeout = 900 seconds
Proposal B: timeout = 1200 seconds
```

Identifiers must be unique. `>=` supplies a lower bound. Metrics match exactly.
The SDK records paragraph indices and source digests. Results compare each
candidate independently with every matching bound. A candidate meeting one
bound may still fail another. This projection inherits the SDK's text-only
Word limitations and does not accept or edit any document. The three leading
keywords are reserved; malformed clauses fail the request.

The bundled profile stores a native `graph_to_dict` snapshot with finding and
premise edges. With a trusted Ocelot checkout on `PYTHONPATH` and a compatible
native wheel installed, `ozagia-reason --scope expiry --compare BEFORE AFTER`
restores two current-profile assessments and runs seeded structural analogy.
Use trusted local history only. The output includes seed hashes and a separate
graph checkpoint; OzmaDelta records both parents. Correspondences are hypotheses.
At most 64 findings per assessment can be compared. Process state, compiled
rules and learned runtime caches are outside the checkpoint.

## Project execution

On an indexed checkout the serial and split project runners prioritize eligible
tasks that affect other tasks. The split runner defers related peers during
active attempts. Workers receive an impact count and projection digest, without
extra write grants. The approved DAG, verifier, candidate checks and quotas
remain authoritative. A missing, stale or clipped index can miss relationships;
only explicit plan dependencies guarantee ordering and prerequisite handoff.
Scheduling uses bounded graph findings and falls back to approved order when
the index is absent or unreadable. Refresh the index after external changes.

## Authoring native graphs and seeds

The SDK exposes `ozma_sdk.ocelot_data.Seed` and `Graph`. Use `Seed(raw)` or
`Graph(raw)` to open native UTF-8 JSON, including graph snapshots from
`Graph.from_dict(result['native_graph'])`. To author a seed:

```python
from ozma_sdk.ocelot_data import Seed, Graph

base = Seed.create('review', depends_on=['shape_vocabulary'])
seed = base.edit([{'op': 'append', 'section': 'nodes', 'item': {
    'local_id': 1, 'type': 'Concept', 'attrs': {'name': 'review'}
}}], expected=base.revision)
graph = Graph.create()
```

`raw` preserves original bytes until a change; eager edits produce formatted JSON.
`data` returns a detached dict. `Graph` uses integer IDs and `next_id`; seed
edges use `{"local": 1}` or external selectors. Use `append`, guarded
`replace`/`remove` (section, zero-based index and exact before object),
`set_attrs`, `remove_node`, or seed `metadata`. Sections include nodes,
edges, and for seeds, productions, rules and reflexes. Batch edits validate
the final structure. External references, rule bodies, DSL types, production
admission and runtime behavior still require Ocelot qualification. Do not
execute untrusted graphs or manifests.

### Working through an aperture

For large resources, use a seekable binary stream or `PinnedFile.open()`.
`Graph.aperture` and `Seed.aperture` index sections and node IDs in temporary
SQLite storage. The eager byte constructors and `Resource.preview` retain
their 256 and 64 MiB allocation guards. Ozagia chooses streaming edits
automatically and pages inspections above 1 MiB. Total file length has no
application-level ceiling on the streaming path.

```python
from tempfile import TemporaryFile
from ozma_sdk.ocelot_data import Seed

with open('seeds/grounded_lexicon.json', 'rb') as src, Seed.aperture(src) as view:
    page = view.page('graph.nodes', offset=2000, limit=4, budget=65536)
    fragment = view.read('graph.nodes', 2000, 0, 1024)
    with TemporaryFile() as candidate:
        report = view.render([{'op':'metadata', 'fields':{'version':'2.0.0'}}],
                             candidate, expected=view.revision)
```

```sh
ozagia-edit --file seeds/grounded_lexicon.json --representation ocelot-seed \
  --aperture '{"section":"graph.nodes","offset":2000,"limit":4}'
```

Use `next` as the next offset and pass `expected` with the previous revision.
`dev_file` accepts the same aperture object with `action=inspect`. For a large
historical snapshot, combine `--receipt POINT --phase observed` with `--aperture`.
The ledger archives content-addressed 256 KiB chunks and a verified index.
An omitted row has an index and byte count; use SDK `read` for raw slices.
Pages contain at most 256 entries and 8 MiB of source spans. One decoded
section entry or metadata value must fit an 8 MiB compact JSON window. An
oversized individual value needs partitioning. This is structural paging,
not arbitrary subdivision of a single JSON scalar. A batch uses original
coordinates; split overlapping operations. Unchanged spans are copied verbatim.
Large previews list operations and revision hashes instead of full diffs.
Use immutable input streams. Opening a view scans the source, and each CLI
invocation rebuilds the index. Reuse an open SDK view for repeated reads.
Full validation, publication and backup remain linear in source bytes and
require temporary disk space. Concurrent external replacements still have
the filesystem race described in the governed editing guide.

Ozagia detects `.ocgraph` and `.ocseed`. For existing JSON use
`ozagia-edit --file seeds/review.json --representation ocelot-seed --action capabilities`
or the same `representation` field in `dev_file`. Example edit script:

```json
{"file":"seeds/review.json","representation":"ocelot-seed",
 "ops":[{"op":"set_attrs","id":1,"attrs":{"name":"reviewed"}}]}
```

Preview and apply with the normal review pins. Ordinary JSON retains its
existing adapter. Graph snapshots and seed edits are data operations; they
do not load executable rules into the agent.

## Building the runtime

The standard wheel ships a SHA-256-pinned Wasm profile and uses Wasmtime.
Build the revision in `src/ozagia/integrations/ozma/ocelot.py` from Ocelot's
`runners/ozma` with `cargo build --locked --release --target wasm32-unknown-unknown`.
Run `python scripts/package_ocelot.py INPUT.wasm OUTPUT.wasm` to retain only
the four required exports, review the printed digest and update the pin.
Paths and toolchain versions can affect build bytes. Run `python scripts/qualify_ocelot.py`
against an installed wheel for the offline retrieval and reassessment fixture.
It measures lookup and returned bytes, excluding indexing and graph projection;
the reasoning output includes provenance while the other arms return keys.

The separate research analogy engine requires a trusted checkout and seeds.
With Rust and maturin available, `python scripts/build_ocelot_native.py OCELOT OUT`
builds a local extension wheel without replacing the checkout binary. Install
it in the interpreter used for research reconciliation.
