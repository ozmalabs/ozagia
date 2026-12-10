# OzmaConnect pending task candidate source audit

Date: 2026-12-04  
Repository: `/applications/data/projects/ozmadev/ozmaconnect`  
Observed HEAD: `b47c8d86ccd4768badc9c1acea76c1ffa86edfdf`

This read-only static review compares eight pending legacy Connect candidates
with the currently registered OzmaConnect checkout. It does not execute tests,
establish acceptance, or edit the owner-local migration candidates. All
reviewer decisions and Ozagia intent mappings remain unset; legacy `pending`
is reference-only.

The candidates refer to an older `connect/` application layout. The current
checkout has a root Connect service, root Alembic history through revision
`0016`, a `connect/relay/quic_gateway.py` implementation, and a separate
`relay-daemon/`. Where a path is absent below, that is evidence about the
current checkout layout, not by itself a decision that the requested outcome
is unnecessary.

| Task | Current source evidence | Migration review status |
| --- | --- | --- |
| 293 — Alembic revision 005 for DNS tables | The named `connect/domains/database.py` module and the `domains`, `external_domains`, and `dns_challenges` symbols are absent from current Connect code and root Alembic revisions. Current Alembic files use a zero-padded `0001`–`0016` sequence. | Legacy schema request does not match the current source shape. Owner must decide `obsolete` or define a new schema outcome before mapping. |
| 294 — expanded `/health` response | Current `/health` explicitly returns a minimal liveness response without dependency/topology detail. A separate `/ready` probes the database and relay-control readiness and can return 503. | The current contract deliberately separates liveness and readiness. Decide whether any missing monitoring need remains; do not copy the old R9 response shape without review. |
| 295 — refresh-token endpoint | `connect/auth/router.py` implements `/auth/refresh` and rotates database-backed opaque refresh tokens, revoking a session family on replay. A browser-specific cookie route is also present. | The feature exists under a newer session contract than the legacy JWT-format request. Review as superseded/covered only after confirming the intended user-facing contract. |
| 296 — relay zone registry tests | The old `connect/relay/zones.py` and its `init_zones`, `pick_zone`, and `get_zone_client` symbols are absent. Current relay code is in `connect/relay/quic_gateway.py` and `connect/relay/client.py`; no matching zone-registry test file was found. | The named implementation/test target does not match the current relay architecture. Owner must decide obsolete or reformulate the required current behavior. |
| 297 — environment-variable section in `connect/README.md` | `connect/README.md` is absent. The repository root README documents `OZMACONNECT_DATABASE_URL` and `OZMACONNECT_OPERATOR_IDENTITY`, but a complete current environment-variable inventory was not established by this review. | Documentation may need a relocated root-level scope. Confirm owners and inventory before treating the old path as current. |
| 320 — add `python-dotenv` to Connect test extras | The old `connect/pyproject.toml` and `connect/tests/conftest.py` paths are absent. Current packaging is at the repository root; the reviewed current `connect/` and `tests/` source had no `load_dotenv`/`dotenv` references. | The dependency request appears tied to a removed test setup. Confirm with the Connect owner before classifying it obsolete. |
| 321 — migration-chain test | The current root has Alembic revisions through `0016`; the legacy `connect/tests/test_migrations.py` path is absent. No root `tests/test_migrations.py` was found in the reviewed tree. | The integrity check may still be useful, but its current root-level scope and supported test environment require review. No test was run. |
| 322 — `connect/CHANGELOG.md` | No current `CHANGELOG.md` was found in the registered checkout; the old `connect/` subproject path is absent. | Could be a current root-level documentation task, but release ownership and entry format require review. |

The inspected source paths had no worktree changes at the observed HEAD. This
is a static checkout snapshot only. It does not validate runtime behavior,
test outcomes, current deployment specifications, or whether product owners
still want the legacy outcomes. It does show that old task paths and contracts
must be reconciled before migration; do not import or automatically map these
eight candidates.

## Next review actions

1. Ask the Connect owner which legacy outcomes remain wanted under the current
   root-app and relay-daemon architecture.
2. For surviving requests, record the current destination path, revised
   outcome and acceptance criteria; do not preserve obsolete module names as
   acceptance criteria.
3. Review the `/health` versus `/ready` contract and the current refresh-token
   session contract explicitly.
4. Only after those decisions, create/reuse project-linked Ozagia intents.
