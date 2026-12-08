# Ozagia–Ozma graph-only inference contract v1

The [Ozma SDK graph-only inference contract](https://github.com/ozmalabs/ozma-sdk/blob/main/docs/graph-only-inference.md)
owns the wire semantics, Python validator, JSON schemas, and conformance vectors.
The existing `ozagia.integrations.ozma.inference_contract` import re-exports the
SDK validator. To use it, run `python -m pip install ./python` from an
[Ozma SDK checkout](https://github.com/ozmalabs/ozma-sdk); the SDK is optional
for a standalone Ozagia installation.

Ozagia remains the only workflow state writer. It must revalidate the principal,
grants, revision freshness, deadlines, and approvals against its local canonical
outcomes journal at the point of use. The production `UnavailableShim` remains
fail-closed; SDK contract ownership does not activate live transport.
