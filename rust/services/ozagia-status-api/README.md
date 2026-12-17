# O3 read-only route pilot

This standalone Axum crate exercises read-only transport boundaries. It does
not run inside Ozagia, the root Rust workspace, or the Python console. It is
not a production auth adapter or a port of `core/status.py` or
`core/apertures.py`.

The host must inject trusted interfaces:

- `Authenticator` validates credentials and returns a typed authentication
  outcome. Raw headers are never treated as identity by the route crate.
- `StatusSource` produces the actual status payload. No production source is
  implemented here; tests use an in-memory fake.
- `ApertureSource` produces the available aperture catalog. No repository
  filesystem source is implemented here; tests use an in-memory fake.

Both routes require a system token or system OIDC principal before calling
their source. Anonymous requests receive 401, non-system OIDC receives 403,
and wrong methods receive 405 with `Allow: GET, HEAD`. `/api/status` retains the
`top` query contract (default 10, range 0–50); `/api/apertures` accepts no
parameters except the host-consumed `token`. Both reject repeated and unknown
parameters, enforce the Python console query size/count bounds, and make HEAD
bodyless while retaining representation length. Response security headers and
error envelopes match the current console source.

At these decision boundaries, source success or failure is an observation,
not by itself a verified recipient outcome. The status or aperture catalog is
the delivered result; contribution to a recipient outcome is unmeasured. No
operation acknowledgement or recipient-side effect exists here to infer. The
alternative remains the existing Python status and aperture composition,
which retains repository knowledge and production authority; relative
migration cost is unmeasured. A source failure returns `503` and does not
claim a usable result. This route pilot does not change the choice between
implementations or establish comparative value.

Seven in-process HTTP tests cover auth ordering, provider call counts,
GET/HEAD, query boundaries, method refusal and provider failure. The aperture
route tests cover the same transport boundaries with its empty-query contract.
These tests do not establish parity for the Python status composition,
credential verification, cookies, OIDC sessions, aperture definition parsing
or discovery, real server sockets, CORS/proxy behavior, runtime identity,
packaging, or rollback. The target is declared Rust 1.89 to match the available
Axum 0.8 service scaffold; no Rust 1.70 compatibility is claimed for this
optional service crate.

```sh
TMPDIR=/tmp \
CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target \
CARGO_BUILD_JOBS=2 \
cargo test --offline --locked --manifest-path rust/services/ozagia-status-api/Cargo.toml
```
