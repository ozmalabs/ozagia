# O3 read-only route pilot

This standalone Axum crate exercises read-only transport boundaries. It does
not run inside Ozagia, the root Rust workspace, or the Python console. It is
not a production auth adapter or a complete port of `core/status.py`,
`core/apertures.py`, `core/resources.py` or `core/view.py`.

The host must inject trusted interfaces:

- `Authenticator` validates credentials and returns a typed authentication
  outcome. Raw headers are never treated as identity by the route crate. For
  project reads, the host overrides `authenticate_context` to return that
  outcome and project grants from the same verified identity decision.
- `project_access::ProjectAccess` is the next O3 authorization contract for
  `/api/projects`: the trusted host supplies either explicit visible roles or
  an explicit all-registered grant. System administration authority alone
  grants no project visibility. The route passes the allowed ID set to the
  injected source and refuses unauthorized exact-project requests before any
  source call. Ungranted and unknown IDs receive the same 403. Legacy
  authenticators without the combined context fail closed.
- `ProjectSource` produces the project workspace payload after applying the
  route's visibility filter and exact project/limit query. This source is not
  implemented here. Its `local_writes_enabled` host policy is combined by the
  route with the authenticated caller state to add the Python-compatible
  `local_writes` response field. Python remains the reference for the full
  workspace payload.
- `StatusSource` produces the actual status payload. No production source is
  implemented here; tests use an in-memory fake.
- `ApertureSource` produces the available aperture catalog.
  `FilesystemApertureSource` takes an explicit project root, opens
  `ozagia/apertures` with the `ozagia-fs` no-follow directory boundary, caps
  entry count and total bytes, uses bounded per-file reads, and invokes the
  pure Rust resolver. A missing directory returns validated built-ins;
  malformed, symlinked, oversized or non-UTF-8 inputs fail closed.
- `ResourceSource` produces the host resource snapshot. Host probes, policy
  loading and resource history are not implemented here; tests use a fake.
- `ViewSource` composes the bounded graph reader, aperture loader and pure
  report projection for one validated `ViewRequest`. `ReportViewSource`
  composes `ozagia-fs::read_bytes` and `ozagia-report::build_view` using an
  explicit project root, state root, graph-relative path, byte limit and
  injected aperture catalog. The host still supplies project/state roots and
  trusted authentication; it may construct the catalog source separately.
  `ReportViewSource::for_project_root` derives the state root with the shared
  `ozagia-config::state_dir` rule from a caller-supplied override snapshot; it
  does not inspect process environment.
- `OptionalReadSources` lets the host mount the aperture and resource routes
  together while preserving one shared authentication boundary.
- `router_with_filesystem_view` composes one `FilesystemApertureSource` into
  both `/api/apertures` and `/api/view`, keeping the catalog observed by the
  projection identical to the catalog returned by the read endpoint. The
  caller still supplies trusted authentication, project root and state
  override.

`/api/status`, `/api/apertures` and `/api/resources` still require a system
token or system OIDC principal. The opt-in `/api/view` route admits a signed-in
non-system OIDC principal or a host-authenticated `PublicReadOnly` result, as
the Python view endpoint does. The opt-in `/api/projects` route requires an
`AuthContext` with explicit project visibility; system status alone does not
grant access to project records. Anonymous and signed-out requests receive 401;
wrong methods receive 405 with `Allow: GET, HEAD`. The view query accepts
`aperture` (default `architecture`), `depth` (0–32) and `node`, plus the
host-consumed `token`; repeated, unknown and malformed parameters fail before
the source is called. `/api/status` retains the `top` contract and the other
existing routes retain their empty-query contract. The routes enforce the
Python console query size/count bounds and make HEAD bodyless while retaining
representation length. Response security headers and error envelopes match
the current console source categories.

At these decision boundaries, source success or failure is an observation,
not by itself a verified recipient outcome. The status, aperture catalog or
resource snapshot is the delivered result; contribution to a recipient
outcome is unmeasured. No operation acknowledgement or recipient-side effect
exists here to infer. The alternative remains the existing Python status,
aperture and resource composition, which retains repository knowledge and
production authority; relative migration cost is unmeasured. A source failure
returns `503` and does not claim a usable result. This route pilot does not
change the choice between implementations or establish comparative value.

Twenty-six in-process HTTP and source tests cover auth ordering, per-route caller
outcomes, source call counts, GET/HEAD, view query validation, typed view
failures, a shared Python/Rust projection fixture, missing/oversized graphs,
malformed/non-object JSON, symlink refusal, method refusal and provider
failure. Source tests also cover missing-directory built-in defaults, sorted
TOML override composition, state-root overrides and complete route projection
against the Python oracle. Four unit tests and four route tests cover project
role filtering, system/project grant separation, concealed ungranted IDs,
explicit all-project visibility, source scoping and fail-closed auth. These
tests do not establish parity for Python's
process-level state override selection or complete console output composition;
credential verification, cookies, OIDC sessions, resource host probes, policy
loading/history, real server sockets, CORS/proxy behavior, runtime identity,
production packaging and rollback also remain open. This route is opt-in and
not mounted in the Python console.
The target is declared Rust 1.89 to match the available Axum 0.8 service
scaffold; no Rust 1.70 compatibility is claimed for this optional service
crate.

## Reproduction gate

**Locked build blocked at this snapshot.** The service `Cargo.lock` entry for
`ozagia-report` omits `ozagia-fs` and `ozagia-outcome-journal`, both required
by the [report manifest](../../crates/ozagia-report/Cargo.toml). Cargo needs a
lockfile update before it can run the locked test command below. The counts
above describe earlier runs. Preserve `--locked`; ask the crate owner to
reconcile and review the dependency set before repeating the checks. Check
the transitive path dependencies separately before packaging.

After reconciliation, run from the repository root with cached dependencies. Use Cargo's
default target directory or set `CARGO_TARGET_DIR` to a private writable
build directory. Follow the host's temporary-space policy.

```sh
CARGO_BUILD_JOBS=2 \
cargo test --offline --locked --manifest-path rust/services/ozagia-status-api/Cargo.toml
```

The internal config, filesystem and report dependencies are not published, so
local archive verification supplies command-scoped Cargo patches for those
three workspace crates. This verifies the archive without publishing the
internal dependencies. After unpacking the archive,
run `cargo test --offline --locked` with the same patches to execute its
included route tests.

```sh
repo_root="$(git rev-parse --show-toplevel)"
CARGO_BUILD_JOBS=2 cargo package --offline --locked --allow-dirty \
  --manifest-path rust/services/ozagia-status-api/Cargo.toml \
  --config "patch.crates-io.ozagia-config.path=\"$repo_root/rust/crates/ozagia-config\"" \
  --config "patch.crates-io.ozagia-fs.path=\"$repo_root/rust/crates/ozagia-fs\"" \
  --config "patch.crates-io.ozagia-report.path=\"$repo_root/rust/crates/ozagia-report\""
```
