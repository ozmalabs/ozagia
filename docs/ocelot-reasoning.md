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
explicit integer upper bounds with identical units; differing units yield
`unknown`. Prose extraction and arbitrary contract interpretation are outside
this profile. Explicit requests require explicit resubmission after changes.
OzmaDelta retains the supplied graph, observations, finding points and causal
parents in checkout-specific SQLite state. Avoid putting secrets in requests.
`superseded` lists transitions for that assessment. Unchanged findings keep
their points; a historical point preserves its original inputs and result.

## Packaging and qualification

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
