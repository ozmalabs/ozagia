# Federated repository graphs

Status: base delivery implemented, verified 2026-11-24; first version-aware
dependency-link slice added 2026-11-25; stable declared member ids added
2026-11-25; repository-level relationship, family and contract-first API
reference reports added 2026-11-27 with targeted test verification (see
[`2026-11-27_repo_relationships.md`](2026-11-27_repo_relationships.md)).
Bounded discovery, explicit members, qualified identities,
snapshot provenance, read-only status, search and node/edge inspection are in
`core/federation.py`, `tests/test_federation.py`,
`tests/test_federation_surface.py` and
[`docs/federation.md`](../federation.md); declared cross-repository links and
checks are in `core/cross_repo.py` and
[`docs/cross-repo-checks.md`](../cross-repo-checks.md). Declared package
dependencies are matched across members by `core/dependency_links.py` and
reported under `dependency_links`, with fixture tests in
`tests/test_dependency_links.py`. Manifest members may carry a bounded `id`
that becomes the qualified-key prefix for status, search, node, links, check
and dependency links; unannotated members and explicit roots keep derived
identities. Invalid, reserved, duplicate and colliding ids are member errors,
and a declared id survives a checkout path move. The remaining follow-on work
in the last section—precise SCIP identities, incremental member caching, and
organization manifests/access control—is not implemented.

## Objective

Make cross-repository context easy on a machine with multiple checkouts, while retaining the existing single-repository experience. A federation is optional and read-only: discover nearby indexed sibling checkouts automatically, allow explicit membership, and query their existing snapshots as a virtual supergraph. Never silently index, execute project code, or write to another checkout.

## Research and design

Repository-local keys and integer IDs collide between snapshots. Qualify each node with a checkout identity, preserve its original key and provenance, and keep each snapshot and its freshness independent. Do not infer precise cross-repository edges from matching names. Sourcegraph's [cross-repository indexing documentation](https://sourcegraph.com/docs/code-navigation/writing-an-indexer) describes the importance of symbol identity and matching versions; [SCIP](https://github.com/scip-code/scip) provides an interchange model for precise symbol information. Automatic discovery must be bounded, nonrecursive, deterministic, and limited to indexed immediate siblings; explicit roots allow other layouts. Disclose membership and stale, missing or invalid snapshots. Repositories can contain sensitive information: discovery does not grant permission to write, and results must carry their source root.

## Delivery

1. Implement a standard-library federation core for bounded discovery and explicit members, independent snapshot loading, qualified identities and read-only status, search and node/edge inspection. Preserve errors and avoid executing adapters or mutating members.
2. Expose the capability through CLI and MCP, without altering single-repo graph mutation semantics. Document discovery boundaries, configuration, freshness, collision and access limitations.
3. Add focused tests for collisions, sibling discovery, explicit members, missing/stale graphs, edge provenance and no cross-repository writes. Run targeted checks and the repository suite, review both branches, and merge the work.

## Follow-on work

Version-aware cross-repository relationships are partly delivered: declared
Python, Rust, Node and Go dependencies are matched by package name and compared
against a provider's declared version, and resolved package rows are rolled up
into repository-level edges with declared family/lineage/integration
relationships. Declared stable member ids are also delivered: a manifest member
may declare a bounded identity that keys qualified names and stored links,
independent of its current checkout path. Precise SCIP identities,
manifest/lock resolution beyond direct declarations, dynamic-bridge discovery,
incremental member caching and organization-wide manifests/access control
remain. The
implementation supports manually declared provenance-bearing links and declared
dependency links, but does not infer semantic relationships from federated
search.

## Keep search metadata aligned with ranked hits

At `05f8522`, the nonempty search in
[federation.py](../../src/ozagia/core/federation.py) enumerates members before
scanning and again for the returned metadata. Build hits and public metadata from
the same captured member set. Test replacing one member snapshot between those
operations. Return a consistent revision or an explicit stale result.

The current path accumulates and sorts all hits before slicing. Evaluate a bounded
top-k after family scoring while counting all matches. Preserve tie ordering,
total count, empty queries, inaccessible members and zero limits. Compare exact
results with the existing implementation at 1, 10 and 50 synthetic members. Track
member reads, bytes parsed, peak memory and p95 latency.

### Local baseline on 2026-12-12

A synthetic Python 3.13.12 run at `05f8522` used ten explicit members including
the anchor. Each version-2 snapshot contained one Repo and 1,000 File nodes
named `widget1.py` through `widget1000.py`, with no edges. Search for
`widget` with family ranking off. Wrap `_read_snapshot` with a counting spy
and start a fresh `tracemalloc` trace immediately before each search.

| Requested hits | Total matches | Snapshot reads | Peak traced MiB |
| ---: | ---: | ---: | ---: |
| 1 | 10,000 | 20 | 19.3 |
| 20 | 10,000 | 20 | 19.1 |
| 10,000 | 10,000 | 20 | 19.3 |

Two local runs gave the same rounded values. The limit curtails returned
rows while leaving the full scan and intermediate hit list in place. First
target ten snapshot reads with identical results. Then measure the additional
savings from bounded ranking independently. These figures cover traced
Python allocations on this fixture only.
