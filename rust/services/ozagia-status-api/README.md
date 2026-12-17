# O3 `/api/status` route pilot

This standalone Axum crate exercises the transport boundary for the first
read-only O3 route. It does not run inside Ozagia, the root Rust workspace, or
the Python console. It is not a production auth adapter or a port of
`core/status.py`.

The host must inject two trusted interfaces:

- `Authenticator` validates credentials and returns a typed authentication
  outcome. Raw headers are never treated as identity by the route crate.
- `StatusSource` produces the actual status payload. No production source is
  implemented here; tests use an in-memory fake.

The route requires a system token or system OIDC principal before any status
source call. Anonymous requests receive 401, non-system OIDC receives 403, and
wrong methods receive 405 with `Allow: GET, HEAD`. GET and HEAD share the
`top` query contract (default 10, range 0–50, no unknown or repeated
parameters), including the Python console query size/count bounds. HEAD
suppresses the body while retaining the representation length. Response
security headers and error envelopes match the current console source.

At this decision boundary, the recipient outcome is the injected status
source's success or failure. Its contribution is the read-only status payload;
there is no operation acknowledgement or recipient-side effect to infer.
The alternative remains the existing Python status composition, which retains
repository knowledge and production authority. A source failure returns
`503` and does not claim a usable status. This route pilot does not change that
choice or compare migration cost for the Python composition.

Seven in-process HTTP tests cover auth ordering, provider call counts,
GET/HEAD, query boundaries, method refusal and provider failure. These tests
do not establish parity for the Python status composition, credential
verification, cookies, OIDC sessions, real server sockets, CORS/proxy
behavior, runtime identity, packaging, or rollback. The target is declared
Rust 1.89 to match the available Axum 0.8 service scaffold; no Rust 1.70
compatibility is claimed for this optional service crate.

```sh
TMPDIR=/tmp \
CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target \
CARGO_BUILD_JOBS=2 \
cargo test --offline --locked --manifest-path rust/services/ozagia-status-api/Cargo.toml
```
