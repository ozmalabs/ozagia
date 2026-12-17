# ozagia-daemon-wire

Standalone, pure v1 daemon wire framing and envelope codec. It handles one
newline-delimited UTF-8 JSON frame at a time, caps the complete frame including
newline at 16 MiB, ignores whitespace-only frames, and constructs the Python
daemon's error envelope for malformed JSON and non-object requests. Request
and response operation fields remain opaque JSON objects; no operation schema
is interpreted. The small client reply helper mirrors Python's missing-ID
acceptance and mismatched non-null-ID rejection.

`request_expired` mirrors the server's expired-before-dispatch check for
`tool` and `after`: only a JSON number in `deadline_ms` is considered, and
expiration is strict (`now_ms > deadline_ms`). Booleans, missing fields,
strings, and other operations are not expired. Shared cases in
`fixtures/deadlines.json` are checked by Rust and by
`rust/scripts/validate_daemon_deadline_fixtures.py`, which calls the Python
server's `_expired` predicate with a fixed clock. Integer deadline comparisons
are exact across signed and unsigned 64-bit bounds and above 2^53. Fractional
deadlines preserve Python's floating-point comparison. The JSON envelope also
retains arbitrary-precision integer values in opaque fields.

This v1 wire contract has no cancellation message, cancellation token, or
capability-negotiation exchange. A deadline only lets the server reject work
before dispatch. Once a request may have been dispatched, a client timeout or
connection loss leaves the operation outcome unknown; callers must reconcile
through the owning API before retrying a potentially mutating operation.
Implementations must not describe dropping a connection as cancellation or
retry automatically after an uncertain outcome. Protocol-version negotiation
and server capability reporting belong to the client/server lifecycle layer,
which is outside this codec.

Shared cases in `fixtures/cases.json` are consumed by Rust tests and compared
against `json.loads` plus the envelope rules in the source-tree Python
validator. Python remains the behavior reference.

Intentionally outside this codec: sockets, connection lifecycle, processing
multiple frames, dispatch, deadline execution/cancellation, response fallback sizing,
and production routing. In particular, the Python server's oversized-response
fallback selects different shapes based on dispatched operation results; that
is server/dispatch behavior, not frame encoding. This crate does not claim
transport authority or caller authentication.

Dependencies are pinned to versions already used by the Rust workspace and
the crate targets Rust 1.70. It is not a root-workspace member.
