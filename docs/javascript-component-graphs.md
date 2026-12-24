# JavaScript component graphs

`ozagia.index.js_graph.project(source: bytes)` is an optional offline API for
comparing bounded JavaScript component revisions. It uses the registered TSX
grammar and returns `nodes` and `edges`. It never evaluates the source. Parser
availability, syntax, scope or budget errors make the candidate ineligible.
The existing repo-map tag interface remains separate.

Each syntax node carries an ordered `position`. Child edges retain grammar
fields and ordinal positions. Private identifier occurrences point at their
lexical declaration via `binds_to`. Literal properties, free names and operators
remain part of the graph. The extractor fingerprint and graph schema are root
attributes. Any change to binding or normalization semantics requires a schema
revision and regeneration of comparison evidence. Node IDs are local to one
snapshot. Handle source and graph as equally sensitive: tokens may include
literal data.

The browser pilot consumes the graph using Ocelot's typed descriptor comparison.
A structural match is a review candidate only. No inference here establishes
runtime dispatch, side-effect safety, a site's identity or user consent.

Run `.venv/bin/python -m pytest -q tests/test_js_graph.py tests/test_js_bindings.py tests/test_tag_languages.py`
with the optional Tree-sitter dependencies installed.

## Bundle context

A standalone graph can lose information supplied by an enclosing wrapper.
The bundled-component pilot checks free names at the candidate's original
byte span and keeps the containing bundle digest. `js_strict.strict_projection`
can reconstruct an inherited strict directive for a simple function when an
enclosing program or function body has a real directive prologue. This is a
comparison-only projection. Never feed reconstructed bytes to the browser.

For example, Rollup may drop the `"use strict"` within each component when
placing both under a strict wrapper. Simply erasing that token everywhere
would equate code without strict-mode guarantees. A string inside an ordinary
block, after a non-directive statement or inside a sibling function supplies
no such guarantee. Module inference and non-simple parameters are out of scope.

`js_bundle.discover(source)` returns standalone function-expression invocation
spans in source order. The parser bounds input, syntax depth, candidate count
and work across nested spans. The `source` field can have an added trailing
semicolon for comparison; hash `source_bytes[start:end]` from the original
bundle for byte identity. `js_bindings.free_names` reuses the lexical resolver
on each isolated statement. Names in shorthand destructuring stay public in
this mode. A valid isolated free-name list does not establish the binding in
the enclosing program. Check the surrounding scope at the original byte span.

The first pilot handles two independently authored components in classic
script wrappers. It does not recover arbitrary module factories, hoisted
helpers shared across components, asynchronous chunk activation or dynamic
imports. Never execute source to identify dependencies.

## Aperture input

`aperture_input(source)` annotates the same syntax nodes with grammar field,
ordinal, named flag, start/end byte offsets and resolved declaration node ID.
The original `project(source)` representation remains stable. Offsets refer
to the shorthand-expanded comparison input, not original bundle locations.
Use the discovery span to identify the original containing bytes. The Rust
consumer preserves syntax and lexical links while comparing another view of
ordered effects. Never compare node IDs across graphs. An aperture hit may
justify another conformance run; it carries no authority to execute code.

The aperture is deliberately narrower than the syntax comparison. A comma
sequence may have equivalent observable effects to several statements in a
function body, but the value of the final expression is still relevant if it
is returned. Preserve argument structure and the edge to each captured
binding. Rejection examples include callback reordering, inverted guards,
changed receivers, assignment to a previously constant variable and calls to
an observable global replaced by a built-in operation. The candidate remains
ineligible if the enclosing lexical dependency set changes.
