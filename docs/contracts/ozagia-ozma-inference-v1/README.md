# Ozagia–Ozma graph-only inference contract v1

This is a transport-independent proposal for a shared request/result shape.
It is not an upstream-agreed protocol and does not establish Ozma conformance.
The production `UnavailableShim` remains fail-closed.

The request carries one opaque principal reference, an exact
project/intent/revision scope, a digest-bound graph-view payload, an explicit
snapshot time and maximum age, task text, and an absolute deadline. Its only
capability is `graph.read`. Limits require
zero model calls and zero spend. The result is a textual proposal with
evidence references correlated to both the request and view digests; it grants
no authority and cannot mutate workflow state. Authentication of that principal,
grants, revision freshness, deadlines, and approvals must be revalidated by the local
canonical outcomes journal before use. Ozagia remains the only workflow state
writer.

`request.schema.json` and `result.schema.json` are JSON Schema 2020-12
descriptions. Python's dependency-free validator is in
`src/ozagia/integrations/ozma/inference_contract.py`. The shared
`conformance-vectors.json` file contains success, denial, partial, unavailable,
identical replay, conflicting ID reuse, and invalid model-budget vectors.
Run `tests/test_ozma_inference_contract.py` to check the vectors.

Before live transport, Ozma maintainers must review and agree to the schema,
identity binding, data retention, error semantics, replay behavior, and
independent conformance execution. Model-backed or hybrid fulfillment is not
part of v1.
