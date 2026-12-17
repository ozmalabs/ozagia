# Bootstrap continuation: B1 parity and read-only pilot gates

2026-12-17 · `ozagia-bootstrap-01` · audit after MR1 inquiry checkpoint.

## B0/B1 current evidence

The explicit local manifest `.ozagia/portfolio.json` remains the read-only B1 input. The Python importer captures declared member plans and source revision/dirty digests; missing plan rows, unknown prerequisites, stale/missing CI and ambiguous task identities remain non-actionable. A current export was written only to a private temporary JSON file and consumed byte-for-byte by Python and the existing unified Rust client.

Exact command:

```sh
.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > "$TMPDIR/ozagia-bootstrap-parity.json"
```

A local assertion script selected the first declared cross-project `impacts` edge and compared Python `portfolio.brief`/`portfolio.impact` to `rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief|impact`, with that same exported JSON on stdin. Both carried snapshot `c0346b4eea009418b3ee611c94693403122afd6b5a7f4c203578dd805ee30c6e`; SDK task `ozma-sdk-coherence:interface-intent:T2` brief owner was `Ozagia + SDK` with blockers I1/T0; impact found the same six consumers in both clients (SDK T3/T4/IQ, Ozagia I5/O2/O4). No owner, blocker, matched task, consumer or snapshot mismatch.

The Rust portfolio client enforces a 16 MiB input bound. B1 real-plan omissions are documented in `docs/plans/2026-12-17_ozma_bootstrap.md`; this smoke does not upgrade incomplete source plans, unknown CI, or unresolved/ambiguous rows into verified work.

A separate current read-only `portfolio impact T2` query over the declared manifest returned six consumers: SDK T3/T4/IQ and Ozagia I5/O2/O4. T2 was blocked by T0/I1; readiness and CI remained unknown/unverified as appropriate. A repeat graph export did not retain the first snapshot digest: the authorized `ozagia` checkout's dirty-tree and plan-content digests changed between reads. No sibling file was inspected beyond the manifest-declared plan or edited; treat exports as individually pinned snapshots, not a stable cross-read proof. No graph code or manifest change was warranted.

## Source-revision readiness fence

A B1 review found that readiness was computed from task status and CI alone: stale declared member revisions or dirty checkouts could still yield `unblocked_unknown`. The Python graph now emits `source_revision_state` per task (`current`, `dirty`, `stale`, `unavailable`, or `unpinned`) and only permits readiness eligibility when the declared source pin matches a clean observed checkout. Known dependency blockers remain `blocked`; unblocked tasks from non-current sources remain `unknown`. The Rust queue reducer excludes explicit non-current source tasks from candidates and verified-done; it routes them to unknown while preserving blocked rows. Older input snapshots that omit the field retain the prior projection behavior; the Python graph now always includes it.

Regression result: 17 passed across `tests/test_portfolio.py` and `tests/test_route_request.py`; Ruff passed on the portfolio implementation and those callers. Rust portfolio-queue tests: 3 passed. Unified Rust portfolio-client tests: 2 passed. `cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check` passed.

Current authorized local graph → Rust queue smoke (output redirected under `$TMPDIR`): six members, seven plans, 104 tasks; 64 tasks from dirty sources and 40 from stale pins; all 104 CI receipts unknown; readiness 84 blocked and 20 unknown. Rust queue: zero candidates, 20 unknown, 84 blocked, zero verified-done, zero ambiguous. Rust T2 brief on the same export retained owner `Ozagia + SDK`, blockers I1/T0, and the stale source state. Snapshot digest is per export because active authorized checkouts may change between reads. No sibling checkout, manifest, task journal, or production graph was edited; no worker admission or dispatch occurred.

Exact focused commands:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_route_request.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py tests/test_route_request.py
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > "$TMPDIR/ozagia-current-freshness.json"
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < "$TMPDIR/ozagia-current-freshness.json" > "$TMPDIR/ozagia-current-queue.json"
```

The Rust queue now fails closed for snapshots missing `source_revision_state`: absent pins are treated as unpinned, not current. The queue crate fixture sets `current` explicitly for positive cases and covers absent and `unpinned` rows; the unified-client fixture supplies current pins explicitly. Rebuilt offline CLI smoke against the current authorized export remained zero candidates, 20 unknown, 84 blocked and zero verified-done.

Additional verification:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
cargo build --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Queue: 4 passed; unified client: 2 passed; both format checks and offline build passed. A member with any declared-plan omission is now propagated as `source_revision_state=partial` on its parsed tasks, preventing a parseable sibling plan from appearing readiness-eligible when another declared plan is missing or unreadable. The Python regression uses one valid plan and one missing sibling plan and verifies the member remains partial and its parsed task is unknown. Rust queue regression also routes explicit `partial` source state to unknown, never candidates or verified-done.

Partial-source verification: `tests/test_portfolio.py` → 13 passed; scoped Ruff passed; Rust queue → 4 passed; queue `cargo fmt -- --check` passed. Rebuilt authorized local graph still has six members, no partial members in this particular export, 104 tasks (64 dirty source / 40 stale source); Rust queue remains 0 candidates, 20 unknown, 84 blocked, 0 verified-done.

CI evidence is now also bound to the task member's currently observed Git HEAD, not only internally consistent receipt fields. A fresh receipt whose `revision` matches its own `observed_revision` but differs from the live member HEAD is projected as stale; it cannot certify a task. Regression covers that case while preserving the independent stale timestamp, failed CI, duplicate receipt, and positive current-revision cases.

The Rust unified CLI already carried arbitrary task fields via its flattened DTO, so it preserves `source_revision_state` without modifying graph bytes or adding another schema field. CLI regression confirms `current` on brief and impact, and `dirty`, `stale`, and `partial` are preserved in both output task rows. `cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check` passed; client CLI tests: 3 passed; Rust portfolio-view tests: 8 passed.

Focused verification: `tests/test_portfolio.py tests/test_route_request.py` → 18 passed; scoped Ruff passed. Current authorized graph: 104 tasks, 64 dirty-source and 40 stale-pin; no CI receipts, so 104 CI unknown; readiness 84 blocked, 20 unknown. No manifest, checkout, or CI record was edited. B2/B4/B3/B5 gates remain open.

## Current actual-plan Python/Rust SDK parity

One current export from `.ozagia/portfolio.json` was written to `$TMPDIR/ozagia-parity-final.json` and the exact same JSON bytes fed to `portfolio.brief`, `portfolio.impact`, and the Rust unified client's `brief` and `impact` commands. For `ozma-sdk-coherence:interface-intent:T2`, both report snapshot `c070c7c7410c2f4d85e1cb346ce0a69db7380823df00eaf0ca4d1de2fcc1e079`, owner `Ozagia + SDK`, blockers I1/T0, readiness `blocked`, and source pin state `stale`. Both `impact T2` match T2/T3 and return the same six consumers: SDK T3/T4/IQ and Ozagia I5/O2/O4. The first attempt used separate Python CLI imports and produced a different digest than the captured Rust input because sources changed between reads; it was discarded as parity evidence. Parity passes only when both clients consume the same pinned export.

## Rust queue provenance output

The Rust queue projection now retains `source_revision_state` in each serialized `QueueTask`. Missing source state is emitted as `unpinned`; explicit current, dirty, stale, and partial values are preserved. Tests assert dirty/stale/partial/missing states remain unknown and non-candidate/non-verified, and current candidates report `current`.

Verification: queue formatting check passed; queue crate 4 tests passed; unified client 3 tests passed; offline client build passed. Rebuilt actual-plan graph→Rust queue smoke: 104 tasks, zero candidates, 20 unknown (14 dirty, six stale), 84 blocked, zero verified-done. No graph, checkout, or task journal writes.

## Dependency blockers inherit prerequisite provenance

Python dependency blockers now require a prerequisite to be explicitly `verified_done`, which entails a current source pin and passing current-revision CI. A regression gives a done prerequisite fresh CI matched to the observed Git HEAD but no declared member pin; its CI remains passed, its source is `unpinned`, and its dependent remains blocked. This prevents passing CI from an unpinned prerequisite from unblocking consumer work.

Verification: portfolio plus route-request tests → 19 passed; scoped Ruff passed; Rust queue tests → 4 passed; Rust unified CLI tests → 3 passed; offline client build passed. Current actual-plan export and Rust queue agree on 64 dirty-source, 40 stale-source tasks and return 0 candidates, 20 unknown, 84 blocked, 0 verified-done. The Rust queue consumes the authorized graph's computed blockers/readiness; it is not an independent validator of raw CI/source provenance.

## B2 admission source-pin compatibility

The Rust admission fixture now supplies `source_revision_state=current` explicitly for positive claims. A new offline regression mutates the same qualified task to `dirty`, `stale`, `unpinned`, `partial`, and absent state; each is rejected as `TaskNotCandidate` before `ClaimJournal` receives an event. This proves adapter validation consumes the queue's fail-closed source gate. It does not make the admission proposal or `ClaimJournal` itself production authority.

Verification: queue fmt check; admission fmt; client fmt check; `cargo test --locked --offline` for portfolio-admission (10 passed), portfolio-queue (4 passed), portfolio-client (3 passed); Python portfolio and route-request tests (19 passed); scoped Ruff passed. No append/dispatch beyond the in-memory test journal.

## Admission binds the graph's source revision vector

Rust admission now parses `source_vector` from the exact artifact-digest-pinned graph. Every member must have a non-empty declared revision equal to its observed HEAD, and the resulting project→revision map must equal the host-provided current revision map before approval validation can construct a claim. Missing vector data fails B1 graph/queue parsing; tampered or mismatched declared/observed revisions fail with `SourceRevisionsChanged`. In every refusal case, tests assert no `ClaimJournal` event.

Verification: admission format check passed; portfolio-admission 11 passed, portfolio-queue 4 passed, portfolio-client 3 passed; Python portfolio plus route-request 19 passed; scoped Ruff passed. This binds the proposal to the exact graph and source commits but does not replace the B2 host journal implementation or production authority. Clean source pins do not attest content beyond the captured graph snapshot; source dirty state remains independently non-actionable through queue readiness.

## Explicit failed CI cannot enter Rust admission candidates

Rust portfolio-queue now excludes an explicitly `failed` CI task from both supported candidate readiness states (`unknown` and `unblocked_unknown`). It normalizes non-blocked failed-CI rows to `unknown` in the serialized projection, retaining them for visibility without presenting them as claimable. This also closes inconsistent snapshots that pair failed CI with `unblocked_unknown`; Rust admission consumes the queue candidate set and returns `TaskNotCandidate` before journal event construction. Unknown or stale CI retain the separate preview behavior; this change does not assert CI verification.

Regression coverage: an open task with explicit failed CI and contradictory `unblocked_unknown` is projected to unknown and absent from candidates; admission refusal asserts no journal event. Verification after final edits: queue tests 4 passed; admission 12 passed; client tests 3 passed; portfolio/route Python tests 19 passed; scoped Ruff passed. Current authorized graph→Rust queue smoke: 104 tasks, 0 failed CI receipts, 0 candidates, 20 unknown, 84 blocked, 0 verified-done. Thus the live snapshot demonstrates no regression in current counts, while the synthetic failed-CI fixture exercises the new branch. No graph/member/manifest or journal writes.

Exact commands:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_route_request.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py tests/test_route_request.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-failed-ci-gate-smoke.json
cargo build --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-failed-ci-gate-smoke.json > /tmp/ozagia-failed-ci-gate-queue.json
```

## Admission source vector must exactly cover queue scope

A second admission audit found that revision-map equality alone allowed a graph source vector to omit a queue member (with a correspondingly incomplete host-current map) or add an extra source revision outside the queue scope. Admission now requires the set of source-vector IDs to equal the queue's validated member scope and checks the vector length against the map size, so duplicate IDs also refuse. Any mismatch returns `SourceRevisionsChanged` before claim/event construction.

Regressions cover omitted and self-consistent extra vector entries and assert no journal event. Verification: portfolio-admission 13 passed; portfolio-queue 4 passed; portfolio-client 3 passed; all relevant Rust formatting checks passed; Python portfolio/route tests 19 passed; scoped Ruff passed. Read-only actual `.ozagia/portfolio.json` graph → Rust queue smoke confirmed six source-vector IDs equal six queue members; 104 tasks, 0 candidates, 20 unknown, 84 blocked, 0 verified-done.

Exact commands:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_route_request.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py tests/test_route_request.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-source-scope-smoke.json
cargo build --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-source-scope-smoke.json > /tmp/ozagia-source-scope-queue.json
```

## Blank source revision pins refuse admission

Admission now rejects whitespace-only declared and observed revision strings rather than treating non-empty raw strings as valid pins. Regressions mutate the exact pinned graph to blank declared (`"  "`) and observed (`"\\t"`) values and verify `SourceRevisionsChanged` with no journal claim/event. Existing source-vector mismatch, missing-vector, exact-scope, failed-CI, and clean positive admission cases remain in the same crate tests.

Verification after final edits: portfolio-admission 13 passed; portfolio-queue 4 passed; portfolio-client 3 passed; admission rustfmt check passed.

```sh
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
```

## Graph cycles are dependency cycles only

The Python portfolio graph's cycle detector previously traversed every resolved edge, including `impacts` relationships, while critical-path ordering only uses `depends_on`. It now detects cycles only among dependency edges. Added a regression with reciprocal declared impact links and no task dependencies; graph cycles remain empty and the critical path remains complete with a one-task path. Existing dependency-cycle regression continues to assert the dependency cycle is detected.

Verification: Python portfolio and CLI tests 55 passed; scoped Ruff passed; Rust portfolio-view tests 8 passed; Rust client CLI tests 3 passed. On one authorized `.ozagia/portfolio.json` export, Python `critical_path` and Rust client `critical-path` returned identical outputs for the same snapshot (13-task partial path, zero cycles, unresolved prerequisites retained). No source plan, manifest, or sibling checkout was modified.

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py tests/test_cli.py
cargo test --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-cycle-parity.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-cycle-parity.json > /tmp/ozagia-cycle-rust.json
```

## B1 full-client parity on one graph export

One export of the authorized `.ozagia/portfolio.json` manifest was captured at `/tmp/ozagia-b1-shared-parity.json`. Python `portfolio.brief`/`portfolio.impact` were then called on that parsed graph object; Rust `brief`, `impact`, `critical-path`, and `queue` consumed the captured bytes. The Python CLI's standalone brief/impact commands re-export the live graph on each call and therefore are not used as same-snapshot parity evidence while authorized worktrees are changing.

For `ozma-sdk-coherence:interface-intent:T2`, both briefs agree on qualified task ID, owner `Ozagia + SDK`, blockers I1/T0, local consumer set, and `source_revision_state=stale`. Both impact clients match T2 and return the same six consumers: SDK T3/T4/IQ and Ozagia I5/O2/O4. Python and Rust critical-path JSON match exactly on this snapshot: 13-task partial path with unresolved dependencies. Rust queue scope equals the six source-vector IDs; counts are 0 candidates, 84 blocked, 20 unknown, 0 verified-done, 0 ambiguous. Snapshot digest: `fcf05f96c73633790bbf56c63594eaf0f007704c43d1384a99cc9edc445fe1ab`.

Commands:

```sh
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-b1-shared-parity.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-b1-shared-parity.json > /tmp/ozagia-rust-brief.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-b1-shared-parity.json > /tmp/ozagia-rust-impact.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-b1-shared-parity.json > /tmp/ozagia-rust-critical.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-b1-shared-parity.json > /tmp/ozagia-rust-queue.json
.venv/bin/python - <<'PY'
import json
from ozagia.core import portfolio
graph = json.load(open('/tmp/ozagia-b1-shared-parity.json'))
json.dump(portfolio.brief(graph, 'ozma-sdk-coherence:interface-intent:T2'), open('/tmp/ozagia-python-brief-same.json', 'w'))
json.dump(portfolio.impact(graph, 'ozma-sdk-coherence:interface-intent:T2'), open('/tmp/ozagia-python-impact-same.json', 'w'))
PY
```

## B2 external claim harness compatibility gate

Re-ran the disposable claim-check harness read-only with `TMPDIR=/tmp` against its current sibling journal and this branch's current queue crate:

```sh
TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
```

All six harness tests fail before exercising journal transitions because `tests/claims.rs::approved` finds no queue candidate and returns `None`; fixtures' synthetic graph rows omit `source_revision_state`, which this branch's queue deliberately treats as `unpinned` and non-candidate. The harness currently depends on portfolio-queue and has no admission-crate binding. The journal's direct `FileJournal::append(Event::QualifiedClaim, decision_time)` API and adapter event shape exist in the separate hardening checkout, but that crate is explicitly disposable and absent from this branch's workspace. No external harness or sibling source was changed; no local path dependency or duplicate writer was added. This is a cross-branch fixture compatibility blocker, not a passing B2 integration result and not production authority.

## Preserved B4 offline canary rerun

Correcting the earlier checkout-local observation that `tests/test_harness_native.py` did not contain the joined canary: the preserved `/tmp/opencode/ozagia-bootstrap-b4` worktree does contain it at commit `c342d4241af1834c869ed858c22678ca9deb50c0` and has its own venv. Ran its B4 lost-edit-reply replay test, route-request boundary test, and joined MR1 CLI canary against this branch's `rust/noncore/route-policy/Cargo.toml`; all 3 passed in 17.10s. The fixture uses a loopback scripted provider, disposable Git repo, local isolated route-policy build, and no external model calls or sibling writes. This verifies the preserved integration canary on its recorded candidate source; it does not mean the test source is merged into this checkout or establish production authority.

Exact command:

```sh
cd /tmp/opencode/ozagia-bootstrap-b4
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply tests/test_harness_native.py::test_bootstrap_b4_route_request_boundary tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

## MR1 route preview requires current source pin

The Rust portfolio route preview previously accepted known-status tasks without checking their B1 `source_revision_state`; stale or dirty source work could therefore receive a routing candidate preview despite B1 queue/admission rejecting it. MR1 now requires an explicit `source_revision_state=current`, refuses missing, dirty, stale, unavailable, unpinned and partial states, and includes the accepted state in its report so callers retain provenance. This changes preview eligibility only; route selection remains non-dispatching and caller-approved. CI unknown remains distinct from source freshness.

Regression covers all five explicit non-current states plus missing source state; the positive synthetic fixture is explicitly current and asserts report provenance. Verification after final code edit: route-policy tests 19 passed across five suites; Rust fmt check passed; route-request/evidence tests 8 passed; scoped Ruff passed; preserved B4 lost-reply, route-request boundary, and MR1 CLI canary 3 passed against this crate.

```sh
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py
.venv/bin/ruff check src/ozagia/eval/route_request.py tests/test_route_request.py
cd /tmp/opencode/ozagia-bootstrap-b4
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply tests/test_harness_native.py::test_bootstrap_b4_route_request_boundary tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

## Python/Rust MR1 source provenance parity

The Python `build_portfolio_preview` request builder now also requires `source_revision_state=current`, so it refuses before emitting the Rust preview envelope when a task has missing, dirty, stale, unavailable, unpinned or partial provenance. The Rust preview enforces the same rule and includes the current state in its report. Positive Python and Rust fixtures now state `current` explicitly. Python regressions exercise each non-current state and absence; Rust regressions exercise the same states. This keeps source freshness separate from CI: CI-unknown tasks may be previewed only when their source pin is current, and neither preview implies verification or dispatch permission.

Verification after final edits: Python route-request/evidence tests 8 passed; scoped Ruff passed; Rust route-policy tests 19 passed across five suites; Rust fmt check passed; preserved B4 replay/boundary/MR1 canary tests 3 passed using the isolated B4 worktree and this crate's manifest. Current authorized `.ozagia/portfolio.json` export reports 104 tasks: 64 dirty, 40 stale, zero current/nonblocked tasks. No real task can currently enter this preview path; no source tree, graph, or journal was changed by the smoke.

Exact commands:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py
.venv/bin/ruff check src/ozagia/eval/route_request.py tests/test_route_request.py
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-mr1-source-gate.json
cd /tmp/opencode/ozagia-bootstrap-b4
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply tests/test_harness_native.py::test_bootstrap_b4_route_request_boundary tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

## MR1 inquiry preview from the B4 replay

Reran the preserved B4 lost-edit-reply case and its MR1 canary with fresh artifacts under `/tmp/ozagia-b4-outcome-review.oyk0XY` on candidate worktree commit `c342d4241af1834c869ed858c22678ca9deb50c0`; 2 passed in 16.87s. The B4 replay reports one accepted reviewed attempt (`resumed:review-2`) from the scripted loopback. Its route assessment reports 1/1 accepted artifact, a lower bound of 0.2699, predicted acceptance 0.6667, and unknown cost/delivery. The independent verifier passed on final workspace `a1dd80fcd53b03d5ec108737f4427783b69be1d9437d99d2d827ec8a632ae059`, pinned to verifier SHA-256 `271f3d5fbfcc3660008a76fefbcc29d4b6d365e2c8ade65634347155ecf8c598`. The pre-repair verifier failed on the candidate workspace. These are fixture-level artifact and test observations, not a measured recipient outcome or general model reliability.

I constructed an offline `ozagia.portfolio-route-preview.v1` envelope from that replay, with explicit synthetic inquiry cases and `source_revision_state=current`; alternative costs remained null because the fixture has no comparable recipient-level cost evidence. Running `ozagia-route-policy --portfolio-preview` returned `status=common_action`, common action `reuse-independent-verifier-result`, `model_assistance_candidate_allowed=false`, recipient `unverified`, contribution `not_established_by_preview`, route `selected=null`, and retained route prediction/evidence separately. All assertions passed. This illustrates Graphic Equalisation through an observable recipient outcome and unpriced alternatives without converting the accepted review into proof of contribution or a reason to call a model.

Artifacts are local temporary fixtures and are not a qualified or authorized Ozma task. No live provider was called, no source checkout or journal was written, and no production graph or route was changed.

```sh
cd /tmp/opencode/ozagia-bootstrap-b4
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply tests/test_harness_native.py::test_bootstrap_b4_mr1_cli --basetemp /tmp/ozagia-b4-outcome-review.oyk0XY/cases
cargo run --locked --offline --quiet --manifest-path rust/noncore/route-policy/Cargo.toml -- --portfolio-preview < /tmp/ozagia-b4-inquiry-preview.json > /tmp/ozagia-b4-inquiry-report.json
```

## Rust critical path marks dangling dependencies partial

The Rust critical-path reducer previously skipped a `depends_on` edge whose source or target was missing from the supplied task array, without recording unresolved evidence. A malformed/incomplete graph could therefore receive `state=complete`. The reducer now marks an unresolved edge or one with a dangling endpoint as unresolved and produces a partial path; only edges with both endpoints present enter topological ordering. A focused regression supplies a declared `depends_on` edge to a missing task and asserts partial state despite an empty task-level `unknown_dependencies` list.

Verification: portfolio-view tests 9 passed; portfolio-client CLI tests 3 passed; Rust format checks passed. Python portfolio + CLI tests 55 passed and scoped Ruff passed before the final Rust-only simplification. On one authorized export, Python and Rust critical-path projections matched exactly: 13-task partial path, unresolved dependencies true; snapshot `f6aca3db9f7bc81669036eef4b04e4c0ca21e2aba880ed939d98f8720f05ce6b`. No portfolio or member checkout writes.

```sh
cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py tests/test_cli.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-dangling-dep-parity.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-dangling-dep-parity.json > /tmp/ozagia-dangling-dep-rust.json
```

## Rust briefs refuse ambiguous consumer identities

A Rust `brief` previously rejected a duplicate selected task ID but could still serialize duplicate consumer rows when the selected task was unique. It now refuses that brief if its same-project/same-plan consumer list contains duplicate IDs. A regression supplies one uniquely selected SDK task and a duplicated dependent ID; it asserts `brief consumers contain ambiguous task ID`. This makes brief behavior consistent with impact traversal and avoids exposing order-dependent duplicate identity as a valid consumer list. Python now applies the same refusal to preserve cross-client behavior; both implementations have focused regressions.

Verification after final code edits: portfolio-view tests 10 passed; portfolio-client CLI tests 3 passed; Rust fmt check passed. Read-only authorized graph smoke for SDK T2 on snapshot `772926a80f159ccbcbc0f3ea939cd7dfb5c8a856259a19c6c199ab0a51815447` returned matching Python/Rust brief task, blockers and sole consumer `ozma-sdk-coherence:interface-intent:T3`.

```sh
cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-brief-ambiguity.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-brief-ambiguity.json > /tmp/ozagia-brief-ambiguity-rust.json
```

## Integrated graph and routing regression sweep

The post-change offline regression sweep passed: Python graph/CLI plus route request/evidence tests 63 passed; scoped Ruff passed. Rust `portfolio-queue` passed 4 tests, `portfolio-view` 10, `portfolio-client` 3, `portfolio-admission` 13, and `route-policy` 19 (11 preview, 8 replay); `cargo fmt -- --check` passed for all five crates.

Read-only authorized graph/CLI smoke used one exported JSON snapshot and exercised Rust brief, impact, critical path, and queue. Snapshot `dacdf34b9647920d5c4dbbc5a96996b7c0d56256bead46beb19b068a5f5cf83c`: 6 members, 104 tasks. The SDK T2 brief matches Python (sole consumer `ozma-sdk-coherence:interface-intent:T3`); `impact SDK` matched and consumer qualified IDs both match Python (37 each); critical path is 13 tasks and `partial`, not falsely complete. The current graph has 0 queue candidates and 84 blocked tasks, so this source cannot supply a current eligible task for a live-graph MR1 routing preview. No route was dispatched.

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py tests/test_route_request.py tests/test_route_evidence.py
.venv/bin/ruff check src/ozagia/core/portfolio.py src/ozagia/portfolio_cli.py src/ozagia/eval/route_request.py src/ozagia/eval/route_evidence.py tests/test_portfolio.py tests/test_route_request.py tests/test_route_evidence.py
for crate in portfolio-queue portfolio-view portfolio-client portfolio-admission route-policy; do cargo test --locked --offline --manifest-path "rust/noncore/$crate/Cargo.toml"; done
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-integrated-graph.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-bootstrap-integrated-graph.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact SDK < /tmp/ozagia-bootstrap-integrated-graph.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-bootstrap-integrated-graph.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-bootstrap-integrated-graph.json
```

## B2 external claim harness recheck

A fresh recheck of `/applications/data/projects/ozmadev/integration/ozagia-claim-check` did not reach journal transitions: all six cases panic because the harness helper `approved()` finds no A/B row in `ozagia_portfolio_queue::project(GRAPH)`. The current queue requires `source_revision_state == "current"` for candidates; the harness's synthetic A/B tasks omit that field, so queue classifies them as `unpinned`/unknown and `approved()` returns `None`. The external harness test fixture therefore no longer matches the current queue contract. This is a harness/queue-fixture integration blocker, not fresh evidence of B2 journal failure; the earlier six-pass evidence remains historical only. Do not alter the B2-owned repository from this branch. Next acceptance requires the harness owner to update its synthetic graph with current source pins (or an explicitly valid adapter fixture) and rerun all six tests. Until that passes, B2 remains blocked; no claim, journal write or dispatch was made here.

Exact recheck command:

```sh
TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
```

## Preserved B4 MR1 cross-branch canary

Ran the exact handoff canary from `/tmp/opencode/ozagia-bootstrap-b4`, with `OZAGIA_MR1_MANIFEST` bound to this branch's `rust/noncore/route-policy/Cargo.toml`: `test_bootstrap_b4_mr1_cli` passed (1 test, 12.88s). This is offline compatibility evidence for the preserved B4 replay/request adapter and joined Rust MR1 evaluator only; it is not a live model result, a production route decision, or dispatch authority. The B2 claim-check is independently blocked by its stale synthetic queue fixture (see above).

```sh
cd /tmp/opencode/ozagia-bootstrap-b4
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml \
PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
/applications/data/projects/ozmadev/ozagia-bootstrap/.venv/bin/python -m pytest -q \
tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

## Current SDK impact parity and B4 offline recovery

On a fresh authorized graph export, the qualified SDK impact query `ozma-sdk-coherence:interface-intent:T2` matched the task in both Python and Rust. Both projections returned the same six consumer IDs, including Ozagia's `I5`, `O2`, and `O4`; the Rust report retained the same snapshot digest. The snapshot contained 6 members, 104 tasks, 138 edges, no omissions, and two unresolved declared impact links. All 104 CI observations were unknown, so the graph does not establish task readiness.

The preserved B4 checkout's three focused offline checks passed together (3 tests, 17.16s): lost edit-reply reconciliation, route request/replay scope boundary, and the Rust MR1 CLI canary. This exercises an isolated disposable repo and scripted provider only; it does not exercise live model routing or authorize dispatch.

```sh
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-current-audit.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact 'ozma-sdk-coherence:interface-intent:T2' < /tmp/ozagia-current-audit.json > /tmp/ozagia-current-sdk-impact.json
cd /tmp/opencode/ozagia-bootstrap-b4
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml \
PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
/applications/data/projects/ozmadev/ozagia-bootstrap/.venv/bin/python -m pytest -q \
tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply \
tests/test_harness_native.py::test_bootstrap_b4_route_request_boundary \
tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

## B1 Python/Rust client acceptance on authorized plans

Ran the manifest-backed Python `portfolio brief` and `portfolio impact` commands and Rust brief/impact commands against the same fresh authorized export. All projections bind to snapshot `ea792adbd4bf406ec5fabde89e002e4467b9634d11d21a6b63b88e3e50791f74` (6 members, 104 tasks). For SDK task T2, both clients agree on owner `Ozagia + SDK`, blockers `I1` and `T0`, and consumer T3. For the qualified SDK impact query, both clients return T2 as the match and the same six consumers: T3, T4, IQ, Ozagia I5, O2 and O4. This closes the current B1 client parity check for these actual authorized plan rows; it does not establish completeness, readiness, or write authority.

```sh
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-b1-client-parity.json
.venv/bin/python -m ozagia portfolio brief ozma-sdk-coherence:interface-intent:T2 --manifest .ozagia/portfolio.json --json > /tmp/ozagia-b1-python-brief.json
.venv/bin/python -m ozagia portfolio impact ozma-sdk-coherence:interface-intent:T2 --manifest .ozagia/portfolio.json --json > /tmp/ozagia-b1-python-impact.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-b1-client-parity.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-b1-client-parity.json
```

## Rust queue refuses unresolved dependencies hidden by readiness

Python's portfolio importer adds each task's `unknown_dependencies` to `blockers`; an unresolved prerequisite makes the task `blocked`, never unblocked. The Rust queue previously ignored the `unknown_dependencies` field. A contradictory or partially migrated snapshot could therefore label a task `unblocked_unknown` with an unresolved prerequisite, allowing it into `candidates`.

Rust now requires every nonempty `unknown_dependencies` list to be represented in full by `blockers` on a `blocked` task. Contradictions are emitted under `ambiguous`, excluded from candidate/blocked/unknown/verified categories, and cannot be admitted through the queue projection. The regression covers the hidden-unresolved case, a correctly represented blocked task, and a blocker list that does not cover the unresolved dependency.

Verification: portfolio-queue tests **5 passed**, portfolio-client **3 passed**, portfolio-admission **13 passed**; queue formatting passed. A fresh authorized export had 104 tasks and every unresolved dependency was represented in blockers. Rebuilt Rust queue CLI retained its existing projection without ambiguity: 84 blocked, 20 unknown, 0 candidates, 0 ambiguous; snapshot `34d96639b6168c102a80d91c8870ed090ebc371a3e9c32a246998f7ed39f9e0a`. No actual current candidate was available; no admission or dispatch was attempted.

```sh
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-queue-after-fix.json
cargo run --locked --offline --quiet --manifest-path rust/noncore/portfolio-queue/Cargo.toml < /tmp/ozagia-queue-after-fix.json > /tmp/ozagia-rust-queue-after-fix.json
```

## B0 import now retains malformed recognized task rows

The Markdown plan parser previously skipped malformed rows in a recognized DAG table, so B0 could not report every rejected source row. `portfolio.load()` now emits deterministic `rejected_rows` with project/plan/source, line, SHA-256 of the raw row, and a bounded reason (`invalid_task_id` or `column_count_mismatch`). It does not copy malformed row text into the graph. Unrecognized tables remain ignored, so identifier-like rows in pilot registers are not misclassified as tasks. Repeat imports preserve the complete graph output exactly.

Verification: portfolio and CLI tests **56 passed**; scoped Ruff passed. On the current authorized manifest, two full CLI exports compared byte-for-byte equal: 6 members, 7 plans, 104 imported tasks, 138 edges, 3 rejected rows, 0 file omissions, 2 unresolved impact links, 0 ambiguous task IDs; snapshot `1f3bf18573e5a41096a23c0cd8f179cd977c8d96fb2b76ecd538b5965bc70125`. This supplies visible rejection evidence, not proof that all plan formats or portfolio lanes were discovered.

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-b0-repeat-a.json
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-b0-repeat-b.json
cmp /tmp/ozagia-b0-repeat-a.json /tmp/ozagia-b0-repeat-b.json
```

## B1 consumers accept the rejected-row graph extension

After adding `rejected_rows` to the Python graph JSON, I ran the Rust portfolio client against one new authorized export. Rust view and queue accepted the additive field without a second parser or schema rewrite. On snapshot `a971773da1d00e148976c5edb5fcfa4503225685bbc73ed69a91afaac0171a51` (3 rejected rows), Rust/Python task brief, blockers and consumers matched; the SDK T2 impact matched with 1 matched task and 6 consumers; Rust critical path matched Python as a 13-task `partial` path. Queue retained 84 blocked, 20 unknown, 0 candidates and 0 ambiguous rows. All CLI projection snapshot identities matched the exported graph.

Post-change verification before Python alignment: Python portfolio/CLI tests **56 passed**, scoped Ruff passed; Rust view **10**, queue **5**, client **3** passed. The matching Python ambiguous-consumer regression is recorded below.

```sh
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-current-crosslang.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-current-crosslang.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-current-crosslang.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-current-crosslang.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-current-crosslang.json
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py src/ozagia/portfolio_cli.py tests/test_portfolio.py
cargo test --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

B3 durable admission remains correctly gated. The disposable external B2 claim-check harness was rerun with `TMPDIR=/tmp`; all six tests fail before journal operations because its reduced `GRAPH` fixture omits `schema`, `snapshot_digest`, `source_vector`, current `source_revision_state`, and the plan/task shape required by the Rust queue. Its `approved()` helper returns `None`, then test setup unwraps it. The adapter correctly refuses to weaken the current-source pin requirement to accommodate that fixture. The local admission suite already checks serialization of every emitted `QualifiedClaim` field against a copy of B2's current tagged event contract; no duplicate test or edit to the external harness was made. The harness needs a fresh digest-pinned B1 fixture before it can exercise the journal contract. No coordinator writer or substitute journal was introduced.

## Python and Rust briefs refuse duplicate consumers consistently

Python `portfolio.brief()` now raises the same `brief consumers contain ambiguous task ID` refusal as Rust when a uniquely selected task has duplicate same-plan consumer identities. The Python regression adds a duplicate dependent row and verifies the selected task is not returned as if its consumer list were unambiguous.

Verification after the Python code edit: portfolio/CLI tests **57 passed**; scoped Ruff passed. On a fresh authorized export, Python and Rust SDK T2 briefs matched on snapshot `c407132509601e6ff2832f5c5445d23fb680bab943793b77e80021e3500f1fad`, task ID, owner, status, readiness, source revision state, blockers and consumer IDs. Python's complete task object and Rust's intentionally reduced serialized task shape are not byte-for-byte equal; the compared client contract fields are equal. The actual row remains `blocked` with `source_revision_state=stale`, blockers I1/T0, and consumer T3; no readiness was upgraded.

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-brief-parity-latest.json
.venv/bin/python -m ozagia portfolio brief ozma-sdk-coherence:interface-intent:T2 --manifest .ozagia/portfolio.json --json > /tmp/ozagia-python-brief-latest.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-brief-parity-latest.json > /tmp/ozagia-rust-brief-latest.json
```

## Shared brief evidence audit

The bootstrap brief contract asks for owner/scope, dependencies and consumers, latest verified evidence, unresolved questions and source links. The current Python task payload and Rust `Task` payload both preserve CI evidence and source revision state; both brief wrappers also expose blockers, consumers, `unknown_dependencies`, snapshot identity and source links. The SDK T2 parity check above confirms the actual stale source pin and blockers are not upgraded or discarded. No additional evidence field or duplicate schema was added in this audit.

The brief shape is intentionally not byte-identical across clients: Python includes the entire graph task record, while Rust serializes its typed task projection. Consumers should compare the shared identity/evidence fields, not expect identical extra metadata. Existing evidence remains observational and does not establish acceptance or authorize action. The machine-local `.ozagia/portfolio.json` remains ignored/untracked; its absolute member roots are not embedded in the importer or Rust view/queue/client implementation.

Verification: Python portfolio/CLI **57 passed**, Rust view **10**, Rust client **3** passed; Ruff and Rust view format checks passed.

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py src/ozagia/portfolio_cli.py tests/test_portfolio.py
cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

## Admission refuses unresolved prerequisites before the B2 interface

Extended the Rust admission boundary regression with a digest-pinned synthetic graph whose candidate claims `unblocked_unknown` but carries `unknown_dependencies` that are absent from its blockers. `admit()` returns `TaskNotCandidate`; the mock journal has neither a prepared claim nor a wire event. This verifies that the queue's fail-closed ambiguity behavior is enforced before the adapter invokes any B2 `ClaimJournal`. The case is offline and synthetic; it does not test the external file journal or create durable ownership.

Verification: portfolio-admission **13 passed**, portfolio-queue **5 passed**, admission format check passed.

```sh
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
```

## B0 reports rows in recognizable tables with invalid separators

The importer now detects a table with a recognized ID-like task header even when its Markdown separator is malformed. Every following pipe row in that table is retained in `rejected_rows` using line number, row digest and reason `invalid_table_separator`; raw contents are not copied. Valid task parsing and non-task tables retain their previous behavior. The fixture verifies that malformed table rows do not silently disappear or leak arbitrary row content into graph JSON.

Verification: portfolio/CLI tests **58 passed**; scoped Ruff passed. On the actual authorized manifest, two complete graph exports were byte-for-byte identical. Current export: 6 members, 7 plans, 105 tasks, 3 rejected rows (all `column_count_mismatch`), snapshot `9a4294343cc6e92e37bd746ad0cbd44717ae07c0de2b27f12b750f9c2da396a6`. Compared with the earlier B0 import note, task count changed from 104 to 105 and snapshot changed; local source checkouts are mutable and this run is the current observation. No member files were modified.

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-b0-invalid-separator-a.json
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-b0-invalid-separator-b.json
cmp /tmp/ozagia-b0-invalid-separator-a.json /tmp/ozagia-b0-invalid-separator-b.json
```

## Current B1 acceptance after importer updates

A fresh authorized export at snapshot `f1e43f1f58a3e1b4b920544555e263d9c10b80edffd3be8fa26125117413b0ef` has 6 members, 7 plans, 105 tasks, 141 edges, 3 digest-only rejected rows, 0 file omissions, 2 unresolved impact links, and unknown CI for all 105 tasks. Recognized task rows are distributed across only three members: Ozagia 52, SDK coherence 40, and OzmaOS 13. The bootstrap, controller, and media members each have an authorized plan file but contribute zero recognized task rows in this snapshot; member/plan presence is not full lane task coverage. The 13-task critical path is `partial` because unresolved dependencies remain. Local source checkouts can change between exports, so this is the current observed count rather than an immutable portfolio total.

Rust brief, impact, critical path and queue all accepted this exact Python export and emitted the same snapshot identity. Python/Rust SDK T2 brief contract fields match (owner `Ozagia + SDK`, status `unknown`, readiness `blocked`, source state `stale`, blockers I1/T0, consumer T3); impact matches T2 and agrees on six cross-project consumers (T3, T4, IQ, Ozagia I5, O2, O4); critical path task list and state agree exactly. Rust queue covers all 105 tasks as 85 blocked and 20 unknown, with 0 candidates and 0 ambiguous. An initial assertion used the prior export's expected 84/21 queue counts and failed; inspecting current output showed 85/20, and the corrected assertion against Python readiness classes passed. No task was admitted or dispatched.

```sh
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-final-acceptance.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-final-acceptance.json > /tmp/ozagia-final-brief-rust.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-final-acceptance.json > /tmp/ozagia-final-impact-rust.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-final-acceptance.json > /tmp/ozagia-final-critical-rust.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-final-acceptance.json > /tmp/ozagia-final-queue-rust.json
```

## B3/B5 MR1 inquiry preview with synthetic scoped input

Ran the existing Python request builder and Rust `--portfolio-preview` CLI on a synthetic offline graph/replay/inquiry fixture. The fixture is explicitly not an actual eligible portfolio task: the live graph has no current queue candidates. The Rust report bound to `b3-offline-snapshot` and task `sdk:plan:T0`, with source state `current` and default risk tier `elevated`. Inquiry returned `distinction_required`, recipient outcome `unverified`, contribution `not_established_by_preview`, and model assistance allowed only as a candidate; route selection remained `null`, with no model invocation or dispatch. This exercises the preview seam without implying route suitability, outcome acceptance, or B3 authority.

```sh
TMPDIR=/tmp .venv/bin/python - <<'PY'
import json
from pathlib import Path
from ozagia.eval.route_evidence import replay
from ozagia.eval.route_request import build_portfolio_preview
from tests.test_route_evidence import _events
scope='b3-offline-fixture'; snapshot='b3-offline-snapshot'
graph={'schema':'ozagia.portfolio.v1','snapshot_digest':snapshot,'members':[{'id':'sdk'}], 'tasks':[{'id':'sdk:plan:T0','project':'sdk','plan':'plan','local_id':'T0','summary':'fixture task','status':'Open','readiness':'unblocked_unknown','source_revision_state':'current','blockers':[],'unknown_dependencies':[],'ci':{'state':'unknown'}}]}
inquiry={'evidence_snapshot_digest':snapshot,'consequence':'Validate the fixture routing boundary','affected_parties':['recipient','maintainer'],'recipient':{'id':'recipient','intended_outcome':'Receive a verified fixture outcome','acceptance_evidence':['offline assertions'],'observed_outcome':None},'plausible_cases':[{'id':'case-a','acceptable_actions':['reuse-existing']},{'id':'case-b','acceptable_actions':['clarify']}],'evidence_sufficient':False,'model_assistance_permitted':True,'alternatives':{'reuse':{'cash_units':None,'elapsed_ms':50,'user_interruptions':0,'displaced_work_units':0,'residual_loss_units':20},'clarify':{'cash_units':None,'elapsed_ms':100,'user_interruptions':1,'displaced_work_units':1,'residual_loss_units':5},'model':{'cash_units':None,'elapsed_ms':None,'user_interruptions':0,'displaced_work_units':None,'residual_loss_units':None}}}
routes=[{'approved':True,'route':{'id':'loopback','catalog_id':'fixture/model','model_revision':'fixture-r1','execution':{'harness':'native','tool_protocol':'fixture'},'eligible':True,'available':True,'local':True}}]
request=build_portfolio_preview(replay(_events(),scope=scope),graph,'sdk:plan:T0','implementation','fixture-v1',{'objective':'highest_quality','confidence':'P95'},routes,inquiry=inquiry,authorized_replay_scope=scope)
Path('/tmp/ozagia-mr1-offline-request.json').write_text(json.dumps(request))
PY
cargo run --locked --offline --quiet --manifest-path rust/noncore/route-policy/Cargo.toml -- --portfolio-preview < /tmp/ozagia-mr1-offline-request.json > /tmp/ozagia-mr1-offline-report.json
```

## B0 imports declared bootstrap milestones and controller packages conservatively

The authorized bootstrap delivery plan expresses B0–B6 as a three-column table (`ID`, `Needs`, `Owner and proof required`), the controller integration plan declares C0–C7 as headings inside `Agent work packages`, and the media plan declares Phase 0–8 under `8. Delivery phases`. The importer now recognizes only these exact source structures. It preserves declared IDs, titles/summaries, source locations, and the bootstrap B0→B1 prerequisites. Controller/media headings add no inferred relationships. Owner and status remain `unknown`; prose does not become evidence. Other two-column registers and headings outside the named sections remain excluded.

After the final parser change, two authorized read-only graph exports were byte-for-byte identical at snapshot `a4c8f9ab9b08c401bbd6774bbb8f7c8e18eafd6c61d4fd41f37b7eb3932b0e6a`: 6 members, 7 plans, 131 tasks, 153 edges, 3 digest-only rejected rows, 0 omissions, 2 unresolved impact links, 0 ambiguous IDs. Task rows now occur in all six members: Ozagia 53, bootstrap 7, controller 9, media 9, SDK coherence 40, OzmaOS 13. All 131 CI states remain unknown. The nine media phase headings and the bootstrap/controller declarations remain `unknown` and source-stale; no row is a queue candidate.

Rust view (10), queue (5), and client (3) tests passed; their CLI accepted the enlarged graph. On the same snapshot, Python/Rust shared fields matched for SDK T2 brief and consumers, SDK T2 impact and all six consumer IDs, and critical path. Rust queue covered all 131 tasks as 92 blocked and 39 unknown, with 0 candidates and 0 ambiguous. A first parity assertion exposed different consumer serialization (IDs in Python impact, task objects in Rust); the corrected check compared Rust task IDs to Python IDs and passed. No task was admitted or dispatched.

The offline regressions cover exact three-column shape, scoped work-package and phase sections, section exclusion, deterministic repeat load, declared B0→B1 dependency, and unknown owner/status. Verification after the final code edit:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-all-formal-a.json
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-all-formal-b.json
cmp /tmp/ozagia-all-formal-a.json /tmp/ozagia-all-formal-b.json
cargo test --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

## B0 imports OS milestone headings without parsing prose prerequisites

The authorized OzmaOS plan declares `D0` through `D13` in `## Work packages`, including composite heading `D1–D2`. The importer recognizes headings only under that exact section and keeps each source label intact; it does not split composite labels or infer dependencies from parenthetical prose. Owner and status remain unknown. The table-based parser was tightened after an initial export also classified the `Qualification matrix` Q01–Q13 rows as tasks. Normal task tables now require a recognized ID, dependency, and work/detail column; the compact bootstrap format is accepted only for its exact `ID | Needs | Owner and proof required` shape. The regression ensures `ID | Test or fault | Required observation | Gate` stays excluded.

The final import excluded Q01–Q13 and retained the 13 OS work-package headings. Two authorized graph exports were byte-identical at snapshot `4c29d35d2da8d59d9d433a5f9dc36004bc52a2984100cfe1337a524b7ee85a14`: 6 members, 7 plans, 119 tasks, 137 edges, 3 digest-only rejected rows, 0 omissions, 3 unresolved impact links, and 0 ambiguous IDs. Per-member tasks: Ozagia 53, bootstrap 7, controller 9, media 9, SDK coherence 28, OzmaOS 13. The 12 fewer SDK rows than the earlier broad-header export are its qualification matrix, no longer task rows. The media phase labels are retained; the graph also reports three unresolved cross-project impact links after non-work qualification rows were excluded. All 119 CI observations are unknown. No admission candidate exists.

After the source-owner checkpoint commits, a final graph export and all four Rust projections were rerun against one exact snapshot: `abae50e3f50f99500d7e667cd1aaf1e2cd25eba92ec961408d59205f397d6d48`. Its counts are unchanged from the preceding export. Python/Rust SDK C0 brief and consumer IDs, impact and 17 consumer IDs, critical path, queue snapshot and queue partition all matched. Queue remained 80 blocked, 39 unknown, 0 verified-done, 0 candidates and 0 ambiguous. This post-commit export supersedes the earlier digest for current-state claims.

The B0/B1 test file passed **63 tests** and Ruff passed. Rust view **10**, queue **5**, and client **3** passed against this post-change export. Python/Rust shared fields matched for the real SDK C0 brief and three consumers, SDK C0 impact (one match, 17 consumers), critical path, and full queue partition. Queue reports 80 blocked, 39 unknown, 0 verified-done, 0 candidates, 0 ambiguous. Cross-project impact is advisory and unresolved links do not create readiness edges.

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-os-tight-a.json
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-os-tight-b.json
cmp /tmp/ozagia-os-tight-a.json /tmp/ozagia-os-tight-b.json
cargo test --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
```
## B3/B5 route preview refuses contradictory qualified task fields

The Rust portfolio-route preview previously selected exactly one task by `task_id` and checked that its `project` appeared in the scoped member list, but did not require the task’s serialized `id` to equal `project:plan:local_id`. A contradictory B1 envelope could therefore present one qualified identity while attributing its fields and source to another in-scope plan. The preview now refuses that inconsistency before evaluating inquiry or routing. Regression cases mutate project (while adding that project to the member list), plan, and local ID independently; each fails with `task qualified identity does not match portfolio fields`.

The preview still has no authority to admit or dispatch, and a graph digest is still supplied by the authorized caller. This change only rejects contradictory identity fields in the already-provided graph envelope. No live candidate exists in the current graph, so no real routing recommendation or B3 admission was attempted.

Verification after the final Rust code edit:

```sh
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml --all-targets -- -D warnings
```

Results: route-policy tests **20 passed** across five suites; formatting and Clippy passed. Clippy initially surfaced two warnings in the touched module (manual derivable default and needless question mark); both were corrected before the passing final check.

## B1 imports interface-intent deliverables and resolves declared impacts

The SDK interface-intent plan uses `Deliverable and exit check` as its work-detail column. It was excluded by the tightened header recognizer, leaving references to I2, T2, and other interface-intent rows unresolved. The parser now recognizes the normalized `deliverableandexitcheck` header while keeping the task-table requirements for an ID, dependency, and work column. A deterministic regression imports SDK I2 and OS D3, then verifies their explicit `impacts` relation resolves as declared rather than as a blocking dependency.

Two read-only exports from the authorized local manifest were byte-identical at snapshot `02188bd5203fb85767e82c60c92d8092e61e4dd038f804855adb89373f884848`: 6 members, 7 plans, 131 tasks, 153 edges, 3 digest-only rejected rows, 0 omissions, 1 unresolved impact link, 0 ambiguous IDs, and unknown CI for all 131 tasks. Twelve interface-intent rows now import. SDK→OS D3 and SDK→Ozagia O2 links are declared; the media `R-media.impl` link remains unresolved because its prose ID is not a formal work-package/phase declaration. No member plan files were edited.

On that exact graph, Rust and Python SDK I2 brief identity, owner/status/readiness/source state/blockers, dependency consumers, impact matches and consumer IDs, critical path, and snapshot identities matched. Impact yielded 1 matched task and 7 consumers; Rust queue covered 92 blocked and 39 unknown tasks, with 0 verified-done, 0 candidates, and 0 ambiguous. No task was admitted or dispatched.

Verification after parser/test edits:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-companion-a.json
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-companion-b.json
cmp /tmp/ozagia-companion-a.json /tmp/ozagia-companion-b.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief 'ozma-sdk-coherence:interface-intent:I2' < /tmp/ozagia-companion-a.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact 'ozma-sdk-coherence:interface-intent:I2' < /tmp/ozagia-companion-a.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-companion-a.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-companion-a.json
```

Results: Python **64 passed**, Ruff clean, repeated graph exports identical, and all Rust projections accepted the export. The parity assertions normalized impact consumers to qualified IDs because Python emits IDs while Rust emits consumer objects. After commit `8c6707b7a7`, the graph was exported and checked again: digest `7a16518ece26acf2b95a0165d6cbaa31f98ffb481234c0080cda7fff4d90c925`, counts unchanged, and Python/Rust brief, impact, critical-path, queue and snapshot parity still passed. This post-commit graph supersedes the pre-commit digest above for current-state claims.

## B3 admission refuses contradictory task identity fields

The Rust queue projection and admission adapter now cross-check a graph task's optional `plan` and `local_id` fields against `project:plan:local_id`. Queue rows with contradictory identity are classified as ambiguous and cannot be candidates. The admission adapter independently validates the selected row's complete identity against its queue ID and project before constructing or submitting a claim. Tests mutate `plan` and `local_id` independently and verify no journal claim or wire event is produced. This complements the route-preview identity guard recorded above; it does not change authority, add dispatch, or modify the external B2 journal contract.

Verification after the final Rust source edits:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml --all-targets -- -D warnings
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml --all-targets -- -D warnings
```

Results: queue **6 passed**, admission **14 passed**; both format checks and Clippy checks passed. Admission Clippy initially exposed existing MSRV and manual-character-predicate warnings in the touched crate; the two `Option::is_none_or` calls were replaced with Rust-1.70-compatible matches, and the predicate now uses the character-array pattern, preserving behavior. After commit `5c917d861d`, a fresh authorized graph export had digest `737e6fc9e44628321abc36df13551b73a4dae9579ffca5bef50e00cc61ad6228`: 6 members, 7 plans, 131 tasks, 153 edges, 3 rejected rows, no omissions or ambiguous IDs, and one unresolved SDK→media impact. The Rust CLI queue partition remains 92 blocked, 39 unknown, and no verified-done, candidate, or ambiguous tasks. Both Rust package test suites passed again against this checkpoint. The admission adapter remains an interface over `ClaimJournal`, not a production host binding; the external journal harness is an offline contract test, and no queue candidate is eligible on this graph.

## B1 Rust view rejects contradictory task identities

The shared Rust portfolio-view parser now verifies every task ID equals `project:plan:local_id` before brief, impact, or critical-path processing. Regression coverage mutates the plan and local-ID fields independently and asserts all three projections refuse each malformed snapshot. This keeps the queue, admission adapter, route preview, and read-only views aligned on qualified task identity. The change is schema consistency validation only; it grants no authority.

Verification after the final view source/test edits:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml --all-targets -- -D warnings
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml --all-targets -- -D warnings
```

Results: view **11 passed**, client **3 passed**, both format checks and both strict Clippy checks passed. The pre-commit authorized graph had digest `a7ed60edb7de40622e43fdd7e008b821f70c37341905a7830ebaf3308c53f5d0` (131 tasks, 153 edges, 6 members, 7 plans, one unresolved SDK→media impact). After commit `27c2bfa5b1`, refreshed graph digest is `90ea4057669ef9ade4c81d365f124a39c6383d66d42c4de852b3c4d7175b705e`, with unchanged counts and queue partition: 92 blocked, 39 unknown, zero verified-done, candidates, or ambiguous tasks. Rust/Python brief, impact, critical-path, queue, and snapshot identities matched on this exact post-commit graph. Runtime admission remains gated on a real candidate and an approved host binding to the B2 journal; no external journal file or portfolio plan was modified.

## B1 queue treats partial qualified identity metadata as ambiguous

The queue's compatibility schema permits legacy task rows with neither `plan` nor `local_id`; existing queue fixtures exercise that shape. If either field is present, the row must now include both and their combination with `project` must equal the qualified ID. A single missing component or contradictory pair is classified as ambiguous and is never a candidate. The regression covers both one-field-missing permutations, both mismatched-pair permutations, and the suite's legacy rows without either component. Admission, portfolio-view, and CLI consumers were rerun to cover the shared queue contract.

Verification after the final queue source/test edit:

```sh
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check
cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml --all-targets -- -D warnings
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml --all-targets -- -D warnings
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml --all-targets -- -D warnings
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml --all-targets -- -D warnings
```

Results: queue **6**, admission **14**, view **11**, client **3** tests passed; all formatting and strict Clippy checks passed. After commit `f29681348d`, a refreshed authorized graph at digest `29d6e95e2d49db0f22230bee81bef172294b0b04deeb530f160c05f8f927049a` retained 6 members, 7 plans, 131 tasks, 153 edges, one unresolved impact, and no ambiguous task IDs. Rust queue output on that exact export remains 92 blocked, 39 unknown, zero verified-done, zero candidates, and zero ambiguous. Queue tests passed again after commit. No admission occurred.

A later read-only export after the evidence checkpoint has digest `016d3da6ce9464e8bfa0821b40da5233bf9470f22e6e0e686128f8f595d07cda` with the same 131 tasks, 153 edges, and one unresolved link. All 131 CI states are unknown; the queue remains 92 blocked, 39 unknown, and zero candidates. The one unresolved SDK I2→media `R-media.impl` reference is intentionally not synthesized from prose: media’s authorized plan says implementation is gated on a formal B1 handoff, K-media sign-off, and consumed contract readiness. Therefore no task is presently eligible for runtime admission, independent of the remaining ClaimJournal host-binding gate.

## OS work-package import scope rechecked

A follow-up source inspection corrected an initial misreading: OzmaOS D0–D13 are already under `## Work packages` in the authorized `ozmads-implementation-plan.md`, and the existing scoped heading parser imports them. A transient extra `## Milestones` parser branch and synthetic test were removed because they added no actual portfolio coverage. The authorized export remained at 131 tasks with all 13 OS work-package headings, status/owner/readiness `unknown`, no inferred dependencies, and one intentionally unresolved SDK→media `R-media.impl` link. The parser correction was rechecked with 64 portfolio/CLI tests and Ruff clean; no unauthorized OS source was changed.

## MR1 route preview requires queue-candidate readiness

The B1 Rust queue emits only `unknown` and `unblocked_unknown` nonterminal rows as candidates. The portfolio route preview previously rejected `blocked` but allowed arbitrary nonempty readiness strings, including `verified_done` and unsupported states. It now accepts only the queue-candidate readiness values, still checks blockers, terminal status, and current source revision, and rejects other states before route evaluation. Offline tests cover `verified_done`, an invented readiness value, and refusal through the preview JSON entry point. This is preview eligibility only, not admission or dispatch.

Verification after the final route-policy source/test edits:

```sh
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml --all-targets -- -D warnings
```

Results: route-policy **22 passed** across five suites; formatting and strict Clippy passed.

## B1 Rust queue rejects unsupported CI states

The Rust queue previously treated any non-`failed` CI string as eligible, so unsupported producer values such as `running` could enter the candidate set. It now accepts only `unknown`, `stale`, `passed`, or `failed`; other values are classified `ambiguous` and excluded from all queue partitions. An absent whole CI object also now defaults to `unknown` (not an empty string), preserving queue eligibility for graph rows without an explicit CI receipt while remaining non-authoritative. Synthetic regressions cover unsupported states and standard current-unknown behavior.

A follow-up comparison with Python's freshness projection found that `ci.state=stale` also cannot enter Rust candidates: Python marks stale CI readiness unknown, but the Rust queue had excluded only explicit failure. The queue now projects stale readiness as unknown and removes stale rows from candidates; the MR1 portfolio preview likewise refuses stale CI as not queue-candidate eligible. Regressions verify both boundaries. Verification after the final queue/preview edits: queue **8**, client **3**, admission **14**, and route-policy **26** tests passed; formatting and strict Clippy passed for the queue, admission, and route-policy crates. The preserved B4→MR1 canary passed (**1 passed in 13.43s**).

After queue commit `cf4735f14a` and preview commit `9beb915d82`, the authorized graph refreshed to `3d506221d32096dc15b75a7ce09be43fb45af774fbd74031f7795ffd01268c28`: 6 members, 7 plans, 133 tasks, 156 edges, 3 rejected rows, and 1 unresolved impact. Python/Rust brief consumer IDs and blockers matched; Python/Rust impact consumer IDs matched (7). Rust queue counts: 94 blocked, 39 unknown, zero candidates, zero verified-done, zero ambiguous. This refresh confirms the remaining runtime gate rather than opening work.

### Queue normalizes unknown task status

A queue regression showed that `status: " UNKNOWN "` with source `readiness: "unblocked_unknown"` entered `candidates`, while admission and route preview already normalize task status before rejecting unknown. The Rust queue now trims and ASCII-case-folds status once for missing/unknown/terminal checks, preserves the original source spelling in the output row, and projects normalized unknown status as `readiness: "unknown"` in the unknown partition. Regression cases cover uppercase, padded, and tab/newline-padded forms. This prevents malformed status spelling from bypassing the candidate gate without rewriting source facts.

Verification after the final queue edits:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml --all-targets -- -D warnings
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml --all-targets -- -D warnings
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml --all-targets -- -D warnings
```

Results: queue **10**, client **3**, admission **14**, and route-policy **27** tests passed; formatting and strict Clippy passed. Preserved B4→MR1 canary passed (**1 passed in 13.40s**).

### Queue and MR1 terminal-status parity

The source-owned task plans currently use `Done…`/`Complete…` as terminal success, but the queue and preview must also refuse lifecycle statuses that cannot be actioned even if readiness contradicts them. Both Rust consumers now treat `Done`, `Complete`, `Cancelled`, `Canceled`, `Failed`, `Rejected`, `Abandoned`, `Skipped`, and `Superseded` prefixes case-insensitively as terminal. Queue and preview regressions cover those states and preserve normal open candidate eligibility. This is a conservative candidate filter; it does not reinterpret plan statuses as verified outcomes.

After the final terminal guard edits, queue **9**, client **3**, admission **14**, and route-policy **27** tests passed; formatting and strict Clippy passed. Preserved B4→MR1 canary passed (**1 passed in 13.55s**). The complete preserved native harness module was also run from `/tmp/opencode/ozagia-bootstrap-b4` with `PYTHONPATH=/applications/data/projects/ozmadev/ozagia-bootstrap/src` and the checkout venv; result: **66 passed, 1 skipped in 32.51s**. The skip is the manifest-gated MR1 CLI test, which was run separately and passed above. Current authorized graph export digest `8af7cc2714f2bb659953acdcac1247a8d59382375336f191f79446f3ffa05cc5`: 6 members, 7 plans, 133 tasks, 156 edges. Python/Rust I2 brief (3 consumers, blockers) and impact (7 consumers) matched on the same graph. Queue: 94 blocked, 39 unknown, no candidates, no verified-done or ambiguous tasks. No B3 runtime admission is justified.

Verification after the final queue code/test edit:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml --all-targets -- -D warnings
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml --all-targets -- -D warnings
```

Results: queue **7**, client **3**, and admission **14** tests passed; formatting and strict Clippy passed for queue and admission.

## MR1 route preview matches queue CI-state contract

The route preview had a separate CI DTO and accepted unsupported values as ordinary nonfailed CI. It now shares the queue's `unknown`, `stale`, `passed`, and `failed` vocabulary, defaults an absent whole CI object to `unknown`, refuses `stale` and `failed`, and keeps `unknown` previewable as non-certifying evidence. Tests reject `running`, `cancelled`, and noncanonical `PASS`, check stale refusal, and compare an omitted CI object with explicit unknown. The B4→MR1 canary continues to pass.

Verification after the final route-policy code/test edit:

```sh
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml --all-targets -- -D warnings
cd /tmp/opencode/ozagia-bootstrap-b4
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml PYTHONPATH=/applications/data/projects/ozmadev/ozagia-bootstrap/src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /applications/data/projects/ozmadev/ozagia-bootstrap/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

Results: route-policy **26 passed**; formatting and strict Clippy passed; preserved B4 canary **1 passed in 13.51s**.

## MR1 inquiry rejects blank recipient outcome reports

The portfolio inquiry preview previously treated every non-null `recipient.observed_outcome` as a report, including empty or whitespace-only strings, and labeled it `reported_not_independently_verified`. That could make a missing outcome look reported. Inquiry validation now refuses blank reported outcomes; `null` remains the valid unreported state. Regression cases cover empty and whitespace-only strings through `preview_json`. This is evidence-shape validation, not a model decision or route authorization.

Verification after the final route-policy source/test edit:

```sh
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml --all-targets -- -D warnings
```

Results: route-policy **23 passed** across five suites; formatting and strict Clippy passed. The preserved B4 `test_bootstrap_b4_mr1_cli` canary was rerun against the updated manifest and passed: **1 passed in 13.29s**.

## MR1 route preview refuses explicit failed CI

The Rust portfolio queue excludes tasks with explicit `ci.state=failed` from its candidate set, even when the graph row claims `unblocked_unknown`. Route preview previously did not deserialize CI and could route that contradictory open task. The task DTO now preserves CI state with an absent-state default of `unknown`; preview refuses explicit `failed` CI while continuing to distinguish unknown CI. A regression uses an open, current-source task with no blockers, `unblocked_unknown` readiness and failed CI, and verifies refusal through `preview_json` before route evaluation.

Verification after the final route-policy code/test edit:

```sh
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml
cargo clippy --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml --all-targets -- -D warnings
```

Results: route-policy **23 passed** across five suites; formatting and strict Clippy passed. The pre-commit authorized graph at digest `fa603e1c202a482172a1424d0c68bb4896d6dbaa7f553da7e469486729b1bc96` had 132 tasks, all CI unknown, and Rust queue partition 93 blocked, 39 unknown, zero candidates. This live graph has no failed-CI task to exercise the new branch; the regression is synthetic and does not grant routing, admission, or dispatch authority. After commit `ae14f22b61`, a fresh graph at `d4c2c25022075f670cf352482717aa8ae90361010c92db0a3f29176f6b603020` retained 132 tasks/154 edges and one unresolved impact. Python/Rust SDK I2 brief and impact consumer IDs matched on the same bytes: 3 brief consumers, 7 impact consumers; queue remained 93 blocked, 39 unknown, and 0 candidates. This digest supersedes the prior export for current-state claims.

## Preserved B4-to-MR1 canary rerun

The preserved native-agent B4 fixture was run against this branch's Rust route-policy manifest. It exercises the recorded MR0 replay projection through the B4 request adapter and MR1 CLI, including matched-review credit, reopened-review withdrawal, correction, scope and execution-profile isolation, unavailable current routes, and refusal of wrong-scope inputs. The fixture uses scripted providers and a disposable calculator repository; it is offline canary evidence only, not live model qualification or B3 journal admission.

Exact successful invocation (run from the preserved B4 checkout):

```sh
cd /tmp/opencode/ozagia-bootstrap-b4
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml \
PYTHONPATH=/applications/data/projects/ozmadev/ozagia-bootstrap/src \
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
/applications/data/projects/ozmadev/ozagia-bootstrap/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

Result: **1 passed in 13.36s**. No live provider, agent transfer, external source write, or production journal operation. The earlier invocation from the bootstrap root selected a test path absent there and ran no tests; the successful command above runs the preserved test at its actual checkout.

Fresh continuation rerun from the preserved B4 checkout:

```sh
cd /tmp/opencode/ozagia-bootstrap-b4 && OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml PYTHONPATH=/applications/data/projects/ozmadev/ozagia-bootstrap/src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /applications/data/projects/ozmadev/ozagia-bootstrap/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

Result: **1 passed in 14.24s**. Confirms the preserved replay adapter and Rust MR1 evaluator still compose after the current bootstrap work; fixture-only, with no live model dispatch or durable claim operation.

### Current post-queue-guard B0/B1 acceptance

After queue commit `cf4735f14a`, a fresh read-only export from `.ozagia/portfolio.json` produced digest `fc41430c6f4a563a904e4b19521edc93cb9bcb5195546ba36a4f4a54ec61573c`: 6 members, 7 plans, 133 tasks, 156 edges, 3 rejected rows, and 1 unresolved link. On the exact graph bytes, Rust/Python I2 brief consumers and blockers matched, and the seven impact consumer IDs matched. Rust queue partition: 94 blocked, 39 unknown, zero verified-done, zero candidates, zero ambiguous. The count increase is from the refreshed authorized source plans, not a queue inference. This digest supersedes older current-state exports.

Exact verification commands for graph/brief/impact and queue:

```sh
.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-post-ci-graph.json
.venv/bin/python -m ozagia portfolio brief --manifest .ozagia/portfolio.json --json 'ozma-sdk-coherence:interface-intent:I2' > /tmp/ozagia-post-ci-py-brief.json
.venv/bin/python -m ozagia portfolio impact --manifest .ozagia/portfolio.json --json 'ozma-sdk-coherence:interface-intent:I2' > /tmp/ozagia-post-ci-py-impact.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief 'ozma-sdk-coherence:interface-intent:I2' < /tmp/ozagia-post-ci-graph.json > /tmp/ozagia-post-ci-rs-brief.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact 'ozma-sdk-coherence:interface-intent:I2' < /tmp/ozagia-post-ci-graph.json > /tmp/ozagia-post-ci-rs-impact.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-post-ci-graph.json > /tmp/ozagia-post-ci-queue.json
```

## Latest authorized graph and B3 gate

After the evidence-only OS scope correction, the authorized graph refreshed to `a5e63aab567bcb374ad48dc378b572b84ab2e33ba11ab98a6dc3460abf0aebe1`: 6 members, 7 plans, 132 tasks, 154 edges, 3 digest-only rejected rows, no omissions or ambiguous IDs, and 1 unresolved impact. The count increase from 131/153 is the source plan’s newly declared `ozagia:ozagia-ui-001:R5` task and its `R5 → R4` dependency; no code change or inference produced it. The graph preserves 13 OS D0–D13 work packages as unknown. Rust queue partition is 93 blocked, 39 unknown, zero verified-done, zero candidates and zero ambiguous tasks. All 132 CI observations are unknown. The remaining unresolved SDK I2→media R-media.impl relation is a prose gate, intentionally not imported as a task. B3 runtime admission remains gated by the absence of eligible candidates and the lack of an approved production `ClaimJournal` host binding.

After route-readiness commit `76b1a6ed70`, a new authorized export at `d8d34d9ba7de02ae75298775f9d9a32e662a75ffff523f25c47fb783ff1af37b` retained the same counts and queue partition. Rust/Python brief, impact, critical-path, queue, and snapshot parity all passed on that exact export. After the evidence-only commit `9c7713da10`, the current digest is `29f158fae788c6387a2bf02cb0f61f34f29a6a9f5c0918c3baabd1a96fc98629`, with 132 tasks, 154 edges, 6 members, 7 plans, 3 rejected rows, 1 unresolved link, and no omissions or ambiguous IDs. The queue remains 93 blocked, 39 unknown, zero verified-done, zero candidates, and zero ambiguous. All 132 CI states remain unknown. This is the latest read-only acceptance; runtime admission remains gated.

## Governance and independent pilots

B2 external `FileJournal` remains a disposable acceptance contract; the bootstrap adapter output is a proposal, not durable ownership. The shared SDK host lease remains separate and authoritative for worker path locking. No runtime admission was added. Rechecked offline:

```sh
cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path <read-only-local-claim-check-Cargo.toml>
```

Results: queue 2 passed; admission 9 passed; B2 contract harness 6 passed, including race/restart, active-claim conflict, expiry replay, cancellation fencing and lost-reply idempotency. These do not establish B3 coordinator production authority or B5 two-worker restart/resume.

B4 remains offline-only. The preserved cross-branch `test_bootstrap_b4_mr1_cli` canary was run from `/tmp/opencode/ozagia-bootstrap-b4` against this checkout's route-policy manifest; it passed and its fixture-only scope is recorded above. No preserved branch was modified.

B2 claim-check harness retest after queue source-pin hardening is currently **blocked by a stale synthetic graph fixture**, not by a journal assertion: `TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml` fails all six tests at `tests/claims.rs` lines 61 or 151, where `approved(...).unwrap()` receives `None`. Its `GRAPH` tasks omit `source_revision_state: "current"`, while the current queue requires current source pins for candidates; the helper consequently cannot create the task addresses used by these tests. The tests do not reach `FileJournal`. Do not relax source-pin admission to accommodate the fixture. The external fixture/contract owner must refresh the fixture and pin the queue semantics before the original harness can again validate B2; no files in the external checkout were changed. To check whether this was only a fixture incompatibility, a copy of the harness was made under `/tmp/ozagia-claim-check-current`, and its three synthetic graph tasks were given `source_revision_state: "current"`; dependencies were pointed at the same external journal and current queue crates. `TMPDIR=/tmp cargo test --offline --locked --manifest-path /tmp/ozagia-claim-check-current/Cargo.toml --target-dir /tmp/ozagia-claim-check-current/target` then passed all **6 tests in 0.11s**, reaching the journal assertions for race/restart, expiry replay, active-claim fencing, preview conflict, required preview, cancellation, stale generation, and lost-reply deduplication. The copy and its target were removed afterward. This verifies the existing disposable contract under current queue rules; it neither changes nor rehabilitates the stale original fixture, and does not establish production authority. Historical six-pass results predate the current queue contract and are superseded for current acceptance.

A separate disposable typed binding probe was compiled offline under `/tmp/ozagia-b2-adapter-probe` and then removed. It implemented this branch's `ClaimJournal` trait by deserializing `qualified_claim_event_json()` into the external typed `Event` and calling the external `FileJournal::append`. A fixture with current source pins and synthetic explicit approvals produced one `QualifiedClaim`; exact retry returned success without a second event. Output: `typed B2 binding passed: one qualified claim; exact retry deduplicated; no dispatch`. This verifies serializer/trait/API compatibility and deduplication only, using the external crate's explicitly disposable journal. It grants no production authority, host lease, graph-backed candidate, live admission, or dispatch permission.

After the latest queue status-normalization commit, the authorized graph refreshed to `32d331ae0481c74eb5d8453876f67b002448f95a4f063b743bcf404499b18c4a`: 6 members, 7 plans, 133 tasks, 156 edges. Python/Rust I2 brief (3 consumers and blockers) and impact (7 consumers) matched on the same export. Source states are 55 dirty and 78 stale; all 133 CI states are unknown. Queue partition: 76 blocked, 57 unknown, zero candidates, zero verified-done, zero ambiguous. Thus no current task can enter B3 runtime admission.

This harness also does not exercise this branch's portfolio-admission adapter: its Cargo manifest depends on the queue and the external project-task-journal only. In this checkout, `portfolio-admission` exposes a generic `ClaimJournal` trait and does not depend on the journal crate. Thus the passing local adapter tests and external journal contract tests remain separate evidence; their production integration is not verified by this harness. No current B3 candidate exists to authorize an end-to-end disposable adapter claim from the live graph, and no production authority is implied.

No live driver, model call, transfer, sibling write, production graph write, or release action occurred.

## Portfolio importer header ambiguity correction

The Markdown plan importer previously selected the first dependency column when a recognized table declared multiple aliases (for example `Needs` and `Depends`), silently ignoring the other. It now rejects task tables with duplicate normalized headers or multiple dependency aliases, hashes each rejected row, and excludes row content from the graph. Regression: `test_duplicate_normalized_task_headers_are_rejected_without_row_content` uses conflicting `Needs`/`Depends` columns and asserts rejection plus content non-disclosure.

On the six explicitly authorized local members / seven plans, the corrected importer produced 133 tasks and 156 edges. The graph digest was `4a3555b4bb76bcc84d9f01840c1334dd75d187dd5f00b0bb16982f18eb9c88e3`; Python and Rust I2 briefs agreed on 3 consumers and blockers, and impact agreed on 7 consumers. Queue remained 76 blocked, 57 unknown, and zero candidates, verified-done, or ambiguous. Three existing malformed rows remain digest-only `column_count_mismatch` omissions; the header fix did not make them tasks. The new regression and all 25 `tests/test_portfolio.py` tests passed, and Ruff passed for the importer and test file.

The bounded portfolio manifest decoder also rejects duplicate JSON object keys (rather than inheriting last-key-wins parsing, which could silently replace reviewed membership or roots). `test_duplicate_manifest_keys_fail_closed_before_member_reads` confirms a duplicated top-level `members` key returns an error before any declared plan path is read. On the authorized six-member/seven-plan manifest after this change, the graph digest was `641f93742e07e2c22253df6fadc5cd4aba054232069f131bef0c55fefdf9a865`, with 133 tasks. Python/Rust I2 brief parity held at 3 consumers and matching blockers; impact parity held at 7 consumers.

Semantic alias collision handling now covers task identity (`ID`/`Task`/`Node`/`Work Package`), dependency, status, owner, and deliverable/work-detail headers. The regression `test_duplicate_status_aliases_reject_the_table_without_content` confirms conflicting `Status`/`State` declarations are rejected without exposing either row value. After this change the authorized graph digest is `73f2b0bacbe371f65cc0a192854c5067c9e84bb26143890a8239a6d439027901`; coverage remains 6 members, 7 plans, 133 tasks, 3 digest-only malformed rows. Python/Rust brief and impact parity passes (3 and 7 consumers respectively).

## B3 queue dependency consistency

The Rust queue now cross-checks qualified task `needs`, `unknown_dependencies`, and resolved `depends_on` edges. Missing or contradictory dependency representations go to `ambiguous`, never the candidate queue. Regression `dependency_edges_must_match_the_declared_task_dependencies` proves a task with an undeclared/missing dependency edge is excluded; the unresolved-dependency test supplies `needs` and `unknown_dependencies` consistently. The unified CLI fixture now models a cross-project SDK consumer with a declared `impacts` edge rather than a false cross-plan `depends_on` edge.

Verification: queue tests 11 passed; client tests 3 passed; admission tests 14 passed; portfolio Python tests 27 passed; queue/admission strict Clippy and Python Ruff passed. Authorized graph digest `517f96f3dd14e627b15787e88d9c123d96afc818d79bf242c213188e14bdaa57`: 6 members, 7 plans, 133 tasks; queue 76 blocked, 57 unknown, zero candidates/verified-done/ambiguous. Python/Rust I2 brief parity (3 consumers, same blockers) and impact parity (7 consumers) passed. This consistency guard is a read-only safety measure, not runtime admission authority.

The queue also verifies prerequisites rather than trusting a producer `readiness` label: every resolved dependency of a candidate or verified-done row must resolve uniquely to a task with a `done*`/`complete*` status, passed CI, and current source revision. Otherwise the dependent is quarantined as ambiguous. `candidates_require_verified_completed_prerequisites` proves a completed/current/passed prerequisite remains eligible, then changes the prerequisite to open and proves the dependent leaves the candidate queue. This follows the Python graph producer's blocker rule in `src/ozagia/core/portfolio.py`.

Verified completion now additionally requires a successful terminal status (`done*` or `complete*`) as well as passed CI. Cancelled, failed, rejected, abandoned, skipped, or superseded statuses carrying a contradictory `verified_done` label are ambiguous rather than certified. `non_success_terminal_status_cannot_be_classified_verified_done` covers those six contradictions plus an accepted `Completed after review` row. Checks: `cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check` and `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` (17 passed). On the final fresh authorized graph digest `233f30db7ac8fd501683689071d4d01723589dbc703dd3f67c5bb4dca30a007f`, classification is 0 candidates, 68 blocked, 60 unknown, 0 verified-done, and 0 ambiguous; eight explicit `Implemented` rows remain unknown, not certified.

Qualified task identity components now fail closed too: when the graph supplies plan/local IDs, neither may be empty/whitespace or contain the `:` separator used to build the composite task key. The existing qualified-ID equality check was vulnerable to `p:x` plus `y` colliding with `p` plus `x:y`; those rows now become `ambiguous`, so dependency and admission lookups cannot silently alias their components. `qualified_identity_components_cannot_be_empty_or_contain_delimiters` covers both fields and guards against candidate or verified-done leakage. Checks after the edit: queue format check and queue tests (18 passed); route-policy Rust tests (29 passed). No route-policy caller regression.

Active status parsing now keeps ownership-like annotations non-actionable even when a plan formats them with `/`, `:`, parentheses, or a trailing qualifier. The prior exact-value matcher missed these spellings and could surface e.g. `Running (worker owns task)` as a candidate if readiness claimed it was unblocked. The status prefix is reserved only at a token boundary, so unrelated words sharing a prefix are not automatically active. Regression coverage includes `/`, `:`, parentheses, and `Started by another worker`. Verification: queue format check and 18 queue tests passed; route-policy's 29 tests passed against the same queue eligibility contract. Fresh authorized graph `8f5a65ce76d9ca02cfc504e436410d930cec23ae7e49978dae8bd98b49a9a88d` still projects 0 candidates, 68 blocked, 60 unknown, 0 verified-done, 0 ambiguous, and eight implementation-labeled unknown rows.

Completion parsing now uses the same explicit status-token boundary for both terminal recognition and verified completion, including completed-prerequisite and blocker projections. Near-prefix strings such as `doneish`, `complete_pending`, or `failed-fast` can no longer certify a row, release a dependency blocker, or silently masquerade as a successful/failed terminal state; they become ambiguous. Regression coverage tests those statuses on both a candidate and its prerequisite, while preserving the accepted `Done`, `Complete`, and `Completed after review` forms. The first post-edit run exposed an overlap in `complete`/`completed` prefix ordering; the matcher now accepts either valid token without treating the other as malformed. Final checks: queue format check, 19 queue tests passed, and 29 route-policy tests passed. Current authorized snapshot `cebf264df4e29a5180df123836d545498c6bba1f09404ef88b999524541195a9` remains 0 candidates, 68 blocked, 60 unknown, 0 verified-done, 0 ambiguous.

The read-only queue now accepts only the portfolio producer's dependency-edge states: omitted/empty, `declared`, and `resolved` establish the edge; `unresolved` does not; any other state quarantines its source task as ambiguous. This prevents a future producer value such as `unverified` from silently establishing a blocker relation or making the task appear eligible. `unsupported_dependency_edge_state_is_ambiguous_not_authoritative` proves the declared prerequisite cannot be discarded by an unknown edge state. Checks: queue format check; 20 queue tests; 29 route-policy tests. Fresh authorized snapshot `a696526760cf021804841b8d0d77cb60890b13f770787d597f401cae62fd6084` remains 0 candidates, 68 blocked, 60 unknown, 0 verified-done, 0 ambiguous.

The shared Rust brief/impact/critical-path view parser now applies the same
contract before any relationship traversal: only omitted/empty, `declared`,
`resolved`, or `unresolved` dependency edge states are accepted. Unsupported
states refuse the graph rather than inflating the cross-project consumer set
or silently dropping a dependency in critical-path calculation.
`all_view_projections_refuse_unsupported_dependency_edge_state` exercises all
three shared projections. `cargo fmt --manifest-path
rust/noncore/portfolio-view/Cargo.toml -- --check`, the view tests (12 passed),
and client tests (13 passed) pass. On one fresh authorized graph byte stream
(`f6543f21eae2f9d7042b24da8f33c5ce1f7d4cfa4540de9a712f9fdb0c28cad3`), the
Rust and Python brief agreed on task, owner, blockers, direct consumer and
six transitive impact consumers; Rust and Python impact IDs also agreed. This
is read-only; the queue still has no eligible candidates.

Route preview now delegates candidate eligibility to the same Rust portfolio-queue projection before evaluating MR1 routes. It retains specific malformed-input/refusal diagnostics, then requires the requested task ID to appear in `queue.candidates`; declared `needs` and `unknown_dependencies` are preserved in the serialized projection. Regression `preview_refuses_task_whose_resolved_prerequisite_is_not_verified` supplies a dependent marked `unblocked_unknown` with a resolved edge to an open prerequisite and confirms no preview is produced. This prevents routing preview from bypassing B3's verified-prerequisite gate. It remains a read-only proposal boundary; no candidate is currently eligible in the authorized live snapshot.

The documented Rust `portfolio-preview.example.json` is now a valid `--portfolio-preview` input: it includes a current source pin and complete inquiry evidence. A route-policy CLI integration regression runs this example through the compiled binary, checks the report schema/task ID and no selected route, then runs a false-ready task with an open resolved prerequisite and checks exit 2, empty stdout, and the shared queue refusal diagnostic. Focused verification: `cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check`; `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml` (29 passed); strict route-policy Clippy; queue tests (12 passed); admission tests (14 passed); direct example CLI produced `ozagia.portfolio-route-report.v1`, `selected: null`, `inquiry: common_action`.

The Python MR1 request builder now refuses duplicate occurrences of the requested qualified task ID instead of selecting the first matching row. Regression `test_build_portfolio_preview_rejects_out_of_scope_blocked_and_bad_approval` adds a same-ID current/stale pair and requires an ambiguity error; previously the first current row could be selected. Checks: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py tests/test_capabilities.py` → 16 passed; `.venv/bin/ruff check src/ozagia/eval/route_request.py tests/test_route_request.py` → clean; route-policy Rust tests → 29 passed; strict route-policy Clippy passed. Latest authorized graph digest `d6e405c11f3996bfd55ab3fe32088f150a93ab62f8fc2000d58631faac56ece3`; Rust queue: 76 blocked, 57 unknown, zero candidates, zero verified-done, zero ambiguous. B3 runtime admission and B5 integrated coordinator remain gated; no live dispatch or external writes occurred.

A further current-state offline verification ran after that checkpoint: route-request/evidence/capability tests → 16 passed; route-policy, portfolio-queue, and portfolio-admission tests → 29, 12, and 14 passed; route-policy format check passed; Ruff passed for the route-request builder/tests. On one freshly exported authorized graph (`1a5d56ff4f0da5ee6167fec0babe81bf229edd42c7d643fff09c00526a05217c`), Python and Rust brief/impact agreed on task `ozma-sdk-coherence:interface-intent:T2`, owner, blockers, same-plan consumer, and all six impact consumers; the declared SDK T2 → Ozagia O2 `impacts` edge was present and distinct from dependency edges. The same export's queue remained 76 blocked, 57 unknown, zero candidates/verified-done/ambiguous. No additional implementation was justified by this audit; no production writer, active claim, dispatch, or sibling write was exercised.

Latest continuation audit: authorized graph export `473916cbb408b398582ed2506fafa39c5ac1234118a630e4445e3fa8512c4afa` has 6 members, 7 plans, 133 tasks, 156 edges, 3 digest-only rejected rows, 1 unresolved link, and no omissions or ambiguous IDs. Python and Rust brief/impact projections on the same graph bytes agree on snapshot, SDK T2 identity/owner/blockers, brief consumer, and all impact consumers. Rust queue: 76 blocked, 57 unknown, zero candidates, zero verified-done, zero ambiguous; all 133 CI states unknown. Reruns: preserved B4 lost-edit-reply and route-request canaries → 2 passed; `OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-final-b5-tests .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py` → 18 passed. These validate scripted native/edit and existing Python-runner lifecycles, not a composed production coordinator. No new implementation was justified; B3/B5 still need an eligible authorized task and accepted B2 journal + host-lease/G2 authority binding.

B1 regression coverage audit: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py` → 27 passed. The inspected tests directly cover dirty/stale source pin readiness, stale CI, revoked-scope filtering before member reads and hidden-name non-disclosure, dependency cycles, missing member/plan omissions, repeatable import, shared brief/impact snapshot, CLI JSON/text parity, and non-dependency `impacts` edges excluded from dependency cycle/critical-path computation. No concrete B1 regression gap was exposed. An initial invocation named nonexistent `tests/test_portfolio_cli.py`; repository glob confirmed the sole portfolio test file is `tests/test_portfolio.py`, which was then run successfully. Latest graph/queue and B4/B5 canary evidence immediately above remains current; B3/B5 production admission remains gated.

Current-source B4 native-agent checks: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py::test_native_eval_delivers_receipt_after_allowed_edit_batch tests/test_harness_native.py::test_native_eval_runs_only_the_fixed_developer_suite tests/test_harness_native.py::test_interrupt_during_tool_call_is_recorded_and_never_retried tests/test_harness_native.py::test_plain_mode_fixes_the_bug_and_ends_on_content` → 4 passed. These prove scripted allowed transactional edit plus verification receipt, fixed test-suite boundary, uncertain interrupted tool-effect recording without retry, and a basic read/edit/test/final answer loop in an isolated fixture repository. Current test file has no explicit reviewer or checkpoint acceptance; therefore B4's required checkpoint/review lifecycle is still unproven. The prior-branch lost-edit-reply canary is separate and does not substitute for current-source B4 review acceptance. No live model/driver was used.

B4 acceptance boundary audit: `ProjectRunner` records a separate test-exit receipt, checks the candidate did not change during verification, binds the receipt to an owner-approved verifier digest, and gates dependent work on that receipt. Existing `tests/test_project_runner.py` exercises frontier advancement and restart, policy approval, out-of-scope edits, failed verification, no-change refusal, pause/reconcile, and retry behavior. It does not demonstrate a distinct reviewer or a review/checkpoint acceptance step; the native-agent tests also have no reviewer/checkpoint assertions. I did not infer a safe implementation from that absence: a verifier/reviewer identity contract needs to be supplied by the B4/B5 integration owner, and changing the current runner's established signed-executable policy without that contract risks creating duplicate or ambiguous acceptance authority. No reviewer, checkpoint, production writer, or live worker was invoked. This is a concrete remaining pilot gate, not completion evidence.

`tests/test_project_runner.py` current-source offline run → 8 passed. This confirms the runner lifecycle cases above against the current branch; no distinct reviewer/checkpoint behavior is asserted by those tests.

Rust B3 adapter regression: `prepare_claim` now requires the supplied `TaskAddress` plan and source-local task components to match the unique `GraphTaskIdentity` row, in addition to its already-checked qualified ID and project. This closes a consumer-visible mismatch where the same qualified `task_id` could be paired with a different plan/local-id in the serialized B2 address and thus claim under the wrong namespace. `admission_refuses_task_address_components_that_do_not_match_graph_row` covers each mismatch and proves no wire event is emitted. Checks after the change: `cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check`; `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml` → 15 passed; strict adapter Clippy passed; portfolio-queue tests → 12 passed.

Current external B2 claim-check command initially failed all six cases before any journal assertion: its hardcoded synthetic graph lacked B1 source/CI facts and used unqualified IDs, so `approved()` found no candidates and `preview`/`claim` unwrapped `None`. To distinguish fixture drift from journal behavior without modifying the external checkout, copied the harness into `/tmp/ozagia-claim-check-current`, changed its graph to include qualified IDs, current source pins, known CI, and plan/local IDs, and pointed Cargo dependencies at the current sibling crates. `TMPDIR=/tmp cargo test --offline --locked --manifest-path /tmp/ozagia-claim-check-current/Cargo.toml` → all 6 cases passed: race/restart, expired-overlap replay, live claim fencing, preview preserving active conflicts, preview required, cancellation fencing and lost-reply idempotency. Added a second `/tmp`-only integration test implementing `portfolio_admission::ClaimJournal` over the external `FileJournal`; `admit` appended the actual `QualifiedClaim`, a simulated lost reply followed by exact retry replayed one record, cancellation fenced the old commit, a newer generation committed, and repeated commit was deduplicated. Combined final check: disposable manifest tests → 7 passed (6 journal tests + 1 adapter/journal join). This proves the B3 adapter/B2 journal contract composition in a synthetic offline fixture, not a trusted approval issuer, production journal durability, host lease, or dispatch path. Original external files remain untouched. Current authorized graph `bc3e1c4d81d6ed4a61c244916f399a655172c816253a69188f3c009f061dad22`: 133 tasks; queue 76 blocked, 57 unknown, zero candidates/verified-done/ambiguous, so no authorized live/pilot task can proceed. Durable B2 production authority and B3/B5 integration remain open.

Latest authorized export used for the gate check: `2277d8dc037f390c2284df616fb39fd3b4d76781d3535011e2c7f187304bf614`, with 133 tasks, 6 members, 7 plans, 3 rejected rows, no omissions/ambiguous IDs, and 1 unresolved link. Its queue remains 76 blocked, 57 unknown, zero candidates, zero verified-done, zero ambiguous. Source pins remain 55 dirty and 78 stale; all 133 CI states unknown. End-to-end admission remains blocked; no live route or dispatch was performed.

B5 policy safety fix: policy approval now rejects a worker and verifier whose owner-approved executable bytes have the same SHA-256, preventing accidental direct self-verification under two path names. `test_policy_refuses_identical_worker_and_verifier_bytes` checks equal bytes are refused and distinct bytes pass the role-separation check. A command-entrypoint regression now proves `approve` emits no authorization event for identical bytes and reaches authorization for different pinned bytes. Verification after the edit: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_project_runner.py` → 10 passed; `.venv/bin/ruff check src/ozagia/harness/project_runner.py tests/test_project_runner.py` → clean. The first entrypoint-test invocation failed at the policy file's required owner-only permission check; the fixture was corrected to chmod the temporary policy `0600`, after which the test passed. This only enforces distinct executable artifacts; it does not establish organizational independence, reviewer judgment, or B5 coordinator composition. No live runner was invoked.

Current authorized queue refresh after the B5 safeguard: snapshot `18f053dd8f5b2c2d7909b655e9c4b86a9c3367b83f1a969eb443ccf316f7e4a9`; 6 members, 7 plans, 133 tasks, 156 edges, 3 rejected rows, 1 unresolved link; 76 blocked, 57 unknown, zero candidates/verified-done/ambiguous, and all 133 CI states unknown. No real task can be admitted from this snapshot. The B5 same-executable check runs in the policy approval path before `project.runner.authorization` is appended. No trusted cross-party review or lease authority is inferred from distinct executable hashes.

Fresh-reader restart regression: `test_runner_advances_native_frontier_and_pins_receipts` now reopens `OutcomeStore` from the same on-disk state directory after completion, checks the replayed cursor and all task/milestone states, then runs a newly constructed `ProjectRunner` with an execution callback that fails if called; the recovered runner returns `complete` without replaying work. Verification after the edit: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_project_runner.py` → 10 passed; `.venv/bin/ruff check src/ozagia/harness/project_runner.py tests/test_project_runner.py` → clean. This is a fresh Python journal reader, not the required distinct Rust/terminal/web client resuming directly from the same journal. Rust portfolio CLI currently consumes graph snapshots only. B5 second-client journal integration remains open.

Current-source B4 lost-edit-reply regression: `test_transactional_edit_lost_reply_refuses_repeated_effect` applies a real transaction, injects `KeyboardInterrupt` after durable edit but before the native tool reply, then retries the same stale edit request. The transaction refuses the repeat and the already-applied bytes remain unchanged. Focused checks after the test edit: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py::test_native_eval_delivers_receipt_after_allowed_edit_batch tests/test_harness_native.py::test_transactional_edit_lost_reply_refuses_repeated_effect tests/test_harness_native.py::test_interrupt_during_tool_call_is_recorded_and_never_retried tests/test_harness_native.py::test_plain_mode_fixes_the_bug_and_ends_on_content` → 4 passed; `.venv/bin/ruff check tests/test_harness_native.py src/ozagia/harness/search_fulfillment.py` → clean. This validates lost-reply reconciliation by refusing stale reapplication; B4 checkpoint/reviewer acceptance remains unproven.

Current-source B4 repair workflow canary: `test_native_agent_repairs_after_failed_developer_tests` now calls the actual bounded `developer_tests()` runner against its isolated Git fixture. Its first `unittest discover` run fails on the intentionally broken implementation, the scripted transactional edit changes the implementation, and the second real sandboxed suite passes; the test checks both outputs/receipts, ordering, and final bytes. This supersedes the earlier callback-simulated test statuses. Full `tests/test_harness_native.py` after the change → 67 passed; `.venv/bin/ruff check tests/test_harness_native.py` → clean. Review and checkpoint acceptance remain unproven; no live model provider, reviewer, or external write was used.

A disposable `/tmp/ozagia-b2-admission-probe` verified the current `portfolio-admission::ClaimJournal` wire mapping to the external B2 `FileJournal`: one approved current-pinned fixture produced a typed `QualifiedClaim`, exact retry was deduplicated, and reopening/replaying recovered the qualified owner and paths. The same journal probe refused a second overlapping path set with `Claimed` and accepted a disjoint path set. Run (fresh private state per run): `mkdir -m 700 -p /tmp/ozagia-b2-admission-probe/state-r2 && TMPDIR=/tmp cargo run --offline --manifest-path /tmp/ozagia-b2-admission-probe/Cargo.toml -- /tmp/ozagia-b2-admission-probe/state-r2`. The harness explicitly converted the two crates' distinct `TaskAddress` types and used a mode-0700 private journal directory. This is adapter serialization/API, overlap, and disposable replay evidence only; it does not promote the sibling journal to production authority, create a host lease, prove crash safety beyond its existing contract tests, or authorize a real task. The temporary harness remains outside the repository.

Fresh B2/B3 regression pass: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_route_request.py tests/test_route_evidence.py tests/test_capabilities.py` → 43 passed; `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` → 12 passed; portfolio-admission → 15 passed. Fresh authorized B1 snapshot `7f872ef5ce1cf1c9c35cff7d00ab3c9b9a071e85e8dba90fc0a3ae057d9734f2`: 6 members, 7 plans, 133 tasks, 156 edges, 3 rejected rows, 1 unresolved link, 0 omissions; queue 76 blocked, 57 unknown, 0 candidates/verified-done/ambiguous, all 133 CI states unknown.
Fresh B1 two-client parity on that exact snapshot: Python and Rust `brief` and `impact` agreed on qualified SDK task `ozma-sdk-coherence:interface-intent:T2`, owner `Ozagia + SDK`, blocker list, same-plan brief consumer, and all six impact consumers. The parity assertion also required both Rust outputs' snapshot field to equal the Python graph's `snapshot_digest`.

## Rust B5 journal work projection

Added `ozagia-portfolio work INTENT_ID < outcomes/journal.jsonl` to the Rust portfolio client. It verifies the complete canonical Python outcomes journal chain, then projects supported intent revisions, added work, ordinary transitions, interruption events, and generic attempt starts/finishes into a stable work list with per-item last sequence, revision pin, stale marker, cursor, and verified head hash. Output labels itself `read_only_projection`; it grants no acceptance or dispatch authority. Unknown work/attempt lifecycle schemas fail closed. This is bounded, not a full port of the Python reducer; workflow branch and cancellation-request projections are not represented.

Evidence: generated an actual journal by executing `ProjectRunner.tick()` once against its offline temporary Git fixture. The Rust output projected the completed first task alongside queued second task and milestone at cursor 10. Reopened an independent `OutcomeStore`, then confirmed projection bytes were identical. Revised the intent and verified the older task pin was marked stale at cursor 13. Separately, a minimal real `OutcomeStore` fixture showed queued→running projection at cursor 3. Mutating a journal payload without resigning was rejected with exit 2 and empty stdout (`journal record hash mismatch at line 2`). Projection replays the complete journal from stdin; it has no persisted mutable projection state.

Checks after the final source edit: `cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check`; `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` (5 passed); `TMPDIR=/tmp cargo clippy --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml --all-targets -- -D warnings` (passed); real-journal CLI projection and tamper-refusal smoke (passed).

## B5 projection reducer parity hardening

The Rust client README now includes `cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- work 'intent:qualified-id' < .ozagia/outcomes/journal.jsonl` for the bounded read-only projection. This client reads and replays the verified journal; it is not yet a coordinator resume/acceptance implementation.
The same command now includes current `queued`/`running` attempts in an `attempts` array, qualified by work ID and carrying attempt revision/hash and last event sequence. A real Python `OutcomeStore.queue_attempt` journal projected attempt `attempt-open` at cursor 6 as queued on its exact revision; the existing queued→started→finished Python journal canary removes the terminal attempt from that current-attempt view. This remains a read-only view, not a claim resume protocol.

A source-level parity audit found two projection hazards: arbitrary but correctly hash-chained work transitions could be shown as state, and unsupported workflow work-closure events could be skipped. Rust projection now enforces the canonical ordinary work transition matrix, validates interruption cause/source/revision and active-attempt identity, checks attempt revision pins and claimable states, supports queued-attempt→start→finish histories, validates revision counters and terminal attempt envelopes, and refuses all unimplemented work-affecting event families (including workflow branch selection, cancellation, study skip, and preclaim failure). `stale` now also reflects an explicit work stale state, not only a revision mismatch. Unit regression checks reject a correctly resigned but impossible queued→completed transition, an unimplemented cancellation lifecycle, and confirm queued-attempt completion.

Fresh offline `ProjectRunner` journal replay after the fix returned cursor 13 with stale statuses after intent revision; mutating a work title without resigning remained refused with exit 2 and empty stdout. Final Rust verification after queued-attempt coverage and revision/terminal-envelope hardening: `cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check` passed; `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` → 7 passed; strict Clippy passed. Actual queued-attempt journal smoke projected completion successfully; a resigned invalid timeout on queued work was refused by regression, and tamper smoke retained exit 2 / empty stdout. Python runner regression remains 11 passed from its latest run before these Rust-only changes.
A fresh disposable `OutcomeStore` fixture also emitted an actual `attempt.queued` → `attempt.started` → `attempt.finished(succeeded)` sequence. Rust projected that lifecycle to `completed` with no projection error, independently confirming the synthetic hash-chained unit case against Python's serializer/reducer event shapes.


## Rust semantic revision hash canary

The bounded work projection now recomputes each intent revision hash from exactly the Python reducer's semantic fields (`schema`, intent/revision/parent, requested outcome, criteria/context, project, interpretation, principal, conversation, reason), excluding record metadata and request fingerprint. Regression uses a canonically hashed revision and mutates semantic meaning while preserving the original revision digest; projection refuses it. Actual Python `OutcomeStore` journals with work lifecycle and queued-attempt lifecycle passed the Rust projection at cursors 6 and 8 respectively. Rust formatting, 7 unit/CLI tests, and strict Clippy passed.

## Fresh bootstrap gate snapshot

Current authorized read-only export: `.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json` → snapshot `585a5704a29c758a24b3397d0d67f6985ab8e239572599e4535622893c7d01c6`, 6 members, 7 plans, 133 tasks, 156 edges, 3 rejected rows, 1 unresolved link, 0 omissions, 0 ambiguous task IDs, and all 133 CI states unknown. Rust queue projection over the exact export: 76 blocked, 57 unknown, zero candidates, zero verified-done, zero ambiguous. This is not an eligible B3 dispatch frontier.
B1 exact-snapshot parity canary over that export: Python `core.portfolio.brief` and `impact` and Rust client `brief` and `impact` agree on SDK task `ozma-sdk-coherence:interface-intent:T2` and snapshot digest, task owner `Ozagia + SDK`, both blockers, one same-plan consumer, and the same six impact consumers. The source graph contains the declared `kind=impacts` edge from that SDK task; it remains distinct from dependency relations. Assertions passed from the one captured `/tmp/ozagia-current-portfolio.json` input.
B1 critical-path parity canary on a newly exported graph: Python graph `critical_path` and Rust `critical-path` output exactly match for snapshot `d9dd38b36c35209a251000fb45c93ea76a238623abd0fc8e59e9dbf65df3663a`; both report the same 13 qualified steps and `partial` state with unresolved dependencies. Exact equality assertion passed against one captured graph input. This proves parity for the current real snapshot, not a complete dependency DAG.
B0 repeat-import canary on the current explicit local manifest: two consecutive `ozagia portfolio graph --manifest .ozagia/portfolio.json --json` executions were byte-decoded JSON-equal and shared snapshot `5f2cad3665833cd8e2f3c50db4472961b05220182630dd4e8bf6eb3262bef3aa` (6 members, 7 plans, 128 tasks, 149 edges, 3 rejected rows, 1 unresolved link, zero omissions). The current tree differs from earlier snapshots because authorized plan sources changed; no source was written. On the captured current graph, Rust/Python critical-path objects match exactly (partial, 13 steps), and Python/Rust SDK brief and impact projections agree on task/blockers/brief consumer and all six impact consumer IDs. Rust may omit empty optional task fields in the brief, so field parity was checked after normalizing absent/empty fields. Existing importer regressions already assert repeat-load equality and preserved unknown dependencies; no importer defect was found.
B0 coverage audit found that the previous top-level `omissions` count covered only unreadable/invalid manifest inputs; a readable, explicitly declared narrative-only plan could contribute zero tasks without an explicit coverage signal. Each readable plan now reports `task_count` and `coverage_state` (`tasks_imported` or `no_tasks_recognized`), with aggregate `counts.plans_without_tasks`. Regression uses one structured plan plus one readable narrative-only plan and asserts one zero-task plan. Missing/unreadable plans remain represented as member omissions and are not conflated with readable zero-task plans.

Coverage-field compatibility checks: updated Python graph snapshot `64fe2b677067983e0835dd136eb550e4b13f5c345378936f680cd9d940e6017a` flowed through Rust portfolio-client brief/impact/critical-path and Rust queue CLIs. Existing Rust consumers ignored the additive plan fields and preserved the same pinned snapshot; queue remained 0 candidates, 76 blocked, 52 unknown, 0 ambiguous. The admission preview CLI refused the attempted current SDK T2 approval before stdout because its submitted source-revision vector differed from the graph's current vector (`SourceRevisionsChanged`, exit 2); no claim/journal call exists in this CLI. Rust queue tests (12), admission tests (15), and strict admission Clippy passed. This confirms schema compatibility and fail-closed stale-scope handling, not successful admission.

Durable offline parity regression added as `test_rust_python_parity_for_snapshot_brief_impact_and_critical_path`: it builds an SDK dependency DAG plus a separate consumer repository connected only by a declared `impacts` edge, exports one graph byte string, and invokes the Rust brief/impact/critical-path CLI against those exact bytes. It checks matching snapshot, qualified owner/blockers, same-plan dependency consumer, cross-project impact consumer IDs, and matching critical-path object, including that the impact edge is not a dependency. Verification: focused Python regression passed; Ruff clean; Rust portfolio-view tests 11 passed and portfolio-client tests 9 passed.
Rust portfolio-queue regression `additive_plan_coverage_fields_do_not_change_queue_projection` adds per-plan `task_count`/`coverage_state` and top-level `plans_without_tasks` to a graph and proves snapshot binding and every queue category are unchanged. Final targeted verification: queue Rust tests 12 passed; Python B1 parity plus zero-task coverage tests 2 passed; Ruff clean.

B5 stale queued-attempt pin canary: the Rust projection now marks both superseded work and a queued attempt bound to it as `stale: true`; an `attempt.started` event on that pin is rejected. A disposable Python `OutcomeStore` journal with submit → add work → queue attempt → revise intent projected at cursor 5; work state was `stale`, the queued attempt remained visible as historical state, and both were flagged stale. The same ordering and stale-start refusal are covered in the Rust regression. The external test journal was `/tmp/ozagia-revision-after-queue.jsonl` and was not committed.

Current-source B1 portfolio regression: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py` → 27 passed. Coverage in this test module includes dirty/stale source pins, stale/unknown CI, scope revocation before member reads and hidden-name non-disclosure, cycles, missing members/plans, repeatable import, brief/impact shared snapshot, and declared impact relations excluded from dependency calculations.

Current-source offline B4 boundary check: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_project_runner.py tests/test_harness_native.py::test_native_eval_delivers_receipt_after_allowed_edit_batch tests/test_harness_native.py::test_native_eval_runs_only_the_fixed_developer_suite tests/test_harness_native.py::test_interrupt_during_tool_call_is_recorded_and_never_retried tests/test_harness_native.py::test_plain_mode_fixes_the_bug_and_ends_on_content` → 15 passed. The full native suite has separate scripted repair and lost-edit-reply regressions recorded above. The integration still lacks a distinct reviewer response bound to current evidence; verifier identity is not reviewer authority. B6 is explicitly operator-approved and cannot proceed under this task's no-live-transfer/no-external-write constraints.

The unmodified external command `TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml` currently fails all six tests before journal assertions because its old unqualified/synthetic graph yields no B1 candidate and the fixture unwraps `None`. I did not change the external checkout. Its previous disposable-current copy, `/tmp/ozagia-claim-check-current`, still passes the B2 join test plus all six journal contract cases against the current sibling crates (7 passed total). That adapted fixture is valid offline B2 API/serialization/replay evidence, not current production journal authority or an authorized runtime claim.

Fresh verifier immutability canary: `test_verifier_mutation_is_not_accepted_as_verified_candidate` runs the project runner against an isolated Git fixture whose verifier reports success but mutates the candidate. The runner records a failed attempt without attaching passing evidence; the next tick blocks because the workspace no longer matches the last verified candidate. Verification after the test edit: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_project_runner.py` → 11 passed; `.venv/bin/ruff check tests/test_project_runner.py` → clean. This tests refusal and reconciliation boundary; it does not prove the verifier executable is isolated from the checkout or establish independent review authority.

Latest authorized graph and projection refresh: `.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json` produced snapshot `3e92db87fc11ddef84694736e679b7649f9b2606b9a09c575b90d21a9271ff68` (6 members, 7 plans, 133 tasks, 156 edges, 3 rejected rows, 1 unresolved link, 0 omissions). Rust queue projection: 76 blocked, 57 unknown, 0 candidates, 0 verified-done, 0 ambiguous; all 133 CI states unknown. Python and Rust SDK task `ozma-sdk-coherence:interface-intent:T2` brief/impact projections over those exact graph bytes agreed on snapshot digest, task identity/owner/blockers, same-plan brief consumer, and all six impact consumers. Explicit Rust/B5 admission remains unavailable because the queue has no eligible candidate; no dispatch or authority was inferred.

Read-only Rust outcomes journal inspection added to `portfolio-client` as `journal < outcomes/journal.jsonl>`. It reads Python canonical JSONL and enforces record/payload size and structural bounds, exact envelope fields/schema, known v1 event vocabulary, validated envelope field shapes, contiguous sequence, canonical bytes, derived record ID, hash syntax and SHA-256, and chain continuity; it reports cursor/counts/head only. It deliberately does not apply event-specific payload validators, mutate/recover torn journals, or project task lifecycle state. `cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check`; `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` → 5 passed (2 unit, 3 CLI); strict `cargo clippy --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml --all-targets -- -D warnings` → clean. Unit cases cover malformed IDs/timestamps/events/hashes, tampering, torn tails, noncanonical JSON and sequence gaps. Cross-language CLI check used a Python `OutcomeStore` fixture with two actual records; Rust reported cursor 2, two records, one intent, both event counts, and 64-character head hash. A modified journal copy exited 2, emitted zero stdout bytes, and reported `record hash mismatch at line 1`. This verifies a Rust read-only envelope/cursor inspector against current Python journal bytes, not a second-client task-state reducer or the required B5 restart/resume acceptance. B5 remains open.

## Remaining end-to-end coordinator gate


The existing offline B5 split-runner lifecycle tests were rerun from this checkout: `OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b5-tests-state .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py` → 18 passed. Coverage includes serialized dependency dispatch, disjoint worker checkouts, pause/resume, controller restart, kill during parked verification, dispatch-loss no-relaunch, stale verifier-input refusal, and recovery between evidence append and attempt finish. This verifies the existing Python `OutcomeStore` runner surface only; it does not bind that runner to the Rust B1 queue or disposable B2 journal.

Current B1 CLI parity was rerun after the latest branch-local evidence commit using one freshly exported graph (`5fd4d78fc943819148e93a7e6bd99af7cb1503ef299d916b402ed45a5ec5ee0a`). Python `brief`/`impact` and Rust `portfolio-view brief`/`impact`, all against those exact graph bytes, agreed on the snapshot digest, SDK source task `ozma-sdk-coherence:interface-intent:T2`, owner `Ozagia + SDK`, blockers, one same-plan brief consumer, and six impact consumers including Ozagia O2/O4 and I5. The source relation is the graph's declared `impacts` edge; it is not treated as a dependency. The parity assertion exited successfully.
The B3/B5 exit remains unproven for specific reasons. The latest authorized portfolio export used for B1 parity has digest `5fd4d78fc943819148e93a7e6bd99af7cb1503ef299d916b402ed45a5ec5ee0a` (133 tasks, 6 members, 7 plans, 3 rejected rows, 1 unresolved link, no omissions or ambiguous IDs). Its Rust queue projection reports 76 blocked, 57 unknown, zero candidates, zero verified-done, and zero ambiguous; 55 task sources are dirty, 78 stale, and all 133 CI states unknown. A second export about one minute later differed only in dirty digests for the local Ozagia and OzmaOS checkouts and consequently produced snapshot digest `2da7e0afdc215ab2c5f99abc1bb32a5d3c718e387d00044532d4e04bf96fdb6d`; task and queue counts remained unchanged. This is expected evidence of concurrent local checkout edits, not repeat-import determinism proof. Python/Rust parity claims above refer only to the first export and that exact digest. Thus `portfolio-admission` cannot exercise a real graph-derived task. Its approval/G2 booleans are caller assertions and its CLI intentionally performs no append. The external B2 `FileJournal` is explicitly a disposable contract, not a production writer; the in-repo B1 graph and Python `OutcomeStore` remain separate authorities. No accepted event/schema bridge defines one coordinator owner across those authorities, and no G2-approved host is available to bind journal claims to the SDK's authoritative workspace lease. Consequently a durable pause/steer/resume/revoke/reconcile flow and B5 second-client restart cannot be responsibly composed here. Do not infer that passing Python runner tests or the disposable typed binding closes those gaps. Continue with offline fixtures only until an eligible authorized candidate and accepted B2/host-lease/G2 interface exist; then prove one-owner admission, independent progress, uncertain-effect reconciliation, restart resume, and independent verification end to end.

Verification after this change: route-policy 28 tests passed, portfolio-queue 12 tests passed, and route-policy `cargo fmt --check` passed. Preserved B4 lost-edit-reply/reconcile and route-request canaries also passed against current sources (one each, scripted/offline). No live driver or active transfer ran.

After the prerequisite gate and the broadened check for all non-blocked readiness states, authorized graph digest `7c475edf2cb44896863321e2215eff8a799fe5a5586ec023733f765bea7611cc`: 6 members, 7 plans, 133 tasks. Queue: 76 blocked, 57 unknown, zero candidates, verified-done, or ambiguous. Python/Rust I2 brief parity held at 3 consumers and identical blockers; cross-project impact parity held at 7 consumers. Commands: `cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check`; `cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml`; `cargo clippy --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml --all-targets -- -D warnings`; corresponding locked offline client/admission tests and strict admission Clippy; `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py`; `.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py`. Results: queue 12, client 3, admission 14, Python 27 passed; Clippy, formatting, and Ruff passed.

## Current authorized portfolio projection refresh

The explicitly authorized `.ozagia/portfolio.json` graph was exported at this
refresh with snapshot `9dd86fd10143a9396bba4be730a7f8885a741661a9f77d4b2b37a1ea5a5e18ff`:
6 members, 7 plans, 128 tasks, 149 edges, 3 rejected rows, 1 unresolved link,
0 ambiguous task IDs, 0 omissions, and 0 plans without recognized tasks. All
128 CI states remain unknown. The Rust queue projected the same snapshot as 76
blocked, 52 unknown, 0 candidates, 0 verified-done, and 0 ambiguous. The 55
dirty and 73 stale source-revision rows are not runnable readiness evidence.
The earlier 133-task / 57-unknown snapshots above are historical exports from
an earlier state of the local plan sources, not contradictory projections of
one graph. Plan coverage details now appear on each of the seven plans and are
ignored by Rust queue categorization; Rust regression
`additive_plan_coverage_fields_do_not_change_queue_projection` verifies that
adding `task_count`, `coverage_state`, and `plans_without_tasks` does not alter
the snapshot binding or any queue category. That test plus the Python/Rust B1
brief/impact/critical-path parity and zero-task plan coverage tests passed in
the focused run above. The current queue has no candidate, so B3 admission and
dispatch remain gated; no task was claimed.

### Verification for this graph refresh

After documenting the graph and queue projection, focused checks were rerun:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py::test_rust_python_parity_for_snapshot_brief_impact_and_critical_path tests/test_portfolio.py::test_explicit_readable_plan_with_no_recognized_tasks_is_counted` → 2 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` → 13 passed across four suites.
- `.venv/bin/ruff check tests/test_portfolio.py` → clean.

The live graph/queue projection itself was run read-only: Python exported the
explicit local manifest to `/tmp/ozagia-bootstrap-current-graph.json`; the Rust
queue CLI consumed those exact bytes and wrote its projection to
`/tmp/ozagia-bootstrap-current-queue.json`. Temporary files are not committed.

A subsequent live B1 parity canary freshly loaded the authorized manifest and
fed one canonical JSON byte string to Python and Rust `brief`/`impact` clients.
For SDK task `ozma-sdk-coherence:interface-intent:T2`, both clients matched
snapshot `785a958cd9fab7567dddd02c044cdec5670eb596da8f2dacbbbc44b508b43cf1`,
owner `Ozagia + SDK`, blockers `I1` and `T0`, and same-plan brief consumer `T3`.
Both impact projections returned the same six consumers, including Ozagia O2,
O4, and I5. Assertions passed; this fresh export has a different digest from
the earlier queue-count refresh because the local source snapshots changed
between reads. Both runs are read-only and use their own pinned graph bytes.

## Rust client intent lifecycle parity

The Rust `portfolio-client work <intent-id>` projection now tracks canonical
intent states (`accepted`, `running`, `waiting_decision`, and terminal states)
in addition to work and attempt state. It validates transition source/target
pairs against `src/ozagia/core/outcomes/records.py`, rejects intent revisions
after terminalization, and refuses work creation, queued attempts, or direct
attempt starts after an intent becomes terminal. Work creation remains valid
while waiting for a decision, matching the canonical store; attempt starts
remain limited to accepted/running intents. It returns `intent_state` in the
read-only JSON projection. This closes a consumer-visible mismatch where the
prior Rust reducer could show a terminal intent's queued work as live.

Focused verification after the final source and test edits:

- `cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check` → clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` → 11 passed (8 unit, 3 CLI).
- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py::test_rust_python_parity_for_snapshot_brief_impact_and_critical_path tests/test_portfolio.py::test_explicit_readable_plan_with_no_recognized_tasks_is_counted` → 2 passed.
- `.venv/bin/ruff check tests/test_portfolio.py` → clean; Rust changes are covered by Cargo formatting/tests.

A real offline Python `OutcomeStore` canary submitted and cancelled
`intent-canary`; the Rust CLI projected `intent_state=cancelled`, cursor 2, and
no work items from the exact generated JSONL bytes. The temporary store was
isolated under a `TemporaryDirectory` and removed on exit. This verifies
cross-language replay for the newly added intent transitions, not coordinator
recovery or execution.

Rust continues to be a deliberately bounded read-only projection, not a full
Python outcomes reducer or coordinator authority.

## B5 conflicting task scope policy validation

Unattended runner approval now validates task path scopes against the
journal-backed work dependency DAG before it writes the policy authorization
event. Equal paths and ancestor/descendant scopes overlap; unordered overlap
refuses approval. One-way direct or transitive dependency order permits the
scope, while a cycle containing both tasks does not count as safe ordering.
The validator also refuses policy task IDs absent from the inspected journal
work set. `approve` invokes it against the inspected journal work before
appending the authorization event, and the split scheduler only consumes this
approved task configuration; no second scheduler-side interpretation of paths
was added. This is deterministic policy safety for the existing project-local
runner; it is not a global cross-project lock or lease.

Regression coverage includes unordered identical and nested path overlap,
direct and transitive ordering, cycle refusal, and the command entrypoint's
no-authorization-on-overlap behavior followed by successful authorization
when the journal DAG is ordered.

Verification after the final source/test edits:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_project_runner.py tests/test_split_project_runner.py` → 32 passed.
- `.venv/bin/ruff check src/ozagia/harness/project_runner.py tests/test_project_runner.py tests/test_split_project_runner.py` → clean.

## B5 dependency-ordered overlapping split writers

A new offline `SplitProjectRunner` fixture gives the existing dependent task
the same `source.py` path as its predecessor and two inference slots. While
the first writer's verifier is running, the dependent writer has not started.
After the verifier passes, the dependent checkout is seeded with the first
writer's verified bytes before its own edit runs. The observed bytes are
asserted inside the dependent callback; its own resulting edit is separately
asserted. This proves same-path writers are scheduled serially only through
completed prerequisite verification, then composed from the verified
candidate—not merely ordered at policy approval.

Verification after the test edit:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_dependency_order_serializes_overlapping_split_writers` → 1 passed.
- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py tests/test_project_runner.py` → 33 passed.
- `.venv/bin/ruff check src/ozagia/harness/project_runner.py src/ozagia/harness/split_project_runner.py tests/test_project_runner.py tests/test_split_project_runner.py` → clean.

This is still a project-local fixture and controller, not the portfolio-wide
B3 journal binding or production SDK worker lease.

## B5 parallel disjoint worker isolation regression

Added an offline `SplitProjectRunner` regression with two ready, dependency-
independent tasks and non-overlapping path allowlists. The fixture proves both
inference callbacks enter concurrently, each receives a distinct detached
checkout, each writes only its assigned file, and the protected baseline
checkout remains unchanged while two attempts are parked for verification.
The existing verifier-slot limit remains enforced (one verifier launch with
`verifier_slots=1`). The full existing split-runner module also exercises
parallel slot caps, dependency gating, restart after controller SIGKILL,
verifier dispatch loss, raw candidate drift, pause, repair eligibility, and
resume between evidence and attempt finalization.

Verification after the test edit:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py` → 19 passed.
- `.venv/bin/ruff check tests/test_split_project_runner.py` → clean.

This demonstrates isolated disjoint writes and scheduling in a synthetic
owner-approved local runner fixture. It does not prove conflicting writes are
serialized by a portfolio-wide durable coordinator, an independent second
client can resume directly from the same journal, or B3 admission/host lease
authority is integrated. Existing runner task scheduling is project-local and
requires an operator-approved policy and hard quota window; it must not be
mistaken for portfolio G2 approval or a production worker transfer.

## B4 offline agent-to-checkpoint-and-review integration

Added a deterministic end-to-end regression in the native-agent test module. A
loopback scripted provider fixes the deliberately broken calculator in an
isolated disposable Git repository using the real transactional edit tool; the
existing fixed developer test command runs inside that interaction. The test
then commits the resulting candidate inside the fixture and sends that exact
base..head range through `code_review.review_range`. Two named scripted
reviewers pass separate finding objects to `run_injected_reviews`; the merged
packet records their agreement while leaving `truth_assessed=false`. The
fixture asserts changed bytes, recorded test interaction, clean review
preflight, checkpointed diff, and unverified review semantics. No live model,
external checkout, or production write is involved.

Verification after the test edit:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py tests/test_project_runner.py` → 79 passed.
- `.venv/bin/ruff check tests/test_harness_native.py tests/test_project_runner.py` → clean.

This closes the scripted B4 sequence through inspect/edit/test/checkpoint and
deterministic review plus an injected reviewer fixture. It does not establish
independent human/org review, verified model-review correctness, interruption
recovery in this same entire journey, multiple concurrent native workers,
B3 authority, or B5's two-worker conflict serialization/stale verification and
second-client restart/resume. The existing `ProjectRunner` remains a distinct
owner-approved serial controller. Those claims still require accepted reviewer
identity and B2/B3 journal/coordinator integration; do not infer them from this
fixture.

## Current B1 declared-versus-observed source pins

The latest explicit-manifest audit sample, taken before this report refresh,
reported snapshot
`d4366993334420886daf3172b757956d0244d41a1cfff8af87ec36aed19427ef`, six
members, seven plans, and 128 task rows. The importer pins Git head, dirty
content digest, and each declared plan digest separately. Five member HEADs
differ from their manifest revisions; the remaining Ozagia HEAD matches its
revision but its worktree is dirty. Consequently queue task source states are
55 `dirty` and 73 `stale`; none are `current`. No CI receipt source is present,
so all 128 CI values remain `unknown`. This is enough to show the authorized
local plans, blockers, dependencies, and SDK impact paths, but insufficient to
claim current source readiness or verified task completion.

The manifest remains unchanged. Do not silently advance its five source pins
or call dirty worktrees current: those revisions are owner-controlled input.
The full revision vector and plan digests remain available in the ignored local
manifest/export, not committed into this report. No sibling checkout or plan
was written.

## Fresh one-snapshot B0/B1 real-plan parity and B3 re-audit

The prior local authorized manifest export captured snapshot
`5fcd403e210e3b7e17de96521d7a3ecea35e4b28c83eaf7a09a281418f022df0`:
6 declared members, 7 plans, 128 task rows, 149 edges, 3 digest-only rejected
rows, no recognized omissions, no ambiguous IDs, 1 unresolved impact link, and
128 unknown CI results. All 128 source rows are stale or dirty-pinned (55 dirty,
73 stale in the queue). Python and the Rust unified client consumed one exact
JSON export. On the first declared SDK impact edge (I2 → OzmaOS D3), their
brief and impact objects were exactly equal. The impact result retained the
same-plan SDK consumers and the explicitly declared D3 consumer; critical-path
and queue outputs carried the identical snapshot digest. The queue returned 0
candidates, 76 blocked, 52 unknown, 0 verified-done, and 0 ambiguous. The
critical path was partial with 13 task IDs and unresolved dependencies. Unknown
CI and stale source pins are not accepted as successful completion or work
eligibility. The current same-snapshot SDK T2 canary is separately captured
below; it reports owner `Ozagia + SDK`, blockers I1/T0, stale source revision,
and six impact consumers including Ozagia I5/O2/O4.

This refresh differs from earlier checkpoint counts and snapshots; those are
historical observations, not current state. The manifest still covers all six
authorized configured roots and all seven plan paths, but coverage is only of
recognized structured task tables. It does not resolve the missing media
implementation gate from prose, prove current controller/media readiness, or
supply CI receipts. Do not backfill tasks or edges from unapproved inference.

B2/B3/B4/B5 remain bounded by existing owners/contracts: the current journal
fixture is disposable and external; admission is an untrusted caller-proposal
adapter with no durable host binding; no eligible task exists in the live
queue; the graph has no authenticated operator/G2 receipt; and the B4 native
harness/replay is offline-only, without the required end-to-end two-worker,
independent-review, stale-verification, restart/resume acceptance. These are
authority and evidence gates, not opportunities to force claims through the
read-only projection. Continue fixture tests or read-only parity only until the
relevant handoff and approvals arrive.

Focused checks after recording this current-state audit:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py` → 30 passed.
- `.venv/bin/ruff check src/ozagia/core/portfolio.py src/ozagia/portfolio_cli.py tests/test_portfolio.py` → clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` → 13 passed (9 unit, 4 CLI).
- The latest one-export CLI parity check ran on snapshot `d4366993334420886daf3172b757956d0244d41a1cfff8af87ec36aed19427ef`: Python and Rust SDK T2 brief, impact and critical-path matched exactly; queue carried that digest. Counts: 6 members, 7 plans, 128 tasks, 149 edges, 3 rejected rows, 1 unresolved link, no omissions or ambiguous IDs; all 128 CI unknown, source states 55 dirty/73 stale; queue was 0 candidates, 76 blocked, 52 unknown, 0 verified-done. T2 owner is `Ozagia + SDK`, blockers are I1/T0, and six consumers include Ozagia I5/O2/O4. Snapshot digests vary as source/dirty state changes; do not combine outputs from separate exports.

## B1 actual CLI JSON parity on authorized SDK T2

Exported the local authorized manifest with the executable Python CLI, then
ran Python `portfolio brief` and the Rust portfolio client against that exact
exported JSON. Their complete JSON outputs compared byte-for-byte equal on
snapshot `38f8c33d78792e836222433fef8440c1f40bf1e89693f86c734cd3188ee31485`.
The observed direct consumer was SDK T3; the six declared/transitive impact
consumers were Ozagia I5/O2/O4 and SDK IQ/T3/T4. Reproduction commands were:

```sh
.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-portfolio-graph.json
.venv/bin/python -m ozagia portfolio brief ozma-sdk-coherence:interface-intent:T2 --manifest .ozagia/portfolio.json --json > /tmp/ozagia-portfolio-brief-python.json
cargo run --quiet --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml -- brief ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-portfolio-graph.json > /tmp/ozagia-portfolio-brief-rust.json
cmp /tmp/ozagia-portfolio-brief-python.json /tmp/ozagia-portfolio-brief-rust.json
```

Temporary graph and result files were written under `/tmp` only; the command
performed no graph mutation, claim, journal append, or sibling write. Snapshot
digest is specific to this export.

## Fresh authorized SDK T2 shared brief canary

Python and Rust `brief` returned exactly equal JSON from one newly exported
`.ozagia/portfolio.json` snapshot, `be1626540e7136010e8abac8d6a71891c15fdfed4fc101db473aa13cd28523d1`.
For SDK T2, the direct same-plan consumer is SDK T3; the six `impact_consumers`
include Ozagia I5, O2 and O4, plus SDK IQ, T3 and T4. This shows the added
brief field on the current authorized plans while keeping impacts separate
from blocking prerequisites. This is a local read-only sample; it says nothing
about source freshness, task readiness, approval or accepted work.

## B1 brief refuses ambiguous transitive impact consumers in both clients

Extended brief safety regressions beyond same-plan direct consumers: when a
qualified task's declared cross-project impact traversal reaches duplicated
downstream task IDs, Python and Rust both refuse to build the brief rather than
returning one ambiguous row or silently deduplicating the identity. This keeps
brief-specific behavior aligned with `impact` traversal refusal and prevents a
partial-looking consumer list from being mistaken for complete downstream
coverage.

Checks after the test edits:

- `cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check` → clean.
- `cargo test --offline --locked --manifest-path rust/noncore/portfolio-view/Cargo.toml` → 11 passed.
- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py` → 30 passed.
- `.venv/bin/ruff check tests/test_portfolio.py` → clean.

## B2/B3 admission adapter to actual sibling FileJournal contract probe

A disposable integration probe bound this branch's `ClaimJournal` trait to the
actual sibling `ozagia-project-task-journal::FileJournal` implementation; it
no longer relies only on the admission crate's in-memory `Journal` test double
for the wire shape and persistence path. The probe ran outside both checkouts
in an external disposable harness and used synthetic fixture approvals only. It
passed admission of a qualified claim, append/replay of the exact
`Event::QualifiedClaim`, simulated lost reply followed by identical-event retry
with journal deduplication and no second record, overlapping-path claim refusal
for a competing qualified task, cancellation, and refusal to commit the
cancelled generation. A separate commit lost-reply was retried idempotently;
replay showed the task revision advanced once and exactly one commit record
followed its claim. Replay after the cancellation case retained one claim plus
one cancellation event. A separate two-thread overlapping-path admission race also
produced exactly one accepted claim and one active-claim refusal, with one
replayed journal event. The sibling source and journal were not modified; the
journals were confined to a private disposable test directory and removed by
the probe.

The disposable adapter probe passed on rerun. The local admission crate passed
all 15 tests, and the external six-case B2 contract harness passed all six.
From this checkout, the portable external retest command is
`TMPDIR=/tmp cargo test --offline --locked --manifest-path ../integration/ozagia-claim-check/Cargo.toml`.
The adapter probe's exact command and temporary manifest path remain only in
ignored machine-local state, not this tracked result.

## B2 admission check and disposable journal retest

Current Rust `portfolio-admission` has 17 passing offline tests. Strict Clippy
initially exposed a one-element loop in the case-insensitive workspace overlap
test; simplified the test without changing its assertions or adapter behavior.
After that edit, `TMPDIR=/tmp cargo fmt --manifest-path
rust/noncore/portfolio-admission/Cargo.toml -- --check`,
`TMPDIR=/tmp cargo test --offline --locked --manifest-path
rust/noncore/portfolio-admission/Cargo.toml`, and strict all-target Clippy
(`TMPDIR=/tmp cargo clippy --offline --locked --manifest-path
rust/noncore/portfolio-admission/Cargo.toml --all-targets -- -D warnings`)
all passed. The sibling disposable retest command,
`TMPDIR=/tmp cargo test --offline --locked --manifest-path
../integration/ozagia-claim-check/Cargo.toml`, also passed all six
offline claim/replay cases: preview requirement, live-claim fencing, conflict
preservation, expiry replay, cancellation/lost-reply idempotence, and race/restart.
The harness resides outside this repository and was not modified.

Retest on the continued checkpoint used the isolated target directory:
`TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --offline --locked --manifest-path ../integration/ozagia-claim-check/Cargo.toml`
passed all six tests. The saved disposable typed join probe also passed against
the actual sibling `FileJournal`: it admitted the current-pinned synthetic
candidate, replayed one qualified claim, deduplicated identical admission and
commit retries, fenced commit after cancellation, refused overlapping paths,
accepted disjoint paths, refused an expired commit, and replayed generation
renewal. Exact command:
`TMPDIR=/tmp/ozagia-bootstrap-private CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo run --offline --locked --manifest-path /tmp/ozagia-bootstrap-join/Cargo.toml`.
`TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check`
and `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml`
also passed (18 local adapter tests). The temporary harness/journals and sibling
writer remain outside the tracked checkout. This validates typed wire mapping
and replay only; the external B2 crate still documents its writer as disposable,
so it is not a production authority or a B3 dispatch path.

This still does not provide a durable production host join. The sibling journal
is explicitly disposable; the local adapter exposes only a `ClaimJournal` trait,
and no accepted shared host lease or authenticated G2/operator approval binding
is available. There is no candidate in the live portfolio queue. Do not dispatch
or infer that adapter booleans authenticate authority.

Added an offline binary-level regression around the local admission CLI using
its approved synthetic graph and caller envelope. It checks the exact graph
artifact digest, qualified `TaskAddress`, pinned snapshot/source revision,
`unblocked_unknown` readiness, and round-trips caller event ID, route ID,
attempt, phase, and evidence references under the explicitly unverified
approval-envelope field. The prepared `qualified_claim` is only a proposal.
The CLI refuses both unknown scheduling capacity (`TaskNotScheduled`) and a
mutated graph whose bytes differ from the approved digest (`GraphChanged`),
with exit 2 and empty stdout. There is no journal, lease, or dispatch
implementation. This proves proposal serialization and fail-closed refusal,
not authorization or actual admission.

Verification after the regression edit:

- `TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check` → clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml` → 18 passed (including the binary-level provenance and graph-change refusal canary).
- `TMPDIR=/tmp cargo clippy --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml --all-targets -- -D warnings` → clean.

The probe is ephemeral, not checked in, and must not be mistaken for a
production host binding: the sibling journal explicitly remains disposable,
its directory setup/security limitations and authorization provenance remain
unqualified, and its path is not a committed dependency. The local admission
crate still has no production `ClaimJournal` implementation. A durable joined
adapter requires the journal owner to promote an accepted crate/API into a
portable dependency plus an authorized host to implement authenticated
operator/G2 evidence, correct private-state placement, and the shared SDK host
lease. Until then, this direct contract smoke establishes wire/behavior
compatibility only; no live graph admission, claim, dispatch, or production
write occurred.

## B1 scoped CLI briefs and impact honor revoked member visibility

The existing scoped graph regression already proved revoked project roots are
not opened, hidden member IDs/paths are omitted, their impact edges are filtered
before traversal, and hidden revision changes do not perturb the visible
snapshot. Extended the same access-revocation fixture through the `brief` and
`impact` CLI commands: the visible task brief reports no revoked consumer, the
impact query reports no hidden rows, and neither JSON response contains the
revoked project ID. This asserts the user-facing projections preserve the
existing pre-traversal scope boundary; it does not change grant authority or
expand the identity model.

Verification:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py::test_scoped_cli_filters_members_and_links_before_plan_reads` → 1 passed.
- The regression passes the already-filtered visible graph to the Rust portfolio client and asserts exact JSON parity for both brief and impact commands; hidden member IDs remain absent.
- `cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check` → clean; `cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` → 13 passed.
- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py` → 70 passed.
- `.venv/bin/ruff check tests/test_portfolio.py` → clean.

## B1 shared brief includes transitive portfolio impact

The shared Python and Rust task briefs now retain the existing same-plan
`consumers` field and add `impact_consumers`, using declared impact links and
resolved dependency traversal. This closes a B1 usability gap: a worker can
inspect the bounded task brief for downstream consumers across repositories
without making a second query or mistaking an impact link for a blocking
prerequisite. Both fields are sorted stable qualified IDs; ambiguous traversal
refuses rather than selecting one row.

Verification after code and test edits:

- `cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check` → clean.
- `cargo test --offline --locked --manifest-path rust/noncore/portfolio-view/Cargo.toml` → 11 passed.
- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py` → 30 passed, including Rust/Python full brief, impact, and critical-path parity over one JSON export.
- `.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py` → clean.
- Actual authorized SDK T2 canary: Python and Rust briefs exactly equal on snapshot `b2c2ca39a28f761546da08172dea33432db76c33f93e0d0e4c74b4b57626d030`; direct same-plan consumer T3 remains distinct from six transitive/cross-project impact consumers, including Ozagia O2/I5/O4. This is impact visibility only; it does not confer readiness or approval.

## B1 unified CLI local-plan demonstration

Executed the supported CLI using the authorized local manifest:

```sh
.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-final-portfolio.json
.venv/bin/python -m ozagia portfolio brief --manifest .ozagia/portfolio.json --json ozma-sdk-coherence:interface-intent:T2 > /tmp/ozagia-bootstrap-final-brief.json
.venv/bin/python -m ozagia portfolio impact --manifest .ozagia/portfolio.json --json ozma-sdk-coherence:interface-intent:T2 > /tmp/ozagia-bootstrap-final-impact.json
```

The three independently invoked reads agreed on export snapshot
`ba7cf02d6d42c8092858a9f179bbd944a3e28ae736e97aee32732b6e1a7b4e6f`. The
brief names owner `Ozagia + SDK` and blockers I1/T0; impact lists six
consumers, including Ozagia I5/O2/O4. Graph counts: 6 members, 7 plans, 128
tasks, 149 edges, 3 rejected rows, 1 unresolved link, 0 omissions, 0
ambiguous task IDs, and 128 unknown CI results. All outputs were redirected to
`/tmp`; no member checkout or manifest was changed. Source revision states
remain stale/dirty and queue readiness remains zero-candidate, as documented
in the current read-only boundary.

## MR1 offline route and portfolio preview smoke

The existing Rust policy surfaces already cover the requested preview
integration; no duplicate policy engine or preview API was added. Verified
offline with `cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml
-- --check`, `cargo test --offline --locked --manifest-path
rust/noncore/route-policy/Cargo.toml` (29 passed), `.venv/bin/python -m pytest
-q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py`
(8 passed), and Ruff over the route request/evidence implementation and tests
(clean). Both one-shot Rust commands were also run against tracked fixtures.

The standalone synthetic request selected `reviewed` over `draft` only on its
caller-supplied error-stage harm values; its replay had zero accepted attempts,
so it carries no empirical qualification. The portfolio preview returned
`selected: null`, risk tier `elevated`, effective minimum acceptance `0.90`,
`common_action` and `model_assistance_candidate_allowed: false`; it retained
`unblocked_unknown` readiness and marked recipient outcome unverified and
contribution not established. This demonstrates deterministic inquiry-first
abstention without inference or dispatch. No live models, route changes,
provider observation, or capacity assertion.

## B4 offline workflow acceptance audit

Current joined offline coverage was rerun with:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py tests/test_project_runner.py tests/test_split_project_runner.py` → 100 passed.
- `.venv/bin/ruff check src/ozagia/core/code_review.py src/ozagia/harness/project_runner.py src/ozagia/harness/split_project_runner.py tests/test_harness_native.py tests/test_project_runner.py tests/test_split_project_runner.py` → clean.

The fixtures exercise native transactional edit to a disposable checkpoint and
injected two-reviewer packet, journal-backed runner completion/reopen without
replaying work, candidate mutation during verification refusal, and split
runner isolated parallel checkouts plus restart/resume, stale candidate/delta
refusal, and restart between evidence and attempt finish. `code_review` keeps
`truth_assessed=false`; matching injected reviewers are fixture callbacks, not
independent production review. These tests support the bounded offline
workflow pieces, not the full exit requirement: no actual two-worker,
independent-review end-to-end portfolio pilot is authorized; no live model
calls, operator transfer, G2 authorization, shared production coordinator,
or external writes were performed. Retain those gates rather than treating
fixture completion as replacement readiness.

## B2/B3 external journal contract retest

Command: `TMPDIR=/tmp cargo test --offline --locked --manifest-path
/applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml` → 6
passed: race/restart, lost-reply idempotency plus cancellation fence, expired
overlap replay, live-claim epoch exclusion, active-conflict preservation across
re-preview, and preview-required refusal. This confirms the disposable
external journal contract cases still pass; it does not qualify that journal
as production authority. The harness calls the B1 queue projector directly
and constructs B2 events for its test journal; it does not instantiate this
repository's portfolio-admission crate against the sibling `FileJournal`.
The separate disposable probe below now exercises that direct adapter-to-file
join. The local admission crate's own tests continue to use an in-memory
adapter contract; no sibling dependency or production host was added.

The local admission adapter preserves the qualified task address, exact B1
snapshot and source revision vector, expected journal revision, canonical
workspace path set, owner, generation/expiry, idempotency key, and receipt in
its typed claim proposal. Its host contract explicitly requires the production
implementation to make the qualified-claim append atomic under journal replay;
approval evidence still requires a separate trusted authenticated provenance
channel, and worker lease remains an SDK host responsibility. No live graph was
admitted; current real-plan projection has zero candidates. No repository or
journal data was changed by this retest.

A second disposable integration probe bound this branch's real
`ClaimJournal` trait directly to the sibling `FileJournal` by decoding the
adapter's `qualified_claim_event_json` into the sibling's typed `Event` and
calling its public `append`/`replay` methods. In a fresh private temporary
journal it passed: claim append/restart replay, exact duplicate claim retry
without an extra record, commit lost-reply retry with one revision advance,
and cancellation followed by commit refusal and replayed cancellation state.
The same actual-FileJournal probe rejects a competing claim on an active
workspace path but accepts a disjoint path. At the expiry timestamp the old
claim cannot commit; only a higher generation can then claim its path, and
replay retains generation 2. This exercises equality at the claim's
`expires_at` boundary (`now == expires_at`), not just a later time.
Reproduction uses `set -a; . .ozagia/bootstrap-join-probe.env; set +a; TMPDIR="$TMPDIR" cargo run --offline --locked --manifest-path "$OZAGIA_JOIN_PROBE"`. The ignored `.ozagia` file contains only the probe locator and private temp directory; probe source remains in `/tmp`, not in either repository. After this join, the local admission crate still passed all
15 tests and the external six-case B2 harness still passed all six; formatting
was clean. Final commands were the sourced direct probe invocation above,
`TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml`,
`TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml`,
and `cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check`; all passed (15 local admission tests, six external B2 contract tests). The join validates wire and reducer compatibility only. It does not
promote the sibling journal to a supported dependency, implement authenticated
G2 evidence, authorize graph roots, implement the SDK host lease, or make this
a production host. No sibling source, approved manifest, live graph, or
production journal was changed.

## B3 admission preview approval-provenance round trip

The Rust admission CLI now returns the exact caller approval envelope in an
explicit `unverified_approval_envelope` field alongside its read-only
capability and prepared B2 event. Previously route/event/attempt identifiers,
phase, and approval evidence references were validated as part of the input but
dropped from the preview output, making it impossible for a downstream host to
preserve the input provenance by consuming that preview alone. The explicit
field is labeled unverified so caller-provided booleans and evidence references
cannot be mistaken for authenticated operator/G2 authority. This change does
not authenticate evidence, append a journal event, acquire leases, or dispatch.

Offline CLI regression asserts round-trip of the route, event, attempt, phase,
evidence refs, and approval flags; existing tamper and missing-G2 cases still
require refusal and empty stdout. Verification: `cargo fmt
--manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check` passed;
`cargo test --offline --locked --manifest-path
rust/noncore/portfolio-admission/Cargo.toml` passed all 15 tests with no
warnings; `cargo test --offline --locked --manifest-path
rust/noncore/portfolio-queue/Cargo.toml` passed all 13 tests.

## Current B3 read-only queue and admission boundary

A fresh `.ozagia/portfolio.json` export was piped to the Rust queue projection;
no manifest, plan, CI receipt, journal, or sibling checkout was edited. The initial snapshot was `917f9a095f650969ae3549b51459f442ef0b191714d864cb3de0e8ee08bedc92`;
a final repeat export after the continuation edits was `c7cca32804f79eb6b0a768ff5c43936d2044e5ae77f9aec7c7449c83ca88bb3f`:
6 members, 7 plans, 128 tasks, zero recognized plan omissions, 128 unknown CI
states, 55 dirty and 73 stale source pins, zero ambiguous IDs. The projection
classified 0 candidates, 76 blocked, 52 unknown, and 0 verified-done. This is a
readiness/admission refusal, not evidence that the tasks themselves failed.

B3 effect execution remains gated: this snapshot has no eligible candidates,
B2 supplies only an external disposable journal fixture, and no authenticated
operator/G2 approval or production host binding exists. The admission CLI's
`graph_json`, current revision vector, and approval values are caller claims;
its documented output is a preview event, not authority. Do not pass the live
graph to that CLI with invented approvals to force a candidate. Continue only
with offline queue/projection and fixture-backed validation until source pins,
reviewed approval provenance, G2, the accepted journal binding, and one local
coordinator are in place.

Focused verification:

- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` → 13 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml` → 15 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml` → 6 passed.
- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py` → 30 passed; `.venv/bin/ruff check tests/test_portfolio.py` → clean.
- Current explicit manifest → Rust queue CLI repeated with no candidates or verified-done tasks; `snapshot_digest` was `c7cca32804f79eb6b0a768ff5c43936d2044e5ae77f9aec7c7449c83ca88bb3f`.
- The admission CLI was not invoked with invented approval fields; lack of eligible candidates and verified operator/G2 provenance makes that unsuitable as a live approval preview.

Current B2 journal integration retest (read-only external fixture; no sibling
source edits):

- `TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml` → 6 passed: cancellation fencing, lost-reply idempotency, expired-overlap replay, higher-epoch refusal, live-conflict preview, and race/restart.
- This validates the current B2 journal contract against the external disposable acceptance harness only. It does not authorize dispatch, production claims, or G2 effect execution.

## Current focused verification

After the latest implementation checkpoint:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_route_request.py tests/test_route_evidence.py tests/test_capabilities.py tests/test_self_graph.py
cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml
.venv/bin/ruff check src/ozagia/core/portfolio.py src/ozagia/core/capabilities.py src/ozagia/eval/route_request.py tests/test_portfolio.py tests/test_route_request.py
```

Results: Python 57 passed; unified Rust client 2 passed; route-policy MR 18 passed; scoped Ruff passed. The preceding full repository run remains 9,956 passed, 90 skipped, 31 failed, 16 errors, with environment and checkout-sensitive blockers detailed in `2026-12-17_mr1_inquiry_preview.md`. No claim of whole-suite green or complete end-to-end goal exit.

## Rust satisfaction evidence parity

## Rust evidence reference bound parity

The read-only Rust work projection now accepts the canonical maximum of 64
unique evidence refs and rejects 65. Previously it enforced the general 32-item
ref-list limit rather than the evidence-specific 64-item journal contract.

Verification after the final Rust edits:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_workers_complete_verified_producer_consumer_chain
```
Result: formatting clean, 19 Rust client tests passed, and the native callback
SIGKILL/restart evidence canary passed.

## Rust portfolio-view impact edge validation

The standalone Rust snapshot reader now rejects unsupported impact-edge states
and declared impact edges whose endpoints are absent from the supplied snapshot.
Unresolved impact links remain valid advisory inputs; no readiness or effect
authority is inferred. All three projections (brief, impact, critical path)
share the same parser validation.

Verification after the final Rust edits:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py
.venv/bin/ruff check tests/test_portfolio.py src/ozagia/core/portfolio.py
```
Result: 14 portfolio-view Rust tests and 40 Python portfolio tests passed; Ruff
clean. The added Rust regression covers unsupported states, dangling declared
endpoints, and retained unresolved edges across all three read projections.

## Portfolio impact-link diagnostics

The read-only portfolio projector now separates malformed impact relationships
from unresolved qualified links. A non-array `links` value is rejected with a
digest-only diagnostic; it is not silently treated as an empty relationship
set. Non-string endpoints are rejected into a
`rejected_links` digest-only list and count; they cannot enter the graph as
unresolved edges or leak malformed endpoint payloads. Proper string endpoints
that do not resolve remain visible as unresolved links. Scoped snapshots filter
relationships whose endpoints are not both in the authorized member set before
diagnostics, preserving the existing no-hidden-member disclosure rule. The new
regression also confirms malformed hidden endpoints produce neither edges nor
rejection diagnostics in a scoped graph.

Verification after this change:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py
.venv/bin/ruff check src/ozagia/core/portfolio.py src/ozagia/portfolio_cli.py tests/test_portfolio.py
```
After adding non-array and scoped-container regressions, 40 portfolio tests
passed and Ruff was clean. The portfolio test file also
contains the exercised graph/brief/impact CLI and Python/Rust parity regressions.

## B3 queue blocker consistency regression

Qualified rows in a B1 snapshot now require `blockers` to equal the blocker set
implied by resolved prerequisites that are not uniquely verified done and by
unresolved dependency IDs. Duplicate, omitted, or invented blocker claims are
classified as ambiguous and excluded from queue categories. The invariant is
applied only to qualified plan rows because legacy synthetic fixtures without
`plan`/`local_id` carry blocker labels with a different contract.

Verification after implementation and regression edits:

- `cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check` → clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` → 14 passed.
- Exported a fresh authorized graph with `.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json` and piped the exact JSON to the Rust queue CLI. Snapshot `658b26f798de00d9cbdb1d0fb426d220d2a07268e72ac4e614e0a4d264c9eca4`: zero candidates, 76 blocked, 52 unknown, zero verified-done, zero ambiguous. The stricter consistency check preserved the graph's existing classification.
- All graph and queue outputs remained under `/tmp`; no checkout, manifest, journal, or admission state was written.

This tightens snapshot consistency validation only. It does not make readiness or blocker labels authoritative, verify task outcomes, or clear the B2 journal/G2/host-binding gates.

## Portfolio malformed CI receipt row diagnostics

The graph exporter now reports malformed CI array rows that are not tied to a
known qualified task as digest-only `rejected_ci` entries. It excludes
unqualified non-object rows and unknown task IDs; scoped output ignores rows
without a visible project identity and suppresses hidden-project diagnostics.
This does not change task readiness or attach invalid receipts to tasks. Tests
cover repeatable diagnostic output, no payload leakage, scoped filtering, and
unknown readiness.

Verification:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --locked --offline --manifest-path rust/noncore/portfolio-admission/Cargo.toml
```
Result: 42 Python portfolio tests, 27 queue tests, and 18 admission tests passed;
Ruff clean.

## Portfolio malformed CI container diagnostics

A non-array top-level `ci` manifest value now produces a digest-only
`rejected_ci` diagnostic rather than silently disappearing as if no receipts
were supplied. It does not change readiness: tasks remain `unknown` without
valid per-task receipts. Under an explicit project scope, malformed opaque CI
containers are suppressed to avoid disclosing unqualified hidden receipt data.
The regression verifies both behaviors and payload non-disclosure.

Verification:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
```
Result: 41 portfolio tests passed; Ruff clean.

## B3 fresh authorized queue canary

Executed the current explicit local manifest through the Python graph exporter
and the Rust queue reducer, keeping both JSON artifacts under `/tmp`.
The exact graph and queue snapshot digests matched:
`ef56d3a5b04ebf4610670df6582092e54015baa905cbf8762e16c34131c8fa80`.
Observed projection: 6 members, 127 tasks, 146 edges; 0 candidates, 67
blocked, 60 unknown, 0 verified-done, 0 ambiguous. This is a local read-only
snapshot; candidate absence and unverified CI/source status do not authorize
admission, dispatch, or production writes.

Exact commands:

```sh
.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-portfolio-graph.json
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo run --quiet --locked --offline --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- < /tmp/ozagia-bootstrap-portfolio-graph.json > /tmp/ozagia-bootstrap-portfolio-queue.json
.venv/bin/python -c 'import json; g=json.load(open("/tmp/ozagia-bootstrap-portfolio-graph.json")); q=json.load(open("/tmp/ozagia-bootstrap-portfolio-queue.json")); assert q["snapshot_digest"] == g["snapshot_digest"]; print(g["snapshot_digest"], g["counts"], {key: len(q[key]) for key in ("candidates", "blocked", "unknown", "verified_done", "ambiguous")})'
```

## B3 active-status queue exclusion

Queue status strings are advisory plan fields, not journal claims. To prevent
an already-active row from being offered as unclaimed work, the Rust queue now

After the queue changes, the downstream Rust portfolio client and admission
callers were checked: `cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check` and `cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check` were clean; offline locked tests passed (13 client, 15 admission). The supported Python CLI graph and both Python/Rust SDK T2 brief commands were rerun on snapshot `6be31afc95a896f50410a8a7ea01a2a10b7afce8d02c3f568bfc00a79ff8922b`; output bytes matched exactly. Owner is `Ozagia + SDK`, blockers I1/T0, direct consumer T3, and six declared impact consumers include Ozagia I5/O2/O4. All temporary exports and comparison outputs stayed under `/tmp`.

B5 remains a fixture-only workflow result: native split-runner tests show isolated worktrees, serialization of dependency-overlapping writes, restart/resume and stale-result refusal, but reviewer callbacks are test fixtures. The separate byte-distinct executable check prevents reusing the same verifier binary as worker; it does not authenticate distinct people or organizations. No independent real verifier identity or journal-bound review approval was found in the inspected runner approval contract, so self-approval/independent-verification acceptance remains gated rather than asserted.
classifies explicit `active`, `claimed`, `in progress`, `running`, `started`,
and `implemented` statuses as `unknown`; it makes no ownership inference. The
matcher normalizes case, whitespace, hyphens, underscores and `·` annotations.
The regression covers the base spellings, `in-progress`, `in_progress`, an
`Active · …` annotation, and both `Implemented` forms. On the fresh authorized
manifest, eight implementation-labelled tasks moved from blocked to unknown;
none became candidates or verified-done. This is deliberate: implementation
text does not provide a current passed CI receipt. Verification after the
change: `cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml --
--check` clean; `TMPDIR=/tmp cargo test --offline --locked --manifest-path
rust/noncore/portfolio-queue/Cargo.toml` → 16 passed; current CLI snapshot
`cf71d49698a8094c318b84b3297217a71ddd05fb00eefe63a8b61b66ab210b6d` projected
0 candidates, 68 blocked, 60 unknown, 0 verified-done, and 0 ambiguous. After
this edit, queue/client/admission suites passed 16/13/15 tests and all three
Rust format checks were clean. No claim or
journal lookup occurs in the queue projection, so this only errs toward less
automatable work and does not prove ownership availability.

The queue guard was extended to reject a qualified plan row marked `blocked`
when no resolved prerequisite is unverified and no unresolved dependency
exists. This prevents a readiness claim from inventing a blocker category even
when its blocker array is empty. Regression: `blocked_readiness_requires_at_least_one_dependency_blocker`.
Verification: `cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check` clean; `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` → 15 passed. A fresh authorized CLI graph export piped to the queue CLI remained snapshot `40c00f992836e252e709242bb066e8c36871b6dd734d2ca5c0d71616005a979d`: 0 candidates, 76 blocked, 52 unknown, 0 verified-done, 0 ambiguous. Outputs stayed in `/tmp`; no authority or source state changed.

The Rust read-only work projection now refuses to report an intent as
`satisfied` unless the transition references prior outcome and decision records
for that same intent. The outcome must be satisfied, pinned to the current
revision, contain at least one nonempty evidence reference (maximum 64 refs,
512 normalized characters each), and point to an approved decision for
the same current revision. That decision must itself reference a prior gate on
the same intent and revision, with the gate record preceding approval and the
outcome following its referenced decision in journal order. This matches the canonical Python
`OutcomeState.resolve_satisfaction` binding requirements and intentionally
fails closed for malformed or unsupported histories.

## Qualified queue edges require a unique prerequisite identity

The Rust B3 queue now quarantines a dependency source when an establishing
`depends_on` edge (`state` omitted/empty, `declared`, or `resolved`) points to
a prerequisite that is absent or whose qualified ID is duplicated. Previously
a dangling edge could still enter the resolved prerequisite set and be treated
as merely unverified/blocked; it did not certify the task, but could leave a
contradictory graph visible as a normal blocker projection. The source task is
now `ambiguous`, excluded from candidates, blocked, and verified-done.
`declared_dependency_edges_require_unique_existing_targets` covers both a
missing target and a duplicate target identity. The guard does not affect
`unresolved` dependency declarations or non-dependency edges.

Checks after the final Rust edits:

- `cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check` → clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` → 21 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml` → 15 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` → 13 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml` → six B2 restart/race, preview, expiry, cancellation, fencing, and lost-reply tests passed.
- Rebuilt portfolio CLI and exported the authorized manifest read-only; snapshot `1a737a9605c24a86d9a130d2062b11173e6e0a75613e9a744f77da8ad861f3e7` projected to 0 candidates, 68 blocked, 60 unknown, 0 verified-done, 0 ambiguous. No task journal or member checkout was written.

This remains a read-only queue correction. Admission still requires exact
operator/G2 approval and source-vector pins, B2 still owns durable claim
semantics, and the SDK host lease remains separate; no journal API or write
authority was introduced.

## Qualified dependency declarations must be unique

The Rust B3 queue now quarantines qualified plan rows whose `needs` or
`unknown_dependencies` arrays repeat an ID. The earlier set-based comparison
could collapse repeated declarations and accept a contradictory snapshot (or
leave duplicate blocker entries to later checks). The new check rejects both
vectors before edge/blocker reconciliation; `duplicate_dependency_declarations_are_ambiguous`
exercises repeated `needs` and repeated unresolved IDs. Together with the
unique-target guard, a candidate cannot be admitted from a dangling, duplicate,
or contradictory prerequisite declaration.

Checks after the final Rust edits:

- `cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check` → clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` → 22 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml` → 15 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` → 13 passed.
- Disposable B2 claim-check harness with `TMPDIR=/tmp` → six tests passed (race/restart, preview, expiry, cancellation/fence, lost reply).
- Fresh authorized graph snapshot `3fca157308bc74879fdfd862cd39f754ed02632bd947ae50706d752a285183ff` remains 0 candidates, 68 blocked, 60 unknown, 0 verified-done, 0 ambiguous.

No B2 source or journal was changed. B2 remains the claim authority; G2 and
explicit operator approvals remain required; queue results are not admission,
host lease, or dispatch.

## Duplicate dependency edges cannot collapse to one relation

The Rust B3 queue now also quarantines a dependency source when multiple
establishing `depends_on` edges repeat the same `(from, to)` pair. The
projection used to collect edge targets into a set, collapsing duplicate edges
and potentially accepting a contradictory snapshot as if its relation were
unique. The producer emits one edge per recognized `needs` relation; duplicate
edges are not extra evidence. Regression
`repeated_establishing_dependency_edges_are_ambiguous` proves the duplicate
source is neither a candidate nor an ordinary blocker row.

Checks after the final Rust edits:

- `cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check` → clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` → 23 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml` → 15 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` → 13 passed.
- Disposable B2 claim-check harness → six tests passed.
- Authorized read-only export snapshot `097a8e360c7e61854db818fe59e05042f8de57ccc63e56ce336fe2e04fabc33e` still yields 0 candidates, 68 blocked, 60 unknown, 0 verified-done, and 0 ambiguous.

No journal append, admission, lease, or dispatch took place.

## Dependency edges cannot disagree on resolution state

The queue now detects duplicate `(from, to)` dependency pairs across all edge
states, including one establishing edge plus one `unresolved` edge. Previously
only the establishing edges entered the duplicate set, which could let a
contradictory resolution declaration pass if the task-level arrays reflected
the establishing edge. Regression
`unresolved_and_establishing_edge_for_same_pair_is_ambiguous` asserts the source
is excluded from every queue category. A unique unresolved edge remains valid
as a non-establishing declaration.

Verification after the final change: Rust queue tests 24 passed; admission 15
passed; portfolio client 13 passed; disposable B2 harness six passed; queue
format check clean. The fresh authorized graph projection at snapshot
`a00d0df3f27f32a3b92657894e6a64503119114de4c54c9f5eacd6e50c5cf078` remains 0
candidates, 68 blocked, 60 unknown, 0 verified-done, 0 ambiguous. No source
checkout or journal was written.

## Portfolio admission contract joined to disposable B2 replay

A disposable external Rust harness bound the local `ozagia-portfolio-admission`
`ClaimJournal` trait to the sibling `ozagia-project-task-journal::FileJournal`.
It passed prepared claim-event JSON through B2's actual `Event` deserializer and
called the locked append/replay API; no B2 implementation was copied into this
branch and no production dependency was added. The offline probes exercised:

- Admission of a qualified, approved task; replayed owner/generation; exact
  retry after restart without a second event; commit and revision advancement.
- Two non-overlapping claims coexisting; cancellation persisted and fencing
  rejected a later commit for that capability; independent work committed.
- Overlapping path claim refused as `ActiveClaim`; replay contained only the
  original claim and no second event.

The disposable join tests passed (3 tests). Separately the B2 external contract
harness passed all six restart/race, preview, expiry, cancellation/fence, and
lost-reply cases against the current queue. This is meaningful API/replay
compatibility evidence, not production authority: the B2 journal crate states
that it is disposable, the test adapter is synthetic, and no authentication,
trusted G2 approval issuer, host lease, runtime dispatcher, or target checkout
was involved. No journal files were created outside private temporary test
state; no task claims or production writes occurred.

The branch intentionally does not add the sibling as a Cargo path dependency:
its source remains in the hardening worktree and its documented implementation
is a disposable contract. The durable handoff is the existing
`ClaimJournal` interface plus the tested wire-event shape; production binding
still awaits the owner-approved journal artifact and host lease contract.

## Python and Rust views refuse unsupported dependency evidence

The Rust shared view parser already rejected dependency edge states outside
omitted/empty, `declared`, `resolved`, and `unresolved` before brief, impact,
or critical-path traversal. Python `impact` previously treated any non-`unresolved`
state as a resolved dependency, creating a fail-open difference between the
shared clients. The Python view now refuses unsupported `depends_on` states;
`brief` inherits the same rule through impact traversal. Regression
`test_python_views_refuse_unsupported_dependency_edge_state` covers both entry
points.

Checks after the final edits: `tests/test_portfolio.py tests/test_cli.py` → 71
passed; scoped Ruff clean; Rust portfolio-view tests 12 passed; Rust client
suite 13 passed; view rustfmt check clean. A subsequent read-only SDK T2 canary
on snapshot `beb5949219f7b9bc0e8ae1e453af4a68b47c21636846d9f515efbca529f8f9a2`
compared Python and Rust brief and impact JSON exactly; all six impact
consumers matched. No graph or journal writes.

## Verified prerequisites require qualified identity consistency

The Rust B3 queue's prerequisite gate now checks that any task treated as
`verified_done` has a self-consistent qualified identity (`project:plan:local_id`)
in addition to unique ID, terminal success status, passed CI, and current source
pin. Previously the prerequisite lookup used status/CI/source fields without
considering whether its `plan`/`local_id` fields contradicted its qualified ID;
a malformed row could therefore release a consumer blocker while itself was
quarantined later in iteration. The candidate is now also ambiguous. Regression
`candidates_require_verified_completed_prerequisites` mutates the completed
prerequisite identity and verifies neither row becomes a candidate/verified
completion.

Verification after final edits: queue rustfmt check clean; queue tests 24
passed; admission tests 15 passed; client tests 13 passed. Current authorized
read-only graph snapshot `383198e46cb008a875b12657bb773ec2fd141e09323bb31304712a9fdfbf81fd`
remains 0 candidates, 68 blocked, 60 unknown, 0 verified-done, 0 ambiguous.
No journal mutation or admission occurred.

Exact commands:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-prereq-identity.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-prereq-identity.json > /tmp/ozagia-prereq-identity-queue.json
```

## Queue-gated coordinator and route preview share prerequisite identity checks

The Rust coordinator-facing boundaries now consume the same stricter queue
projection: B2 admission calls `portfolio-queue::project`, and the MR1
portfolio preview delegates eligibility to that reducer before routing.
Strengthening the common reducer means neither path can treat a malformed
completed prerequisite as verified unless its qualified ID agrees with its
project/plan/local ID fields. The regression mutates a completed prerequisite
while preserving its success/CI/source labels; both the prerequisite and its
dependent candidate are withheld. This closes the policy-to-admission bypass
without adding another coordinator or route engine.

Final checks: queue tests 24 passed; admission 15 passed; portfolio client 13
passed; disposable B2 harness six passed; queue format check clean. Fresh
read-only authorized queue snapshot `045d627822c5b9430e30be33cf50675ad050b6093c546b97507835b994d54f02`:
0 candidates, 68 blocked, 60 unknown, 0 verified-done, 0 ambiguous. No work was
admitted or dispatched; G2, B2 persistence and SDK host-lease authority are
unchanged.

Exact commands for branch tests and graph projection:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-prerequisite-identity-final.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-bootstrap-prerequisite-identity-final.json > /tmp/ozagia-bootstrap-prerequisite-identity-final-queue.json
```

## Stack-safe Python dependency cycle projection

Portfolio `_cycles` previously used recursive DFS. An offline reproduction on a
1,500-task acyclic dependency chain raised `RecursionError`, so sufficiently
deep-but-valid plans could fail the whole read-only graph import. The traversal
now uses explicit DFS frames and an active-path index; emitted cycle components
remain sorted and deterministic. A regression exercises an 1,800-node chain
both without a cycle and with one cycle spanning the entire chain, above Python's
recursion limit.

Verification after the final code edits:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py::test_cycle_detection_handles_deep_dependency_graphs tests/test_portfolio.py::test_impact_relation_cycle_does_not_make_dependency_cycle tests/test_portfolio.py::test_critical_path_is_partial_for_dangling_dependency_edges
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-iterative-cycle-canary.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-iterative-cycle-canary.json > /tmp/ozagia-iterative-cycle-rust.json
.venv/bin/python -c 'import json; g=json.load(open("/tmp/ozagia-iterative-cycle-canary.json")); r=json.load(open("/tmp/ozagia-iterative-cycle-rust.json")); assert g["critical_path"] == r["critical_path"]; print("critical path clients agree", g["snapshot_digest"], len(g["tasks"]), g["critical_path"]["state"])'
```

Results: focused graph/critical-path regressions 3 passed; portfolio+CLI 74
passed; Ruff clean. Authorized portfolio snapshot
`d7171f6df01696459e0c9d8f19cd0ea141320f03c660c155dbd3ec890d1309f5` contains 128
tasks, reports a partial critical path, and matches Rust exactly. No graph,
journal, or sibling checkout writes.

## MR1 preview validates qualified snapshot identity
Joined B4 cross-branch canary rerun against the current MR1 source after this
adapter change:

```sh
cd /tmp/opencode/ozagia-bootstrap-b4
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

Result: 1 passed in 13.59s. The preserved scripted-provider case validates
cross-branch CLI wiring and offline route preview only; no live provider or
dispatch was invoked.

The Python portfolio-preview adapter now validates the selected task's
`project`, `plan`, and `local_id` components and requires them to reconstruct
the requested qualified ID exactly before building a Rust preview request. It
also rejects malformed or duplicate member scopes rather than treating a
matching member as sufficient when another namespace collision exists. This
keeps the CLI adapter aligned with Rust MR1's task identity checks and prevents
an inconsistent, caller-supplied graph envelope from reaching route evaluation.

Offline regressions mutate each task identity component and cover empty,
colon-bearing, duplicated and non-string member IDs. The existing happy-path and
refusal cases remain in the focused suite. The preserved B4 cross-branch CLI
canary was rerun after these changes; `test_bootstrap_b4_mr1_cli` passed in
13.78s.

Verification after the final code edits:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py
.venv/bin/ruff check src/ozagia/eval/route_request.py tests/test_route_request.py
TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml --test portfolio_preview
```

Results after the final source/test edits: Python route request/evidence tests
16 passed; Ruff clean; Rust portfolio-preview integration tests 22 passed;
format check clean. This is an offline preview contract only; it does not
authorize, dispatch or select a live provider.

## Qualified namespace identity validation

B1 previously allowed plan IDs from the explicit manifest to contain `:` or
repeat within one member. A colon broke the Rust client’s required
`project:plan:local_id` decomposition; repeated plan IDs could alias distinct
source files under one qualified plan ID. The Python importer now only emits
rows for namespace components matching the Rust delimiter-safe bound, reports
unsafe IDs as plan omissions, and quarantines every plan sharing a duplicate ID
before reading either file. Valid tables inside a member with an omitted plan
remain visible but `source_revision_state=partial`, so they cannot become queue
candidates. Unsafe member IDs are quarantined before checkout inspection.

Regression coverage includes colon, whitespace and overlong plan IDs, duplicate
plan IDs with a read guard proving neither plan is opened, plus existing
qualified task duplication. For each unsafe-plan fixture, the valid sibling plan
survives, the member is partial, and the Rust client accepts the exact graph.

Verification after the final code edits:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-namespace-safe-graph.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-namespace-safe-graph.json > /tmp/ozagia-namespace-safe-rust.json
```

Results: portfolio plus CLI 78 passed; Ruff clean. The current authorized graph
has 6 members, 7 plans, 128 tasks, 149 edges, 3 digest-only rejected rows, no
omissions or ambiguous IDs, 1 unresolved impact link, 128 unknown CI states,
and a `partial` critical path. Rust and Python critical-path output agreed for
snapshot `a65b3cce132fecf416588768ba07e2482f198710df44cec99dc99f3dc8ca2a29`.
No manifest, plan, journal or sibling checkout was written.

## B3 goal revision race at worker attempt admission

An offline coordinator regression changes a goal after `Admission.start` has
checked the pinned revision but before the underlying attempt is appended.
Canonical outcome admission observes the stale work revision, refuses the
attempt, and leaves the work `stale` with no worker prompt and no attempt
record. This verifies a narrow fail-closed coordinator boundary; the outcome
journal is still not the B2 filesystem claim journal, does not acquire a host
lease, and does not establish any worker effect. There is no coordinator-to-B2
adapter wired in the production path.

Verification after the test edit:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_coordinator_instruction.py
.venv/bin/ruff check tests/test_coordinator_instruction.py
```

Result: 15 tests passed; Ruff clean. The race was injected in the disposable
pytest store; no model call or workspace edit occurred.

## B1 to B2 admission journal join probe

A disposable harness outside both checkouts linked the current portfolio-admission
crate to the sibling B2 `FileJournal`. Its host adapter deserialized the
admission crate's documented `QualifiedClaim` JSON shape and mapped it to B2's
native event; the integration was not added to either repository. This probes
the crate boundary, not a production host implementation.

Six offline cases passed: one approved, pinned candidate appends one B2
qualified-claim event and replays with its full owner address, source path and
revision zero; after closing and reopening the journal, retrying the identical
approval is deduplicated without a second event; a successful commit advances
the revision once and its identical retry after journal reopen returns the
same receipt, while conflicting receipt reuse is refused;
a changed claim and a stale source revision are refused before an extra event
or journal creation; overlapping claims for different qualified tasks race on
the same journal path and only one event wins, while disjoint scopes both
append; cancellation is replayed and a commit after cancellation is refused. The journal's own locked append path remains authoritative. This does
not prove host lease binding, actual worker effect, production writer
hardening, or restart-resume of coordinator execution.

Remaining B3/B5 boundaries: no host lease-to-journal generation binding or
actual effect reconciliation is wired; B3 admission remains a tested crate
contract, not a running portfolio coordinator. B5 still needs multiple workers,
independent verifier binding, interruption/restart and resume evidence, and a
controlled rollback journey. No production grant or dispatch authority is
claimed.

Verification from the disposable directory:

```sh
TMPDIR=/tmp cargo fmt --manifest-path /tmp/ozagia-admission-journal-join/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --manifest-path /tmp/ozagia-admission-journal-join/Cargo.toml
for run in $(seq 1 20); do TMPDIR=/tmp cargo test --offline --quiet --manifest-path /tmp/ozagia-admission-journal-join/Cargo.toml concurrent_ >/dev/null; done
TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
```

Results: formatting clean; joined adapter 6 passed, including successful
commit/idempotent retry across journal reopen, conflicting one-winner and
disjoint two-winner scope arbitration. Both concurrency-only tests passed in 20
repeated runs. Separate B2 claim/replay contract 6 passed, covering
race/restart, expiry, cancellation fencing, lost-reply deduplication and
preview requirements. The harness and its journal files are under `/tmp`; no sibling
checkout, portfolio graph, plan, or external workspace was written.

## B3 queue preview permutation invariant

The Rust queue test now permutes member, task, and dependency-edge order in one
snapshot and asserts byte-identical serialized queue reports. This directly
checks that candidate, blocked, unknown, verified-done and ambiguity projections
are independent of manifest row order, with the same pinned digest. The queue
implementation already sorted output categories; this regression makes that
contract explicit. It remains a read-only projection, not admission.

Verification after the final test edit:

```sh
TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
```

Result: format check clean; portfolio queue 25 passed, including the new
permutation case. No portfolio journal or task admission was performed.

Pilot boundary is unchanged: B2's durable journal contract and the production
coordinator binding remain external gates; B3 still lacks journal-backed
admission/effect recovery, and B5's multi-worker independent verification and
restart-resume acceptance have not been exercised.

## B4 scripted disposable repair and review journey

Added an end-to-end native-agent fixture that exercises the script through
inspect, baseline developer tests, a transactional edit with the SHA-256 base
receipt, post-edit workspace verification, passing developer tests, a
checkpoint commit in the disposable repository, and two injected independent
reviewers. The baseline failure is visible to the agent before it edits. The
review packet and reviewer output remain explicitly `truth_assessed=false`; the
fixture does not claim an accepted production change. All filesystem and Git
effects are confined to pytest's disposable `tmp_path`, and the provider is a
scripted loopback HTTP stub.

Verification after the final test edit:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py
.venv/bin/ruff check tests/test_harness_native.py
cd /tmp/opencode/ozagia-bootstrap-b4
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

Results: native harness suite 69 passed; Ruff clean; joined B4/MR1 cross-branch
CLI canary 1 passed in 13.55s. Interrupt-after-effect reconciliation and
lost-reply refusal remain separate existing tests; this journey itself does not
simulate restart recovery. B4's required interruption-and-resume durability,
second worker and coordinator-mediated resume remain unmet.

## Consolidated offline Rust portfolio and claim gates

After the identity and preview changes, ran the offline Rust gates for MR1,
portfolio admission, queue, view, unified client and the disposable B2 claim
harness:

```sh
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-view/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
```

Results: route-policy 30 passed; admission 16; queue 24; view 13; unified
client 13; disposable claim/replay harness 6. The external harness remained
read-only from this branch and writes only its private fixture journal. These
tests validate bounded offline contracts, not an integrated production
coordinator. Durable B2 authority, B3 admission/effect recovery and B5
multi-worker restart acceptance are still gates.

## Joined B3/B5 read-only portfolio preview boundary

Re-ran the actual authorized portfolio snapshot through Python export and the
unified Rust `brief`, `impact`, and `queue` CLI. The Python SDK T2 brief/impact
objects equaled Rust outputs using the exact same exported JSON; each output
was bound to snapshot
`647aafa6b5280636b577b68fe9c5a3190637ed6efa55eba4356f4f10e4b442ec`. Snapshot
coverage: 6 explicitly declared members, 7 plans, 128 task rows, 149 edges.
SDK task `ozma-sdk-coherence:interface-intent:T2` is `blocked` and `stale`, with
blockers I1/T0. Impact traverses the same six declared consumers in SDK and
Ozagia: SDK T3/T4/IQ and Ozagia I5/O2/O4. Rust queue reports 0 candidates, 68
blocked, 60 unknown, 0 verified-done and 0 ambiguous. Every CI state remains
unknown; the queue result is a view, not an admission or readiness grant.

This is portfolio and MR1 preview integration evidence, not B3/B5 completion.
The B2 journal and G2 approvals are not bound to a production coordinator;
there is no durable claim/admission, effect recovery, two-worker coordination,
independent verifier or restart-resume flow. B4 canary coverage remains a
scripted single-task CLI bridge; no effect/dispatch was attempted.

## Re-run joined B4 MR1 CLI canary

The preserved B4 native harness checkout and its private virtualenv were
available. Re-ran the documented cross-branch canary against this branch's Rust
MR1 route-policy manifest; no edits to the B4 checkout or live providers were
made.

Exact command, from the preserved B4 checkout:

```sh
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml PYTHONPATH="$PWD/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

Result: 1 passed in 13.57s. This confirms the offline CLI handoff against current
MR1 Rust sources, not live model qualification, provider availability, or
production dispatch.

## Admission path identity follows B2's case-insensitive paths

Admission previously rejected duplicate path spellings only by exact normalized
string equality. B2's `FileJournal` compares workspace paths case-insensitively
for overlap, so a request containing `src/lib.rs` and `SRC/lib.rs` passed
prepare/validation but was later rejected by the authoritative journal. The
adapter now detects duplicate paths using lowercase normalized slash paths,
matching B2's conflict identity. A focused admission regression asserts refusal
before the journal trait is invoked. This does not claim production journal
authority or treat directory overlap as a conflict; B2's existing overlap rules
remain authoritative.

Checks after the final edits:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
```

Results: admission 16 passed; disposable B2 claim/replay harness 6 passed; Rust
format check clean. Harness cases still prove race-one-winner, restart replay,
expiry handoff, cancellation fencing, lost-reply dedupe and required preview.
No production journal writes or work admission occurred.

## Critical path preserves partial state for dangling dependencies

Python critical-path evaluation previously indexed every declared dependency
edge as though both endpoint IDs existed. A dangling source or target could
raise `KeyError` instead of returning an explicitly partial path. Rust already
ignored unresolved and dangling edges during ordering and marked the result
partial; Python now does the same. Dangling/unresolved edges do not invent path
steps, but they set `unresolved_dependencies=true`. Regression tests cover both
missing-source and missing-target edges, plus an explicitly unresolved edge.

Verification after the final edits:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-view/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py::test_critical_path_is_partial_for_dangling_dependency_edges
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-dangling-path-canary.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-dangling-path-canary.json > /tmp/ozagia-dangling-path-rust.json
.venv/bin/python -c 'import json; g=json.load(open("/tmp/ozagia-dangling-path-canary.json")); r=json.load(open("/tmp/ozagia-dangling-path-rust.json")); assert g["critical_path"] == r["critical_path"]; print("Python/Rust critical path parity passed", g["snapshot_digest"], g["critical_path"]["state"])'
```

Results: Python portfolio+CLI 73 passed; targeted regression passed; Ruff clean;
Rust view 13 passed and client 13 passed. Authorized snapshot
`edaabc73cd71ba0657dd71c6b54817a781567b48aee97f603ee4cfa951bfee88` reports
`partial` identically in Python and Rust. Read-only only; no journal or checkout
writes.

## Route preview uses queue terminal-status boundaries

The route preview's local terminal-status check previously used raw string
prefixes, so values such as `Doneish` could be rejected as a completed task even
though queue parsing marks malformed terminal prefixes as ambiguous. Conversely,
`completed` was absent from the route terminal list and could reach the queue
refusal under a different error path. The preview now uses the same token
boundaries as the queue for done, complete/completed, and terminal failure or
cancellation labels. The queue remains the final eligibility authority; malformed
labels are refused there, while true terminal labels are rejected explicitly by
the preview. Regression cases cover malformed-prefix and annotated terminal
states.

Offline checks after the final edit:

```sh
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml --test portfolio_preview
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
```

Results: route preview 22 passed; queue 24 passed; admission 15 passed; the
disposable B2 claim harness 6 passed. No claim was written and no work was
admitted or dispatched.

## Impact search Unicode lowercase parity

Python's impact search used Unicode `casefold()`, while Rust uses per-character
`char::to_lowercase()`. These operations differ for both `ß` (`casefold` expands
to `ss`) and context-sensitive Greek final sigma (`ΟΣ`.lower() produces `ος`,
while Rust's per-character mapping produces `οσ`). Python now lowercases each
character independently in both query terms and task text, matching the Rust
client exactly. Regressions compare both clients on a nonmatching `STRASSE`, a
matching `STRAẞE`, and a matching `οσ` query against `ΟΣ` in the task summary.
This preserves lowercase substring semantics without transliteration or broader
matching.

Checks after the final edits:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py::test_impact_search_uses_unicode_lowercase_consistently_with_rust
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-view/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-unicode-parity.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact 'SDK interface contract' < /tmp/ozagia-unicode-parity.json > /tmp/ozagia-unicode-impact.json
```

Results: targeted Unicode parity 1 passed; Python portfolio+CLI 72 passed; Ruff
clean; Rust portfolio-view 13 passed; Rust portfolio-client 13 passed; view
rustfmt check clean. The current authorized SDK graph loaded and the Rust
`SDK interface contract` impact query completed without writes to the graph,
journal, or sibling checkouts.

## Shared views reject duplicate dependency edge identity

Both Python portfolio views and the Rust portfolio-view parser now reject a
repeated `(from, to)` `depends_on` pair, including pairs whose duplicate uses a
different resolution state. Before this correction, set-based impact traversal
silently de-duplicated relationships, whereas critical-path evaluation could
count the same edge twice and report an inconsistent ordered path. Rust rejects
the snapshot before brief, impact, or critical-path projection; Python impact
rejects before traversal and brief inherits that refusal. Regressions exercise
duplicate-pair refusal in both clients and all Rust projections.

Verification after the final edits: Python portfolio+CLI 71 passed; scoped Ruff
clean; Rust portfolio-view 13 passed; Rust portfolio-client 13 passed; view
rustfmt check clean. Same-snapshot authorized SDK T2 brief and impact JSON
matched exactly on graph snapshot
`74dddcfbf7443adf98f9c9cc3232ab863183886ed7108073b16bf8be062fd2d7`. No graph,
journal, or member checkout was written.

Exact commands:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-view/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-view/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py tests/test_portfolio.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-view-duplicate-edge-parity.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-view-duplicate-edge-parity.json > /tmp/ozagia-view-duplicate-edge-brief.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-view-duplicate-edge-parity.json > /tmp/ozagia-view-duplicate-edge-impact.json
```

## Scheduler preview reports unreserved remainder

The schedule response now returns `remaining_capacity` and `remaining_budget`
alongside the original caller inputs. These are the post-selection arithmetic
remainder only; the preview still has no reservation or exclusion effect.
Offline fixture with capacity 2 and budget 6 selected the two eligible,
explicitly costed tasks and returned zero for both remaining resources. Unknown
resource input stays unknown in the output.

Verification after the final edit:

```sh
TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Result: formatting clean; queue 27 passed; unified client 14 passed.

## B3 deterministic capacity and budget schedule preview

The Rust queue now exposes a separate `schedule_preview` projection and the
unified portfolio CLI accepts `schedule` JSON containing an already authorized
B1 graph plus explicit caller inputs. It binds the preview to the queue's exact
`snapshot_digest`, rejects cost rows for non-candidates, and emits stable
qualified-ID order. It requires explicit capacity, budget, budget unit and per-
task cost before selecting a task; missing values defer work with an explicit
reason. Blocked, unknown and ambiguous tasks are included only in the deferred
view, never selected. The scheduler does not acquire or reserve capacity,
validate caller budget observations, claim tasks, or dispatch workers.

Offline tests cover ordering, capacity/budget depletion, unknown capacity,
unknown budget/cost, blocked dependencies, snapshot mismatch, and cost scope.
The CLI integration test also verifies budget deferral and refuses stale
snapshot input without JSON stdout. Against the current authorized graph, a
request with zero capacity/budget selected no task and deferred all 128 rows;
that is a deliberate fail-closed dry-run, not proof that live capacity is zero.

Verification after the final edits:

```sh
TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
rust/noncore/portfolio-client/target/debug/ozagia-portfolio schedule < /tmp/ozagia-current-schedule-request.json
```

Results: formatting clean; queue 27 passed; unified client 14 passed; current
snapshot CLI smoke deferred 128 and scheduled 0. The client CLI and input
contract are documented in `rust/noncore/portfolio-client/README.md`.

After rebuilding for the resource remainder fields, reran
`ozagia-portfolio schedule` against the current authorized graph bytes. Snapshot
`df37bcd650f683f7dacf1db25368f7f8500a341db88ee9d6955c538f31a6fbd8` returned
128 deferred rows, zero scheduled, and unchanged explicit zero resource
remainders. The deferred IDs exactly covered the queue's candidate, blocked,
unknown and verified-done sets. This remains caller-input dry-run evidence only.

## B3 schedule-gated claim proposal API

The Rust admission crate now exposes `prepare_scheduled_claim`, composing its
existing exact-byte-pinned B1 admission validation with the queue's deterministic
schedule projection. The API accepts one graph snapshot, explicit schedule
inputs and one approval envelope; it only returns a `PreparedClaim` when that
qualified task appears in the preview's scheduled set. It reuses queue
snapshot-binding and candidate-cost checks, then revalidates the graph digest,
current source revision vector, qualified task address, scope and both approval
assertions before constructing the existing B2 event proposal. It does not
change readiness (`unblocked_unknown` remains unknown) or submit the event.

Offline admission regression verifies a selected qualified task returns the
proposal, an unselected peer is refused, unknown capacity cannot select, and a
stale schedule snapshot is refused. These are synthetic contract fixtures;
the authorized current portfolio graph has zero candidates, and the preview
remains caller-input arithmetic. The generic `ClaimJournal` is still not bound
to the external disposable `FileJournal` in this API. Operator/G2 proof
validation, persistent approval provenance, claim append, shared host lease,
coordinator reconciliation and dispatch remain separate gates.

Verification after the final code edit:

```sh
TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Results: formatting clean; admission 17 passed; queue 27 passed; client 14 passed.

## Admission CLI requires schedule selection

The `ozagia-portfolio-admission` proposal CLI now requires `schedule_inputs`
and calls `prepare_scheduled_claim`. CLI tests prove an explicitly costed,
capacity-eligible approved candidate emits the expected `qualified_claim`
proposal; zero capacity and schedule snapshot mismatch both fail with empty
stdout. Existing exact graph digest, source-vector, scope and explicit-approval
checks remain enforced.

`ScheduleInputs` now implements `Serialize` as well as `Deserialize`, allowing
clients and test harnesses to construct the exact versioned input envelope
without duplicating a parallel struct. No scheduler input is authenticated or
reserved by this CLI. This does not bind the external B2 FileJournal or create
an active claim.

Verification after the final edits:

```sh
TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Results: formatting clean; admission 17 passed; queue 27 passed; client 14 passed.

## Current authorized graph admission refusal

Exported a fresh graph from the explicit machine-local `.ozagia/portfolio.json`
manifest and passed those exact graph bytes to the Rust queue and
schedule-gated admission CLI. Snapshot
`f359ecd8996267d354283483dc670b62631c07402e6ec14f62ab55f34163b7bb` has 128
tasks and zero queue candidates. With explicit finite positive schedule
inputs and an exact graph-byte digest, the admission CLI exited 2 with
`TaskNotScheduled` and emitted no stdout. It cannot produce a claim proposal
for this current graph. The no-write smoke used the caller's observed revision
map only as request data; sibling pins are dirty/stale as reported by the graph.
No attempt was made to relax source revision validation or to infer approvals.

This confirms only the offline refusal path over the authorized local graph;
it does not establish claim-journal writes, coordinator admission, host leases,
worker dispatch, or production capacity.
## Rust work interruption replay checks request and attempt provenance

The Rust read-only `work INTENT_ID` journal projection now validates generic
`work.interrupted` records against the canonical exact payload field set and
request fingerprint, work revision, expected-revision pin, and matching active
attempt ID/state/lease generation/outcome. A current-revision operator-stop
fixture closes both work and its matching active attempt; the active attempt
is removed from the resumable projection. A competing attempt ID, tampered
reason with a re-signed record envelope, or an unknown payload field is
rejected. Revocation interruption is explicitly refused pending a scoped
project-revocation evidence join; generic projection does not infer that scope
was revoked.

Verification after the final Rust edit:

```sh
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Result: formatting clean; client 15 passed (2 suites).

A follow-on replay regression binds `attempt.started` to the queued
`lease_generation`. A correctly hash-chained start that changes generation from
7 to 8 is rejected instead of silently replacing the queued epoch. This is a
replay-consistency check; the projection still cannot authenticate or renew a
host lease.

Verification after the final edit:

```sh
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Result: formatting clean; client 16 passed (2 suites).

A matching completion check now requires `attempt.finished.lease_generation`
to equal the active running attempt generation. Regression: a correctly
hash-chained finish at generation 8 cannot close an active generation-7
attempt. Existing success finish projection supplies and retains generation 1.

Verification after the final Rust edit:

```sh
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Result: formatting clean; client 17 passed (2 suites).

Attempt completion replay now validates the exact required payload fields (with
only the optional native dispatch receipt extension), then reconstructs the
canonical `attempt.finished` request hash including its supported optional
current-evidence and lease-generation inputs. Regression re-signs the envelope
after changing completion detail and refuses it as a request-hash mismatch;
separate coverage refuses a mismatched attempt epoch. Matching fixture finish
still projects successfully.

Verification after the final edits:

```sh
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Result: formatting clean; client 17 passed (2 suites).

## Disposable Rust admission-to-B2 journal join

Built and ran a Rust-only scratch integration harness with path dependencies to
this branch's `ozagia-portfolio-admission` and the sibling
`ozagia-project-task-journal`. Its `ClaimJournal` adapter decodes the admission
proposal's exact `qualified_claim_event_json` as the sibling's `Event`, checks
every task/address/snapshot/source-revision/revision/path/owner/generation/
expiry/idempotency/receipt field against the approved claim, then passes exactly
that event to `FileJournal::append`. Cancellation and commit map to their
canonical journal events. The scratch harness writes only its private temp JSONL
journal; no source checkout or project graph is modified.

Three offline integration tests passed. They verify one atomic qualified claim
replays as one event; restarting the adapter and retrying the identical claim
succeeds without a duplicate event; cancellation permits a strictly newer
attempt generation; the cancelled generation cannot commit; the successor can
commit; and a second qualified task with an overlapping active path is refused
without appending. The separately run sibling B2 six-case acceptance harness
covers race/restart, preview requirement, higher-epoch fencing, active conflict
preservation, expired-overlap replay, cancellation, and lost-reply idempotency.

The disposable harness was run with local `B2_JOIN_MANIFEST` set to its
scratch `Cargo.toml`; it passed 3 tests. The simultaneous overlapping-claim
case was rerun five additional times; each run produced exactly one winner and
one replayed event. This scratch harness is a contract canary, not a committed
runtime dependency or production binding: the sibling journal explicitly labels
its file writer disposable and non-production; operator/G2 authentication,
authority to select its journal path, host leases, coordinator ownership,
effect dispatch, and hostile-path production guarantees remain out of scope.
Do not promote this local path join into a published dependency without an
accepted versioned B2 crate/API and deployment-owned path policy.

## Current B2/B3 handoff gate: replay oracle and no-candidate refusal

The external disposable claim-check harness still passes all six acceptance
cases against the current sibling journal: required preview, competing race and
restart, live-claim epoch fencing, active-conflict preservation across re-preview,
expired-overlap replay, cancellation fencing and lost-reply idempotency. The committed bootstrap adapter remains a read-only claim-proposal boundary over
B1 bytes; its `ClaimJournal` trait has no committed production implementation.
The separate `/tmp` contract harness implements the trait against the sibling's
disposable `FileJournal`, as detailed above; that harness did not operate SDK
host leases or project workspaces.

All three bootstrap Rust crates passed the offline acceptance commands:
queue 27, admission 17, client 18; formatting clean for each. A fresh local
manifest projection at snapshot
`659dab13b06e2f79bf88929dfba1df08e134c9d3337234a03b5f474504e3363b` contained
128 tasks and zero candidates. The admission CLI received exact graph bytes,
current graph snapshot/revision inputs, explicit placeholder assertions and
finite schedule bounds; it refused with exit 2 / `TaskNotScheduled` and empty
stdout. The task chosen for the attempted proposal was the first graph row, not
an assertion of eligibility. No journal, lease or dispatch was invoked.

Verification:

```sh
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path "$B2_CHECK_MANIFEST"
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/portfolio-queue/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Limits remain: claims are asserted inputs, not authenticated operator/G2
approvals; B2 host binding, durable coordinator ownership and G2/G3 gates are
not demonstrated by this proposal-only path.

## B1 offline edge acceptance matrix and Rust cycle canary

Reviewed the current offline coverage against B1's explicit edge list. Python
portfolio tests exercise dirty checkouts and stale declared revisions, stale CI
that cannot satisfy completion, revoked-member filtering before plan reads,
dependency cycles, and missing members/plans without inferred membership.
Evidence includes `tests/test_portfolio.py::test_dirty_or_stale_source_revision_cannot_prove_task_readiness`,
`test_stale_ci_cannot_make_completed_task_verified`,
`test_scoped_cli_filters_members_and_links_before_plan_reads`, and
`test_graph_detects_cycles_and_does_not_infer_missing_members`.

Added a Rust unified-client regression for the gap in CLI-level cycle coverage:
a two-node dependency cycle returns `critical_path.state=unknown`, the
incomplete-ordering reason, and no task ordering. It protects against presenting
an arbitrary order as a critical path. This is a synthetic reducer edge case;
the real portfolio CLI parity canary above remains partial due unresolved
source dependencies.

Verification after the final test edit:

```sh
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Result: formatting clean; client 18 passed (2 suites); six focused Python dirty,
stale-CI, revoked-scope, cycle, dangling-edge and missing-member regressions
passed.

## Fresh MR1 route-policy verification and B4 replay canary

Current route-policy verification passed: 30 tests across five suites, format
check clean, and strict Clippy clean with warnings denied. The preserved B4
four-attempt replay canary also passed against this route-policy manifest
(1 test, 13.52s). The preview remains deterministic and offline: inquiry can
exclude unnecessary model assistance, bind route inputs to caller snapshots,
and retain unverified recipient outcomes without selecting or dispatching a
model. Synthetic evidence only; no calibration, provider availability
measurement, capacity reservation, durable claim, or production authority is
established.

Commands:

```sh
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml
TMPDIR="${TMPDIR:-/tmp}" cargo clippy --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml --all-targets -- -D warnings
cd "$B4_CHECKOUT" && OZAGIA_MR1_MANIFEST="$BOOTSTRAP_ROOT/rust/noncore/route-policy/Cargo.toml" PYTHONPATH="$BOOTSTRAP_ROOT/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$BOOTSTRAP_PYTHON" -m pytest -q -p no:cacheprovider tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```
Rerun result: route-policy format and strict Clippy passed, route-policy 30
tests passed, and client 18 tests passed. Environment-variable based B4
invocation passed all 3 replay/request/MR1 tests; disposable journal join passed
3 tests and the external claim harness passed 6 tests.

## Fresh B4 replay, request-boundary, and MR1 joined canaries

Ran the preserved branch-join fixtures from the B4 checkout with
`OZAGIA_MR1_MANIFEST` set to this branch's Rust route-policy crate. The
lost-edit-reply recovery, route request boundary, and four-attempt MR1 replay
canaries all passed: 3 tests, 19.02s. These assert the offline replay adapter's
idempotent recovery, scope/revision/request binding, and accepted/reopened
review credit behavior on the fixture. They do not bind the B2 journal, invoke a
live provider, or authorize dispatch. Local checkout paths stay in the operator's
environment; reproduce by setting `B4_CHECKOUT`, `BOOTSTRAP_ROOT`, and
`BOOTSTRAP_PYTHON` to the preserved fixture and current branch locations:

```sh
cd "$B4_CHECKOUT"
OZAGIA_MR1_MANIFEST="$BOOTSTRAP_ROOT/rust/noncore/route-policy/Cargo.toml" \
PYTHONPATH="$BOOTSTRAP_ROOT/src" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
"$BOOTSTRAP_PYTHON" -m pytest -q -p no:cacheprovider \
  tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply \
  tests/test_harness_native.py::test_bootstrap_b4_route_request_boundary \
  tests/test_harness_native.py::test_bootstrap_b4_mr1_cli
```

## Fresh B1 Python/Rust parity on identical authorized bytes

Loaded the explicitly authorized machine-local `.ozagia/portfolio.json` once
through `ozagia.core.portfolio.load`, wrote that graph projection as the shared
input artifact, and ran the Rust brief, impact, queue and critical-path commands
against those exact bytes. Python `portfolio.brief` and `portfolio.impact` ran
against the same in-memory graph projection. Result: semantic JSON equality for
Python/Rust brief and impact; every client reported snapshot
`07730473ea321bd550b8de50aba74c1b8fd7b2e861e83211b9249f8f6fbfdd63`. Graph
artifact SHA-256: `fe87dcbe28e0409ad45eaaa1c3aae779f37212962e0b0f3477a4d5b2f2f75e03`.
Coverage: 6 explicitly authorized members, 7 plans, 128 tasks, 149 edges.

The real SDK task `ozma-sdk-coherence:interface-intent:I2` resolves to owner
`SDK + controller`, status `blocked`, with blockers `I1` and the unresolved
`R2 candidate` token. Brief reports 3 direct same-plan consumers and 7 total
impact consumers. The exact impact query `Portable Rust resolver and verifier`
matched one task and returned 7 consumers, including cross-project
`ozmaos:ozmads:D3`. Python and Rust critical path were exactly equal: partial,
length 13, unresolved dependencies present. Rust queue covered every task:
68 blocked, 60 unknown, zero candidates, zero verified-done, zero ambiguous.

Reproduce offline with the isolated branch venv and the `ozagia-portfolio`
binary built by the client crate (the shared JSON artifact is private to
`$TMPDIR`):

```sh
export TMPDIR="${TMPDIR:-/tmp}"
TMPDIR="$TMPDIR" .venv/bin/python - <<'PY'
import json
import os
from pathlib import Path
from ozagia.core import portfolio

tmp = Path(os.environ['TMPDIR'])
graph = portfolio.load(Path('.ozagia/portfolio.json'))
assert graph.get('ok'), graph.get('error')
(tmp / 'ozagia-b1-parity-shared.json').write_text(
    json.dumps(graph, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
task = 'ozma-sdk-coherence:interface-intent:I2'
query = 'Portable Rust resolver and verifier'
for name, value in [('brief', portfolio.brief(graph, task)),
                    ('impact', portfolio.impact(graph, query))]:
    (tmp / f'ozagia-b1-python-{name}-shared.json').write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
PY
cargo build --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
BIN=rust/noncore/portfolio-client/target/debug/ozagia-portfolio
"$BIN" brief 'ozma-sdk-coherence:interface-intent:I2' < "$TMPDIR/ozagia-b1-parity-shared.json" > "$TMPDIR/ozagia-b1-rust-brief-shared.json"
"$BIN" impact 'Portable Rust resolver and verifier' < "$TMPDIR/ozagia-b1-parity-shared.json" > "$TMPDIR/ozagia-b1-rust-impact-shared.json"
"$BIN" queue < "$TMPDIR/ozagia-b1-parity-shared.json" > "$TMPDIR/ozagia-b1-rust-queue-shared.json"
"$BIN" critical-path < "$TMPDIR/ozagia-b1-parity-shared.json" > "$TMPDIR/ozagia-b1-rust-critical-shared.json"
.venv/bin/python - <<'PY'
import json
import os
from pathlib import Path

tmp = Path(os.environ['TMPDIR'])
load = lambda name: json.loads((tmp / name).read_text())
graph = load('ozagia-b1-parity-shared.json')
for kind in ('brief', 'impact'):
    python = load(f'ozagia-b1-python-{kind}-shared.json')
    rust = load(f'ozagia-b1-rust-{kind}-shared.json')
    assert python == rust, kind
    assert python['snapshot'] == graph['snapshot_digest']
queue = load('ozagia-b1-rust-queue-shared.json')
critical = load('ozagia-b1-rust-critical-shared.json')
assert queue['snapshot_digest'] == graph['snapshot_digest']
assert critical['snapshot'] == graph['snapshot_digest']
assert critical['critical_path'] == graph['critical_path']
assert sum(len(queue[key]) for key in ('candidates', 'blocked', 'unknown', 'verified_done')) + len(queue['ambiguous']) == len(graph['tasks'])
print('Python/Rust brief and impact identical; queue and critical path match shared snapshot.')
PY
```

A separate assertion script compared the Python/Rust brief and impact JSON
objects, their source snapshot, critical-path output, and queue partition sum.
The manifest's observed sibling pins are not thereby made clean or current;
all CI/readiness and graph completeness limitations remain. Read-only parity is
not task admission or proof that the inferred cross-project impact is a blocking
dependency.

Verification after recording this canary:

```sh
.venv/bin/python -m pytest -q tests/test_portfolio.py
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

The offline Python portfolio regressions and Rust client tests passed; the Rust
queue and critical-path outputs consumed the recorded graph artifact directly.
No source plan, sibling checkout, graph, or journal was written by this canary.
The portable reproduction block was rerun using `TMPDIR` and a fresh shared
graph artifact; semantic Python/Rust brief and impact equality, critical-path
equality, and complete queue-partition assertions passed. The same run rebuilt
the client crate and passed all 18 client tests.

## B4 scripted verification receipts retain call identity

The disposable native-agent repair workflow ran the failing baseline suite,
transactionally applied the repair, ran the passing suite, checkpointed the
change, and obtained two independent injected reviews. Strengthened the
regression to bind each structured developer-test receipt to its original tool
call ID and exact runner/suite/exit/timeout tuple: `baseline-tests` →
`sandbox_python / developer_unittest / 1 / not timed out`, and `post-repair-tests`
→ `sandbox_python / developer_unittest / 0 / not timed out`. This closes an
assertion gap: exit codes were already checked, but previously the test did not
prove that persisted evidence remained linked to the model's distinct calls or
to the declared suite/runner.

Verification after the final test edit:

```sh
.venv/bin/python -m pytest -q tests/test_harness_native.py::test_native_offline_repair_verification_checkpoint_and_independent_review
.venv/bin/ruff check tests/test_harness_native.py
```

Result: 1 test passed; Ruff clean. The complete offline native harness module
also passed after this assertion change: `tests/test_harness_native.py` → 69
passed in 30.50s. Disposable local stubs only; no live model provider or
external checkout.

## Fresh authorized SDK graph parity canary

Re-exported the current local manifest and ran both Python CLI and unified Rust
CLI `brief`, `impact`, `critical-path`, and `queue` over the same graph bytes.
Python helper results and Python CLI JSON for the SDK T2 brief and impact exactly
matched Rust outputs. Critical-path payloads matched after unwrapping the Rust
client's `{critical_path: ...}` envelope. This run observes snapshot
`df37bcd650f683f7dacf1db25368f7f8500a341db88ee9d6955c538f31a6fbd8`: 6 members,
7 plans, 128 task rows, 149 edges. SDK T2 remains blocked and stale, with I1/T0
blockers. Its six declared impact consumers are SDK T3/T4/IQ and Ozagia I5/O2/O4.
Queue preview: 0 candidates, 68 blocked, 60 unknown, 0 verified-done, 0
ambiguous. All CI evidence remains unknown. This is a read-only local projection;
it does not establish portfolio completeness, task acceptance, current authority,
or readiness to claim or dispatch.

Exact read-only command sequence (JSON artifacts saved under `/tmp`):

```sh
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-current-graph.json
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio brief ozma-sdk-coherence:interface-intent:T2 --manifest .ozagia/portfolio.json --json > /tmp/ozagia-current-python-brief.json
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio impact ozma-sdk-coherence:interface-intent:T2 --manifest .ozagia/portfolio.json --json > /tmp/ozagia-current-python-impact.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio brief ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-current-graph.json > /tmp/ozagia-current-rust-brief.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-current-graph.json > /tmp/ozagia-current-rust-impact.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio critical-path < /tmp/ozagia-current-graph.json > /tmp/ozagia-current-rust-critical.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio queue < /tmp/ozagia-current-graph.json > /tmp/ozagia-current-rust-queue.json
```

## B5 offline orchestration capability canary

The current runner APIs already provide a bounded offline seam for B5: native
journal work dependencies drive eligibility; overlapping paths require a
one-way dependency; split workers use isolated checkouts; verifier jobs are
separate from inference; journal pause/resume controls gate further progress;
and persisted attempts/evidence let a replacement controller resume without
relaunching an accepted verifier. The native agent harness separately exercises
a disposable repair, checkpoint, and two injected independent reviews.

Focused canary command:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_split_project_runner.py::test_dependency_order_serializes_overlapping_split_writers \
  tests/test_split_project_runner.py::test_parallel_disjoint_workers_use_isolated_checkouts \
  'tests/test_split_project_runner.py::test_split_dispatch_and_restart_preserve_native_gates[passed]' \
  tests/test_project_runner.py::test_policy_refuses_identical_worker_and_verifier_bytes \
  tests/test_harness_native.py::test_native_offline_repair_verification_checkpoint_and_independent_review
.venv/bin/ruff check tests/test_split_project_runner.py tests/test_project_runner.py tests/test_harness_native.py
```

Result: 5 focused tests passed; Ruff clean. Tests establish disjoint isolated
execution, serialized overlapping dependency, controller restart with a
persisted verifier claim, distinct worker/verifier executable enforcement, and
an offline native edit/checkpoint plus independent injected-review lifecycle.
No live model, actual project workspace, or production authority was used.
This is component-level acceptance evidence only, not the B5 end-to-end
producer/consumer pilot: it does not show two native workers completing a real
producer/consumer change, a stale verifier result being rejected after candidate
change as part of one run, or a second CLI client resuming solely from the graph.


## B5 canary rerun with stale-result refusal

Expanded the focused B5 regression selection to include refusal of ignored-file
candidate drift and mutation by the verifier. Exact rerun:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider \\
  tests/test_split_project_runner.py::test_dependency_order_serializes_overlapping_split_writers \\
  tests/test_split_project_runner.py::test_parallel_disjoint_workers_use_isolated_checkouts \\
  'tests/test_split_project_runner.py::test_split_dispatch_and_restart_preserve_native_gates[passed]' \\
  'tests/test_split_project_runner.py::test_split_fails_closed_after_dispatch_loss_or_candidate_drift[ignored-bytes]' \\
  tests/test_project_runner.py::test_verifier_mutation_is_not_accepted_as_verified_candidate \\
  tests/test_project_runner.py::test_policy_refuses_identical_worker_verifier_bytes \\
  tests/test_harness_native.py::test_native_offline_repair_verification_checkpoint_and_independent_review
.venv/bin/ruff check tests/test_split_project_runner.py tests/test_project_runner.py tests/test_harness_native.py
```

Result: 7 passed; Ruff clean. The runner rejects ignored-file candidate drift
and verifier mutation, while separate cases cover dependency ordering, isolated
disjoint workers, verifier-claim restart recovery, distinct worker/verifier
executables, and native checkpoint plus injected independent review. Still
component-level evidence, not B5's real producer/consumer end-to-end pilot or
second-client resume demonstration.

Additional focused recovery/control command:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider \\
  tests/test_split_project_runner.py::test_native_split_recovery_across_controller_sigkill \\
  tests/test_split_project_runner.py::test_split_keeps_dispatching_with_full_verifier_queue_and_honors_pause
.venv/bin/ruff check tests/test_split_project_runner.py
```

Result: 2 passed; Ruff clean. The SIGKILL fixture restarts another controller
against the same native journal and verifier-job receipt, records each edit and
verifier launch exactly once, and respects dependency and milestone evidence.
The pause case prevents accepting a completed verifier while paused and resumes
after an explicit journal control event. These are fixture-level native journal
checks, not evidence of a second independent CLI process or real portfolio
producer/consumer acceptance.

## MR1 inquiry identity collision refusal

Hardened the Rust read-only route preview so the same affected party or plausible
case cannot be counted twice, including identifiers that become duplicates only
after trimming whitespace. This prevents duplicate identity rows from appearing
to add distinct affected parties or independent uncertainty cases. Added four
regressions for exact and whitespace-aliased duplicates; existing inquiry
behavior and route evaluation remain unchanged.

Verification after the final edit:

```sh
TMPDIR="${TMPDIR:-/tmp}" cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml
TMPDIR="${TMPDIR:-/tmp}" cargo clippy --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml --all-targets -- -D warnings
```

Result: format clean, 31 tests passed across 5 suites, strict Clippy clean.
This remains offline input validation; the inquiry is caller-supplied and does
not establish authorization or actual recipient outcomes.

## B5 disposable producer-consumer and second-client canary

Added a disposable two-task producer/consumer flow to the split-runner suite.
The producer publishes an `ozma_api` definition into its isolated candidate;
the dependent consumer receives the verified producer delta, asserts that API
is present, and produces an integration assertion. Each task is independently
verified using the scripted verifier receipt. The source checkout remains at
its baseline. After both tasks complete, a fresh subprocess invokes the
read-only `ozagia outcomes show --json` CLI against the same journal and
observes the current journal cursor, successful terminal attempt, and exact
work/attempt event lifecycle including dependent milestone completion.

Reproduction and regression command:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py
.venv/bin/ruff check tests/test_split_project_runner.py
```

Result: 21 passed in 10.44s; Ruff clean. The isolated producer and consumer
programs execute their contract assertions inside the verifier against the
exact patched candidates; the consumer's passing result depends on the verified
producer API. This is a deterministic producer→consumer candidate chain and
graph-backed second-process read, but still uses a fixture runner callback and
fake verifier jobs—not two live native-model workers, nor an independent
host/CLI client performing resume or task control. It is not a
portfolio-authorized project run or release acceptance.

## MR1 actual portfolio snapshot refusal canary

Exported the current authorized local manifest and built a route-preview
request for the actual SDK task
`ozma-sdk-coherence:interface-intent:T2`, binding the request to the fresh
portfolio snapshot and the preserved validated MR0 fixture scope
`b4-fixture`. The live graph currently has 6/6 members dirty, with 55 dirty and
73 stale task source pins; there are zero current-source task rows. T2 is
`unknown` status, `blocked` readiness, stale source, with blockers I1 and T0.
The Rust route-policy CLI correctly refused before producing a report: exit 2,
empty stdout, diagnostic `task status or readiness is unknown`. The request and
stderr/stdout receipts are under the caller's `$TMPDIR`, not committed.

This is a real-snapshot refusal canary, not a successful route selection. I did
not rewrite stale task status/revision or pretend an unauthorized source pin was
current. No eligible task exists in the observed projection for a successful
actual-portfolio preview; synthetic task fixtures remain the only positive
preview inputs. Reproduce the fresh graph export with the isolated venv and construct the
request only from its exact graph JSON plus a caller-authorized MR0 fixture; the
`--portfolio-preview` command must keep refusing until source pins and task
state are genuinely current. The exact observed CLI boundary was:

```sh
TMPDIR="${TMPDIR:-/tmp}" .venv/bin/python -m ozagia portfolio graph \\
  --manifest .ozagia/portfolio.json --json > "$TMPDIR/ozagia-current-graph.json"
TMPDIR="${TMPDIR:-/tmp}" cargo run --offline --locked --quiet \\
  --manifest-path rust/noncore/route-policy/Cargo.toml -- --portfolio-preview \\
  < "$TMPDIR/ozagia-mr1-authorized-refusal.json" \\
  > "$TMPDIR/ozagia-mr1-refusal.stdout" 2> "$TMPDIR/ozagia-mr1-refusal.stderr"
# Expected for this observed stale task: exit 2, empty stdout, refusal on stderr.
```

The request construction used `ozagia.core.portfolio.load` over the machine-local
manifest and `ozagia.eval.route_evidence.replay` over the preserved scripted
B4 acceptance fixture, without modifying graph, source, or journal state.

## B1 current authorized Python/Rust critical-path parity

The fresh authorized graph was regenerated and consumed as the exact input to
Rust `critical-path`. Python and Rust `critical_path` objects match exactly for
snapshot `7dc2b07a5510f57ffee68366a94c62dafca77e4c4c3afcf0def0bfef6b7adfe7`:
13 tasks, state `partial`, unresolved dependencies present. Graph counts:
6 members, 7 plans, 128 tasks, 149 edges, 4 rejected rows, 1 unresolved link,
0 ambiguous IDs, 0 omissions, and 128 unknown CI states. Partial is intentional:
this does not claim a complete portfolio ordering or eligible work. Existing
synthetic CLI regression also asserts exact critical-path parity.

Exact reproduction:

```sh
.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-b1-critical-graph.json
CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo run --quiet --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml -- critical-path < /tmp/ozagia-bootstrap-b1-critical-graph.json > /tmp/ozagia-bootstrap-b1-critical-rust.json
```

## B1 current authorized Python/Rust brief and SDK impact parity

Re-exported `.ozagia/portfolio.json` through the read-only graph CLI and passed
the exact graph bytes to both Rust CLI projections. Snapshot
`4c1125ff4c6564e4a7c069649262b4b28e597e359cb8b26ea6f0d8a1fb7385ab` contains
6 members, 7 plans, 128 tasks, 149 edges, 4 rejected rows, 1 unresolved link,
0 ambiguous IDs, 0 omissions, and 128 unknown CI states. Python and Rust brief
objects and impact objects are exactly equal for
`ozma-sdk-coherence:interface-intent:T2`. The brief reports owner `Ozagia +
SDK`, blockers I1 and T0, blocked readiness, and stale source revision. The
impact response declares 6 consumers, including Ozagia I5, O2, and O4. These
are plan-declared relationships only; stale task source, unknown CI, and
unresolved link preclude interpreting them as current implementation or
readiness. No member or plan outside the explicit local manifest was read.

## B1 full offline graph regression verification

Inspected B1 regression coverage and ran the complete Python portfolio test
file plus Rust queue/client suites. Coverage exercises repeatability, dirty and
stale source pins, stale/duplicate CI, dependency cycles, missing members and
plans with no recognized tasks, revoked scope filtering before reads, cross-
client brief/impact/critical-path parity, and non-actionable ambiguous IDs.

Verification after current source inspection:

- `OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b1-full-portfolio .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py` -> 38 passed.
- `TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` -> 27 passed across 4 suites.
- `TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` -> 18 passed across 2 suites.
- `.venv/bin/ruff check tests/test_portfolio.py` -> clean.

Fresh authorized local graph snapshot
`bd70defc547eb05a96e0e172f1c923da7c358b94af569244439f97c0acc8da83` contains
6 explicitly declared members, 7 plans, 128 task rows, 149 edges, 3 rejected
rows, 65 unresolved dependencies, and 1 unresolved link. All 128 CI states are
unknown; task source pins are 55 dirty and 73 stale. There are no reported
member omissions in this manifest, but this does not establish completeness
beyond the explicitly authorized manifest. No task is eligible for verified
done based on current CI evidence.

## B1 authorized brief and impact parity rerun

Re-exported the currently authorized local portfolio graph and ran both Python
and Rust brief and impact clients for SDK `interface-intent:T2` over the same
graph bytes. Full brief and impact JSON objects matched exactly. Snapshot
`41a6942adcb845172b63beb8ead56a12652fc2c73ae33c8d32ca1e432b11bf5b`, 128 task
rows. Both projections report the same six impact consumers (SDK T3/T4/IQ and
Ozagia I5/O2/O4). No client-contract mismatch was found. This is read-only
cross-client parity, not evidence that stale/dirty consumers are current or
approved for action.

Verification after current source inspection:

- `OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b1-contract-tests .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py::test_rust_python_parity_for_snapshot_brief_impact_and_critical_path tests/test_portfolio.py::test_cross_project_impact_links_and_cli_clients_agree` -> 2 passed.
- `.venv/bin/ruff check tests/test_portfolio.py` -> clean.
- `TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check` -> clean.

## B1 fresh SDK cross-project impact retest

Exported a fresh graph from the authorized local portfolio manifest, queried
SDK `interface-intent:T2` in both Python and Rust clients, and compared the
complete impact JSON objects. They are byte-semantically equal. Snapshot
`a749f1f1efc4ac895a94b0cc3f36644487ab92a2ef1fdbbfe76bdadd2d67cf88`: 6 members,
128 task rows and 149 edges. The query matched T2 and surfaced six declared
impact consumers across both `ozma-sdk-coherence` and `ozagia`: SDK T3/T4/IQ and
Ozagia I5/O2/O4. All six consumer source revisions are stale or dirty, and all
CI evidence is unknown. This demonstrates cross-project impact visibility on
the current authorized local plans, not a verified SDK dependency, current
source parity, consumer acceptance, or permission to act.

```sh
.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-sdk-impact-graph.json
.venv/bin/python -m ozagia portfolio impact ozma-sdk-coherence:interface-intent:T2 --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-sdk-impact-python.json
cargo run --quiet --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml -- impact ozma-sdk-coherence:interface-intent:T2 < /tmp/ozagia-bootstrap-sdk-impact-graph.json > /tmp/ozagia-bootstrap-sdk-impact-rust.json
```

## B1 authorized critical-path parity

Compared the Python graph export's critical-path response with Rust
`ozagia-portfolio critical-path` over the exact same fresh authorized graph
bytes. Full response objects matched, including snapshot digest, selected path,
length, and partial/unresolved status. Snapshot
`640a96f8575c288e6b3746ea529ddfd2721f543df908b8004e405a22f70283b5`; the path is
13 tasks and partial because unresolved dependencies remain. This parity result
does not imply a complete portfolio ordering.

## B2 current-source adapter and journal retest

Re-ran the disposable admission-to-`FileJournal` join harness against the
current sibling journal source, alongside the six external journal contract
cases and this branch's admission crate suite. Results: join harness 5 passed
across 2 suites; external contract 6 passed; admission crate 18 passed across
4 suites. Covered qualified event translation, append/retry after a simulated
lost reply, replay after reopen, cancellation fencing, stale snapshot and
active overlap refusal, plus separate journal race/restart and preview rules.

These remain separate offline contract tests: the join binds the disposable
admission API to the sibling disposable writer only in `/tmp`. Caller approval
booleans are synthetic and unauthenticated; no SDK host lease, trusted G2 grant,
production journal, dispatch or project checkout write was exercised.

## B2 disposable admission-to-journal join proof

Built a throwaway Rust harness under `/tmp/ozagia-admission-journal-join` that
implements the admission crate's `ClaimJournal` by serializing its
`ApprovedClaim` as B2 `Event::QualifiedClaim` and calling the sibling
`FileJournal::append`. This validates the interface join without adding a
second journal reducer or changing either source crate.

The two integration tests passed these cases: approved qualified claim append;
ambiguous `unblocked_unknown` capability remains unchanged; simulated lost
reply after durable append followed by exact retry with one event; reopening
and replaying the journal; cancellation fences commit; stale snapshot refusal;
and overlapping active claim refusal without an extra append.

Exact command:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-admission-journal-join-target \
  cargo test --offline --locked \
  --manifest-path /tmp/ozagia-admission-journal-join/Cargo.toml
```

Result: 5 passed across 2 suites (including dependency unit/doc-test suites).
Nine compiler warnings originate in the sibling journal crate. This is a
synthetic offline contract proof only: caller-supplied approval booleans are
not authenticated, the sibling file writer remains explicitly disposable,
the harness is not committed, and this does not establish production authority,
SDK host-lease integration, G2 authorization, live dispatch, or write safety in
any project checkout.

## B2 qualified admission adapter boundary

The admission crate is implemented through a typed `ClaimJournal` interface and
serializes the sibling B2 `QualifiedClaim` wire shape. Its current test journal
is an in-memory contract fake; the disposable external harness independently
exercises the sibling `FileJournal`, but uses legacy preview/claim events and
does not implement or invoke `portfolio-admission::ClaimJournal`. Therefore
there is still no proven end-to-end queue → approval → `FileJournal` adapter
binding. A direct production bind is not safe: sibling documentation labels
that journal writer disposable, and it remains outside this branch. Keep the
boundary explicit; do not duplicate its reducer or promote the file writer into
a production authority. The next valid step needs an approved host adapter (or
a jointly owned offline integration fixture) that translates the typed claim
into exactly one `Event::QualifiedClaim`, calls locked `FileJournal::append`,
and verifies duplicate/lost-reply and replay semantics while retaining host
approval and lease responsibilities.

Verification of current constituent contracts:

- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml` -> 18 passed across 4 suites; this covers proposal validation and a fake journal implementation, not the sibling journal binding.
- `cd /applications/data/projects/ozmadev/integration/ozagia-claim-check && TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-claim-check-target cargo test --offline --locked --manifest-path Cargo.toml` -> 6 passed; separate sibling file-journal contract.

## B2 external offline claim-journal contract retest

Re-ran the disposable external Linux contract harness against the current
sibling `project-task-journal` and this branch's Rust portfolio queue:

```sh
cd /applications/data/projects/ozmadev/integration/ozagia-claim-check
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-claim-check-target \
  cargo test --offline --locked --manifest-path Cargo.toml
```

Result: all 6 contract tests passed, covering race/restart, expired overlapping
claim replay, live-claim epoch fencing, preview conflict preservation,
preview-before-claim, and cancellation/stale sender/lost-reply idempotency.
Build artifacts were directed to `/tmp`; the disposable journal fixtures use
private temporary directories and remove them on teardown. This validates the
external B2 journal contract only, not integration into the portfolio-admission
adapter, SDK host lease, G2 grant, or production authority.

## B5 producer-consumer and cross-client replay rerun

Re-ran the synthetic producer→consumer split-runner acceptance test after the
latest runner and journal changes. Both candidate edits were independently
verified; the consumer received the exact verified producer API delta, both
work items completed in dependency order, and the fixture checkout stayed at
its baseline. A fresh Python CLI process and Rust portfolio client projected
the same journal cursor and completed work state.

Verification after this rerun:

- `OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b5-producer-consumer-state .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_producer_consumer_candidate_is_projected_to_second_cli_client` -> 1 passed.
- `.venv/bin/ruff check tests/test_split_project_runner.py` -> clean.
- `TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-b5-client-target cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` -> 18 passed.

Synthetic callback/verifier and disposable checkout only. This remains short of
B5's required two native workers and independent verifier, coordinator restart
mid-run, and an independent second CLI client resuming/control from the graph;
no live run or production authority was exercised.

## B5 controller SIGKILL recovery canary

Ran the disposable native split-runner recovery fixture that kills the
controller with SIGKILL while a pinned verifier is running. The replacement
controller reuses the in-flight verifier receipt rather than relaunching it,
completes the producer/independent/dependent work exactly once, preserves
producer-before-dependent ordering, and leaves the real fixture source checkout
unchanged. The companion producer-consumer test confirms the same completed
journal is readable by the Python CLI, Rust work projector, and Rust event
inspector.

Verification:

- `OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-resume-b5-crash-state .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_split_recovery_across_controller_sigkill tests/test_split_project_runner.py::test_producer_consumer_candidate_is_projected_to_second_cli_client` -> 2 passed.
- `.venv/bin/ruff check tests/test_split_project_runner.py` -> clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` -> 18 passed across two suites.

Synthetic local crash-recovery only; no operator supervisor replacement,
external checkout, live worker, production claim, or release was exercised.

## MR1 inquiry evidence sufficiency suppresses model routes

Expanded the Rust inquiry regression to verify that both a common acceptable
action and `evidence_sufficient=true` make every supplied route ineligible and
leave selection null. The distinction-required path keeps the model-assistance
permission check, while recipient outcome and contribution remain explicitly
unverified. This is preview gating, not provider availability or dispatch.

Checks after the final test edit:

- `TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check` -> clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml` -> 32 passed across five suites.
- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py` -> 41 passed.
- `.venv/bin/ruff check tests/test_route_request.py` -> clean.
- Preserved B4 offline canary: `test_bootstrap_b4_mr1_cli` -> 1 passed using this checkout's Python source and Rust manifest.

## B4 native repair and independent-review lifecycle rerun

Re-ran the disposable native-agent lifecycle: inspect, failing baseline test,
transactional edit with base-hash receipt, passing post-repair test, checkpoint,
and two injected independent review functions. Persisted test evidence remained
bound to each named tool call and the exact runner/suite/exit/timeout values.
Both reviewers reported no findings; their injected result is not truth
assessment or a live model review.

Verification: `OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b4-lifecycle .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py::test_native_offline_repair_verification_checkpoint_and_independent_review` -> 1 passed; `.venv/bin/ruff check tests/test_harness_native.py` -> clean.

Disposable fixture only. No live provider, project checkout, real journal
admission, or production write was exercised; B4 integration remains bounded by
scripted tool/provider fixtures.

Current offline B4 rerun: preserved B4 `test_bootstrap_b4_mr1_cli` passed
against this checkout's Rust `route-policy` manifest (1 passed); current
native repair, verification, checkpoint and independent-review lifecycle test
passed (1 passed); Ruff on `tests/test_harness_native.py` was clean. The injected reviewers remain scripted functions, not independent human review or
model quality evidence. The canary does not establish production routing,
provider availability, dispatch authority or live agent transfer.

Current recovery rerun also passed the transactional edit lost-reply case,
which reconciles an applied edit without repeating its effect, and interruption
during a tool call, which records uncertainty and never runs the later tool
call: `TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b4-recovery
.venv/bin/python -m pytest -q -p no:cacheprovider
tests/test_harness_native.py::test_transactional_edit_lost_reply_refuses_repeated_effect
tests/test_harness_native.py::test_interrupt_during_tool_call_is_recorded_and_never_retried
tests/test_harness_native.py::test_native_offline_repair_verification_checkpoint_and_independent_review`
-> 3 passed; Ruff clean. These remain offline scripted native-loop tests.

## B5 post-SIGKILL Python CLI and Rust journal projection parity

Extended the controller-SIGKILL native producer/consumer recovery canary to
start the Python `ozagia outcomes show` CLI as a fresh subprocess after recovery.
Its journal cursor and selected current-work state are compared with Rust's
read-only `work INTENT_ID` projection over the same canonical journal bytes.
Both report completed current work after the in-flight verifier was reused and
the dependent consumer passed. This proves these two CLI projections can read
the recovered native run; it does not establish graph-only recovery because the
readers consume the outcome journal.

Verification after the final test edit:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py tests/test_harness_native.py tests/test_project_runner.py
.venv/bin/ruff check tests/test_split_project_runner.py tests/test_harness_native.py tests/test_project_runner.py
```

Result: 111 passed in 48.70s; Ruff clean. Rust invokes the client offline; the
native response fixture remains local and scripted.

## B5 native verifier authority-revocation fence

Extended the native producer verifier race to replace the current approval after
the pinned process exits successfully but before its receipt is reconciled.
`tick()` refuses on the now-unapproved policy before recording verification
evidence or starting the consumer; producer work stays unresolved for operator
reconciliation and the authorized checkout is unchanged. A paired parameterized
case still proves candidate drift after a successful process receipt is recorded
as a failed producer with no dependent attempt. This distinguishes revoked
authority from a failed test: the runner does not infer failure or complete the
attempt when authorization disappears.

Verification after the final test edit:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py tests/test_harness_native.py tests/test_project_runner.py
.venv/bin/ruff check tests/test_split_project_runner.py tests/test_harness_native.py tests/test_project_runner.py
```

Result: 111 passed in 49.88s; Ruff clean. Local scripted provider and verifier;
no dispatch to an external model or project occurred.

## Fresh authorized B1 graph and SDK projection refresh

Exported the explicitly authorized `.ozagia/portfolio.json` graph and ran the
Rust queue, Python brief/impact, and Rust brief/impact reducers on the same
graph bytes. Snapshot `0036dd129925d58bda82b1625c1a9624d00bd93a6e4987fc54a4ac189b2ccda8`:
6 members, 7 plans, 127 tasks, 146 edges, 5 rejected rows, 1 unresolved link,
zero omissions and zero ambiguous IDs. Rust queue: 67 blocked, 60 unknown, zero
candidates, verified-done, or ambiguous. Source pins: 54 dirty, 73 stale, zero
current; all 127 CI states unknown. SDK T2 is owned by `Ozagia + SDK`,
`unknown`/`blocked`, stale, with blockers I1 and T0. Python/Rust brief fields,
impact consumer IDs, and snapshot identities matched on the exact export; the
impact query `T2` matched one task and returned five consumers. All output was
written under `/tmp`; no graph, checkout, or journal was written. This snapshot
offers no B3 runtime candidate.

Commands: `.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json`; Python `portfolio brief`/`impact` and Rust `portfolio-queue`/`portfolio-client brief`/`impact` were run against the exported JSON, with outputs under `/tmp`.

## B5 approval identity boundary audit

The runner already has an offline policy gate requiring owner-approved worker
and verifier executables to have distinct SHA-256 bytes. The focused approval
tests prove an identical executable is refused before the authorization event
is appended; the distinct-executable path proceeds to the next policy check.
The native B5 run uses that approved verifier pin and records its passing
receipt. This establishes implementation/verifier artifact separation only.
It does not establish distinct human/model reviewer identity, independent
judgment, or a separate review event; those remain unmet in the B5 table.

Exact verification:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_project_runner.py::test_policy_refuses_identical_worker_and_verifier_bytes tests/test_project_runner.py::test_approve_rejects_same_worker_verifier_before_journal_authorization tests/test_split_project_runner.py::test_native_workers_complete_verified_producer_consumer_chain
.venv/bin/ruff check tests/test_project_runner.py tests/test_split_project_runner.py
```

Result: 3 tests passed; Ruff clean. Verifier executable separation is not a
substitute for reviewer identity or owner approval of review outcomes.

## B5 native worker stale-verifier-result refusal

Added a stale-result race using a scripted native edit and the actual
SHA-256-pinned verifier process. The producer verifier completes successfully
against the candidate, but the isolated candidate is changed before the
coordinator consumes its receipt. Reconciliation refuses the result, records a
failed producer attempt with no passing evidence, does not call the dependent
native worker or launch another verifier, and leaves the authorized repository
fixture untouched. This validates the stale test-result gate for a native
worker; it is not a cross-process lease or host-authority test.

Exact verification:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_passed_verifier_receipt_is_rejected_after_candidate_drift
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py tests/test_harness_native.py
.venv/bin/ruff check tests/test_split_project_runner.py tests/test_harness_native.py
```

Result after the final edit: focused canary 1 passed; related suites 97 passed
in 46.79s; Ruff clean. All model responses are scripted locally.

## B5 concurrent disjoint native workers and serialized dependent

Added an offline integration case that drives three scoped edits through the
native agent loop with scripted local responses: a producer and an independent
worker enter execution together at a two-party barrier on separate isolated
worktrees; a same-file dependent is admitted only after the producer passes the
real SHA-256-pinned process verifier. All three work receipts pass and the
milestone completes. Assertions check exact candidate bytes in each worker
checkout and unchanged source checkout bytes. This demonstrates native
parallelism for disjoint scopes without allowing overlapping edits to race; it
does not prove external lease enforcement or multi-coordinator admission.

Exact verification:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_parallel_disjoint_native_workers_use_isolated_checkouts
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py tests/test_harness_native.py
.venv/bin/ruff check tests/test_split_project_runner.py tests/test_harness_native.py
```

Result after the last test edit: focused canary 1 passed; both related suites
96 passed in 45.54s; Ruff clean. No model/network endpoint or external repo was
used.

## B5 scripted native workers with controller SIGKILL recovery

Extended the disposable producer-consumer flow to run both edits through the
existing native agent loop with scripted OpenAI-compatible responses and
transactional edit receipts. The independent verifier is the real
`parked_verifier` subprocess, pinned by SHA-256. The producer verifier is held
after checking the candidate while a separate coordinator process owns the
run. SIGKILL terminates that controller; a newly constructed coordinator
resumes from the durable journal and job directory while the verifier remains
running. Durable call and launch markers prove no repeat producer edit or
verifier launch, then releasing the subprocess completes the consumer. Both
verifier receipts pass, the consumer worktree contains the producer's verified
API, the repository fixture remains unchanged, and Rust's independent
read-only `work` projection reports producer, consumer and milestone complete
and not stale.

Exact verification:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_workers_complete_verified_producer_consumer_chain
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py tests/test_harness_native.py
.venv/bin/ruff check tests/test_split_project_runner.py tests/test_harness_native.py
```

Result after the final SIGKILL edit: focused canary 1 passed; both affected
files passed 95 tests in 44.08s; Ruff clean. Workers use scripted local stub
responses, not a live model. The controller is SIGKILLed while the independent
verifier child remains live; this fixture does not prove cross-process claim
lease ownership, authenticated G2, B2 `FileJournal` integration, SDK host lease
enforcement, or production claim reconciliation. The Rust reader is read-only;
no host dispatch or project write occurred.

## B5 native verifier producer-consumer canary

Added an offline split-runner integration test using the real `parked_verifier`
process and a SHA-256-pinned shell verifier. Scripted producer and consumer
workers run only in isolated Git worktrees; the consumer checkout is asserted
to contain the producer's independently verified API bytes. Both process
receipts are passed and bound to their attempt IDs; the dependent milestone
completes. The authorized repository fixture remains unchanged. Exact check:

```sh
TMPDIR=/tmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_verifier_process_checks_producer_before_consumer
.venv/bin/ruff check tests/test_split_project_runner.py
```

The paired rejection canary runs the same process path with an explicit failed
producer receipt. It verifies that the dependent stays queued with no attempt,
the receipt's exit and output remain evidence-bound, and the authorized fixture
checkout is unchanged. Exact checks:

```sh
TMPDIR=/tmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_verifier_process_checks_producer_before_consumer
TMPDIR=/tmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_verifier_failure_keeps_dependent_consumer_gated
TMPDIR=/tmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py
.venv/bin/ruff check tests/test_split_project_runner.py
```

Result: each targeted canary passed; complete split-runner file passed 24
tests in 11.37s; Ruff clean. These are disposable local verifier-process
integration canaries, not live agent or external model runs, project checkout
writes, release approvals or production dispatch.

A third real-process canary lets the pinned verifier read the approved candidate,
then mutates only that isolated worktree before the subprocess returns a passing
receipt. The coordinator rejects the receipt as candidate drift, records no
verification evidence, leaves the dependent without an attempt, and preserves
the fixture checkout. This specifically tests freshness at reconciliation, not
just at process launch.

Exact additional check:

```sh
TMPDIR=/tmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_verifier_pass_is_refused_after_candidate_drift
TMPDIR=/tmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py
.venv/bin/ruff check tests/test_split_project_runner.py
```

Result: stale-receipt canary 1 passed; full file 25 passed in 11.61s; Ruff
clean. All three process canaries use disposable fixtures, not live dispatch.

Current portfolio regression rerun:
`TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-current-b1-rerun
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py` ->
38 passed; offline Rust queue suite -> 27 passed across 4 suites; offline Rust
admission suite -> 18 passed across 4 suites. These exercise projection,
restricted-scope redaction, consumer parity and admission refusal cases, not
live source freshness or authorization.

## B3 authorized graph queue partition and unknown-limits canary

Projected a fresh authorized local portfolio export through the Rust queue and
schedule client. Snapshot
`2c5ed511abad6b8a4645f9e2e5e7dc4bec5da1ccd06f0da74f305f88bf539603`: 6 members,
128 task rows. The disjoint queue partition was 0 candidates, 68 blocked, 60
unknown, 0 verified-done, 0 ambiguous; category counts account for all rows.
With capacity and budget both unknown (even with explicit unit cost for each
candidate), schedule preview selected zero and deferred all 128 rows. This is a
current-snapshot refusal canary, not evidence that no work is possible outside
the declared graph or that caller-supplied capacities would be authoritative.

Exact reproduction (graph and projections remain in `/tmp`):

```sh
.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-b3-queue-graph.json
CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo run --quiet --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml -- queue < /tmp/ozagia-bootstrap-b3-queue-graph.json > /tmp/ozagia-bootstrap-b3-queue-queue.json
```

An offline `schedule` request bound to that exact `snapshot_digest` with
`capacity: null` and `budget_remaining: null` returned no scheduled tasks.
No journal admission, host lease, model dispatch, or project write occurred.

## B3 claim is not host lease: boundary regression

Confirmed the Rust admission adapter preserves `unblocked_unknown` as operator-
approval scope only, emits the exact B2 `QualifiedClaim` wire contract, and does
not itself start a worker or acquire the SDK shared host lease. The separate
six-case sibling journal harness passed race, replay, cancellation, stale epoch,
preview and lost-reply checks. Thus the claim journal enforces its own task/path
claim contract, but the SDK worker host lease remains a distinct authority and
is not established by these tests.

Verification:

- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml --test admission explicit_approval_binds_qualified_task_and_preserves_unknown_readiness` -> 1 passed.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml --test admission emitted_event_matches_b2_qualified_claim_contract` -> 1 passed.
- `TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-claim-check-target cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml` -> 6 passed.

No SDK lease provider, live dispatcher, G2 authority, or production writer was
invoked; no eligible work was claimed for execution.

## B3 pause, resume and admission fencing canary

Re-ran four offline coordinator cases: unapproved policy and out-of-scope edits
cannot progress; an abandoned attempt is reconciled once and pause prevents
further work until resume; retry generations do not implicitly unpause; and the
split runner continues independent work with a full verifier queue but records
no evidence or dependent progress while paused. The tests use disposable
workspaces and synthetic runners; they do not establish a real coordinator
service, durable host lease integration, live actor revocation, or production
write authority.

Verification: `OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b3-controls .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_project_runner.py::test_unapproved_policy_and_out_of_scope_edit_cannot_progress tests/test_project_runner.py::test_runner_reconciles_abandoned_lease_without_replaying_and_obeys_pause tests/test_project_runner.py::test_retry_keys_are_generation_scoped_and_do_not_unpause tests/test_split_project_runner.py::test_split_keeps_dispatching_with_full_verifier_queue_and_honors_pause` -> 4 passed; `.venv/bin/ruff check tests/test_project_runner.py tests/test_split_project_runner.py` -> clean.

## B1 revoked-scope graph omission canary

Ran the focused CLI access regression with a disposable access registry. The
revoked project was filtered before plan-file reads and link traversal; no
hidden project ID, path, content, or unresolved-link artifact appeared in the
scoped graph, brief, or impact output. Python and Rust read clients agreed on
the scoped brief and impact, and changing the hidden member's pin left the
visible snapshot digest unchanged.

Verification: `OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b1-scope-state .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py::test_scoped_cli_filters_members_and_links_before_plan_reads` -> 1 passed; `.venv/bin/ruff check tests/test_portfolio.py` -> clean.

This is a disposable fixture authorization check, not a grant over the actual
portfolio manifest or proof of production identity management.

## B0 malformed manifest refusal canary

Ran the graph CLI against a disposable `/tmp` manifest with duplicate `members`
keys and a sentinel root that must not be read. The command exited 2, emitted a
JSON refusal (`ok: false`, duplicate-key diagnostic, empty members/tasks/edges),
produced no stderr, and left the manifest bytes unchanged. No sibling checkout
or machine-local portfolio manifest was touched.

```sh
.venv/bin/python -m ozagia portfolio graph \
  --manifest /tmp/ozagia-bootstrap-invalid-manifest.json --json
```

## B0 authorized graph repeat-import determinism

Two consecutive executions of
`.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json`
produced byte-identical JSON (`cmp` passed), both written under `/tmp`. The
shared snapshot was `adeb57957459b5b6964231ede2ea3be4146a9e71db4c7bd6c8ca9e9e3f615bfa`:
6 members, 7 plans, 128 tasks, 3 rejected rows, 0 omissions, 1 unresolved
impact link, 0 ambiguous task IDs. This confirms deterministic repeat import
for the current authorized manifest, including its visible nonfatal rejection
and unresolved-link accounting; it does not claim every plan format is
recognized.

## B5 stale verifier receipt fence

Added a split-runner regression for a verifier process that is launched against
a sealed candidate, after which that candidate's checkout bytes change before
the verifier reports success. Reconciliation rejects the stale pass, records no
verification evidence, fails the attempt, and keeps dependent work ineligible;
the verifier is not relaunched. This covers the boundary between dispatch and
receipt consumption, complementary to the existing lost-claim and ignored-file
drift cases.

Verification after the final test edit:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_split_refuses_passed_verifier_receipt_after_candidate_changes tests/test_split_project_runner.py::test_split_resumes_between_evidence_and_attempt_finish` -> 2 passed.
- `.venv/bin/ruff check tests/test_split_project_runner.py` -> clean.
- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py` -> 22 passed.

## B1 importer safety regressions and current authorized queue canary

The focused offline importer suite passed six cases for unpinned dependency
blocking, partial member readiness, cycles and explicitly missing members,
revoked-scope filtering before hidden-plan reads, stale CI, and dirty/stale
source revisions:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_portfolio.py::test_dependency_from_unpinned_source_remains_blocking \
  tests/test_portfolio.py::test_tasks_from_partial_member_are_not_readiness_eligible \
  tests/test_portfolio.py::test_graph_detects_cycles_and_does_not_infer_missing_members \
  tests/test_portfolio.py::test_scoped_cli_filters_members_and_links_before_plan_reads \
  tests/test_portfolio.py::test_stale_ci_cannot_make_completed_task_verified \
  tests/test_portfolio.py::test_dirty_or_stale_source_revision_cannot_prove_task_readiness
```

Re-exported the authorized local graph to `/tmp` and ran the Rust portfolio
client `queue` and `critical-path` projections over those exact bytes. Current
snapshot `6312c12e8edb188b450affb9e6be6845ebc9668f8d91c3e28489fa8ffd727cc8`:
6 members, 7 plans, 128 tasks, 149 edges, 3 rejected rows, 0 omissions, 1
unresolved impact link, and no dependency cycles. Queue reports 68 blocked, 60
unknown, 0 candidates, 0 verified-done, 0 ambiguous; critical path is partial.
No admission was attempted because there is no candidate. The check did not
modify the manifest, plans, checkouts or task journal. Follow-up verification:
`.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py` ->
38 passed; `.venv/bin/ruff check src/ozagia/core/portfolio.py
src/ozagia/portfolio_cli.py tests/test_portfolio.py` -> clean;
`TMPDIR=/tmp cargo test --offline --locked --manifest-path
rust/noncore/portfolio-client/Cargo.toml` -> 18 passed across two suites.

## B4 offline scripted repair, checkpoint, review and interruption canary

Four focused native-agent tests passed with disposable state under
`/tmp/ozagia-bootstrap-resume-b4-native-state`: transactional edit receipt,
post-edit verification, disposable checkpoint plus two injected reviewers,
failed-baseline-to-passing-repair flow, and interruption after a single write
with no retry of the uncertain effect. Command:

```sh
OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-resume-b4-native-state \
  .venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_harness_native.py::test_native_eval_delivers_receipt_after_allowed_edit_batch \
  tests/test_harness_native.py::test_scripted_native_change_reaches_disposable_checkpoint_and_review \
  tests/test_harness_native.py::test_native_offline_repair_verification_checkpoint_and_independent_review \
  tests/test_harness_native.py::test_interrupt_during_tool_call_is_recorded_and_never_retried
.venv/bin/ruff check tests/test_harness_native.py
```

Result: 4 passed; Ruff clean. Reviews were injected deterministic fixtures,
not independent human or model judgments. No live driver, external workspace,
production journal or dispatch was used. B3 still cannot be exercised on a real
task until B2 claim/fencing and SDK host lease contracts plus G2 authorization
are joined; the current authorized queue still has no eligible candidate.

## Fresh authorized B1 Python/Rust SDK brief and impact parity

Exported the explicitly authorized local portfolio with
`.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json`
and passed those exact bytes independently to Python and the Rust portfolio
client. For `ozma-sdk-coherence:interface-intent:T2`, complete brief and impact
objects matched exactly. Snapshot `0d34bbbc9c580fa2d97e95544eab8da0fd9590425b70aa8e62983ba14e43dea6`: six members, seven plans, 128 tasks, 149 edges. T2 remains `unknown`/`blocked`, with I1 and T0 as blockers; this does not support admission or routing. Graph and intermediate outputs were written only to `/tmp`; no manifest, checkout, task journal, or production graph was modified.

## MR1 inquiry recipient-party binding

Inquiry validation now requires the declared recipient ID to occur exactly once
in the nonempty affected-party list. This closes a mismatch where Rust reported
both parties but accepted a recipient outside that set, and Python's envelope
builder accepted duplicate affected parties that the Rust evaluator later
refused. The Python builder rejects missing, unlisted, duplicated, blank, and
malformed party entries before producing the Rust preview envelope; Rust
independently rejects an unlisted recipient. The recipient outcome and model
contribution remain unverified by this preview.

The initial regression run found that a recipient-membership-only check still
accepted duplicate and malformed party lists; validation was tightened to
require a unique, all-nonempty string list before producing an envelope.
Checks after the final edits:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py` -> 41 passed.
- `.venv/bin/ruff check src/ozagia/eval/route_request.py tests/test_route_request.py` -> clean.
- `TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check` -> clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml` -> 32 passed across five suites.

## B3 admission CLI exact proposal binding canary
The same CLI test now asserts `unverified_approval_envelope` equals the complete
input approval object, proving route/attempt/phase/evidence and every other
caller-supplied field survive round-trip unchanged and remain explicitly
unverified. Verification after this added assertion: `TMPDIR=/tmp cargo fmt
--manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check` -> clean;
`TMPDIR=/tmp cargo test --offline --locked --manifest-path
rust/noncore/portfolio-admission/Cargo.toml` -> 18 passed across four suites.

The admission CLI regression now compares the complete emitted qualified-claim
event and read-only capability against independently constructed expected JSON,
not only selected identifiers. This fixes the expected address, snapshot digest,
source revision vector, journal revision, workspace scope, owner, generation,
expiry, idempotency, receipt, qualified task ID, graph-artifact digest, and
`unblocked_unknown` readiness. Existing assertions still preserve the caller's
route, attempt, phase, and evidence only under `unverified_approval_envelope`;
these fields do not enter the B2 wire event or confer authorization. This is a
serialization/provenance regression, not a journal write or dispatch.

Verification after the final test edit:

- `TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check` -> clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml` -> 18 passed across four suites.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` -> 27 passed across four suites.

## B5 split-runner to Rust event-count canary

The producer-consumer split-runner regression now checks the durable outcomes
journal with three independent readers: the Python outcome CLI, Rust work
projection, and Rust journal inspector. In addition to work state and cursor,
the canary compares Rust's full event histogram with the actual journal
envelopes and checks total records against the Python cursor. No journal writes
or dispatch are performed by these readers. A first assertion mistakenly used
the CLI's grouped `event.appended` display rows as a full journal histogram;
the test exposed that mismatch and now derives the expected histogram directly
from canonical JSONL envelopes.

Verification after the final test edit:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py tests/test_portfolio.py` -> 59 passed.
- `.venv/bin/ruff check src/ozagia tests/test_split_project_runner.py tests/test_portfolio.py` -> clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` -> 18 passed across two suites.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml` -> 27 passed across four suites.

## MR1 omitted CI metadata parity

The request builder also now rejects malformed task readiness, blockers, and CI
types before emitting a Rust-consumable document. Regressions cover non-string
readiness, non-array or non-string blockers, non-object CI, and non-string CI
state. Checks after these edits: `.venv/bin/python -m pytest -q -p
no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py` → 37
passed; `.venv/bin/ruff check src/ozagia/eval/route_request.py
tests/test_route_request.py` → clean; `TMPDIR=/tmp cargo test --offline --locked
--manifest-path rust/noncore/route-policy/Cargo.toml` → 31 passed (five suites).
The preserved B4 MR1 canary also passed with this checkout's sources and Rust
manifest: from `/tmp/opencode/ozagia-bootstrap-b4`,
`PYTHONPATH=/applications/data/projects/ozmadev/ozagia-bootstrap/src
OZAGIA_MR1_MANIFEST=/applications/data/projects/ozmadev/ozagia-bootstrap/rust/noncore/route-policy/Cargo.toml
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q
tests/test_harness_native.py::test_bootstrap_b4_mr1_cli` → 1 passed. This is an
offline fixture replay, not a live route or dispatch.

Rust's `PortfolioPreview` defaults omitted task CI metadata, and omitted `ci.state`,
to `unknown`; the Python request builder used to accept an omitted `ci` field
but refused an explicit `"ci": {}`. Python now treats the absent state within
an object as `unknown`, while continuing to reject a null/non-object `ci`.
Regressions cover missing `ci`, empty CI object, explicit unknown/passed/stale/
failed and unsupported state, and non-object CI. This keeps absent evidence in
the unknown bucket instead of assigning a successful state.

Verification after the final Python changes:

- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py` → 37 passed after malformed-input regressions.
- `.venv/bin/ruff check src/ozagia/eval/route_request.py tests/test_route_request.py` → clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml` → 31 passed across five suites.

## MR1 Python request-gate parity

The MR1 Python request builder previously let status/readiness checks diverge
from the Rust portfolio-preview queue contract: missing `status` could pass the
builder, terminal task statuses were not rejected there, and stale/failed or
unsupported CI states were not classified like the Rust queue. It now requires
a nonempty nonterminal status, accepts only `unknown`/`unblocked_unknown`
readiness with no blockers, requires a current source revision, and permits only
Rust-supported CI states (`unknown`, `passed`, `stale`, `failed`) while refusing
stale and failed CI. Malformed terminal prefixes and active task statuses fail
closed, matching the queue's treatment of active work as non-candidate. Added
focused regressions for unknown, terminal, malformed and active statuses,
readiness, and CI parity.

Checks after the final source and test edits:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py
.venv/bin/ruff check src/ozagia/eval/route_request.py tests/test_route_request.py
TMPDIR="${TMPDIR:-/tmp}" cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml
```

Results: 29 Python tests passed, Ruff clean, and 31 Rust tests passed across
five suites. The real-portfolio preview remains intentionally gated: all six
member checkouts are dirty, task source pins are stale, and no current-source
tasks exist. Do not change the machine-local revision pins or infer readiness
from a task's prose status; a positive real-snapshot preview needs genuinely
current authorized source and task-state evidence.

## Cross-client optional metadata parity

Rust portfolio task serialization now preserves whether optional
`unknown_dependencies` metadata was absent instead of manufacturing an empty
array. The synthetic snapshot regression asserts exact Python/Rust brief and
impact object equality for both absent and nonempty unknown-dependency cases;
missing metadata remains distinct from an explicitly present empty list.

Fresh authorized local manifest canary: Python and Rust briefs and impacts for
`ozma-sdk-coherence:interface-intent:T2` agree exactly over snapshot
`50aff6dd255e03ebf933427c64c3f066d58f97a252ca24c59039de8fa592a3b1`. Both
preserve owner `Ozagia + SDK`, blockers `I1`/`T0`, and the six declared impact
consumers including Ozagia O2, O4, and I5. This read-only canary does not imply
readiness or task acceptance.

The regression uses a real offline Python `OutcomeStore` JSONL journal, proves
the approved/evidenced transition projects as `satisfied`, then rebuilds valid
record hashes and chain after removing evidence or changing approval to
rejection, empty/blank evidence lists, or evidence references beyond the
canonical bound. Rust refuses these semantically invalid journals without stdout. A
Rust unit regression also rejects a validly chained history whose referenced
gate was created only after the approval decision. This is evidence validation
for a read-only projection, not authority to mark
work complete or execute effects.

Checks after the final source/test edits:

- `cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check` → clean.
- `TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml` → 12 passed (9 unit, 3 CLI).
- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py::test_rust_satisfied_projection_requires_real_current_evidence_and_approval tests/test_outcomes.py::test_satisfied_requires_outcome_evidence_and_approved_decision` → 2 passed.
- `.venv/bin/ruff check tests/test_portfolio.py` → clean.
- `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py` → 30 passed.

## Fresh B1 snapshot and B5 second-client projection canary

Re-exported the explicitly authorized local portfolio snapshot with
`.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json`
(snapshot `9ef5cd894027a8202a86291f46c4832eee363250b1dd105bbfba6440f8d06ebc`;
6 members, 7 plans, 128 tasks, 149 edges, 3 rejected rows, 1 unresolved link,
0 omissions, 0 ambiguous task IDs, and 128 unknown CI states). Python `brief`
and `impact` for `ozma-sdk-coherence:interface-intent:T2` and Rust
`ozagia-portfolio brief`/`impact` over those same exported bytes matched the
Python response objects exactly. T2 remains unknown and blocked with I1 and T0
as blockers. The declared impact is distinct from dependency: all six impact
consumers match, including Ozagia I5, O2, and O4. The final
canary used snapshot `9ef5cd894027a8202a86291f46c4832eee363250b1dd105bbfba6440f8d06ebc`
with the same 6 members, 7 plans, 128 tasks, and 149 edges; it reconfirmed exact
Rust/Python brief and impact equality. The Rust queue remained 68 blocked, 60
unknown, zero candidates, zero verified-done, and zero ambiguous; there is no
B3 dispatch candidate. Snapshot digests may shift with concurrent dirty source edits;
only outputs sharing the printed digest are compared.

Extended the existing disposable B5 producer→consumer runner canary to pass its
completed canonical Python outcomes journal to the separate Rust portfolio
client `work` projection process. It asserts the Rust reader sees the same
journal cursor, reports read-only authority, and projects producer, consumer,
and milestone all completed and not stale. It reads the fixture journal only;
no live worker, actual project checkout, or journal mutation is involved.

Checks after the test edit:

```sh
OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-resume-b5-state .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py
.venv/bin/ruff check tests/test_split_project_runner.py
```

Result: 21 split-runner tests passed, Ruff clean. Broader focused acceptance in
the same run: `.venv/bin/python -m pytest -q -p no:cacheprovider
tests/test_portfolio.py tests/test_cli.py` → 78 passed;
`TMPDIR=/tmp cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml
-- --check` → clean; `TMPDIR=/tmp cargo test --offline --locked
--manifest-path rust/noncore/portfolio-client/Cargo.toml` → 18 passed across
two suites; Python split-runner plus project-runner tests → 34 passed; selected
B4 offline scripted transaction/repair/interrupt cases → 5 passed; Ruff on the
changed/native runner test surfaces → clean.

## MR1 inquiry gate prevents unnecessary model candidate

Strengthened the offline portfolio route-preview regression to provide 100
matching reviewed accepted attempts per candidate, enough to pass the routine
P95 acceptance floor. In the same pinned fixture, a remaining distinction with
model assistance explicitly permitted makes a route selectable; setting
`evidence_sufficient` then suppresses model eligibility and route selection,
with `ineligible` as the sole assessment reason. This proves the inquiry gate
is behaviorally effective rather than merely masking otherwise-unqualified
routes. No inference or dispatch occurs.

Verification after the test edit:

```sh
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml --test portfolio_preview
TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml
```
## B4 worker-level model, tool, latency and failure telemetry

Coordinator worker records now persist the pinned model option, bounded
elapsed milliseconds, model-turn and total/failed tool-call counts, and sorted
per-tool counts. The scripted failure regression proves the partial worklog contains
these fields even when an edit tool fails and the worker needs review. This
captures failure cost in elapsed time and tool activity without scraping raw
provider output. Backend/model turn failures are tracked separately from tool
failures; tests cover both paths.

Important evidence gap: the coordinator's OpenCode event interface does not
supply monetary cost. Worker receipts preserve prompt and completion token
counts when a backend `Step` event provides them; input and output are tracked
independently, invalid or missing counts stay null with zero observations for
that direction, and no value is inferred from elapsed time. Monetary cost
is still unobserved, so B4 cost comparisons are not qualified. Backend failures
before a usage-bearing step cannot provide token counts through this interface.

Verification after the final edits:

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_agent_terminal.py::test_worker_persists_bounded_model_tool_and_failure_telemetry tests/test_agent_terminal.py::test_worker_keeps_partial_token_usage_directions_unknown tests/test_agent_terminal.py::test_worker_persists_backend_turn_failures tests/test_agent_terminal.py::test_worklog_edit_counts_and_agent_report_are_distinct_from_tool_failures tests/test_agent_terminal.py::test_read_only_worker_keeps_tool_error_when_no_report
.venv/bin/ruff check src/ozagia/harness/coordinator.py tests/test_agent_terminal.py
```
The end-to-end B3 coordinator remains gated by an authorized current-source
queue candidate, accepted B2 journal claim/fencing API, host lease integration,
and G2 authorization binding. B4 scripted inspect/edit/test/checkpoint/review
and interrupt/reconcile paths are covered, but do not establish live model
qualification or independent human/org review. The full current scripted native
agent module also passed: `OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-current-native-state
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_harness_native.py`
→ 69 passed in 30.43s. B5 here is a synthetic producer-consumer run with
independent Python and Rust journal readers, not the full two-native-worker

The offline split-runner restart canary injects a bounded scripted worker
receipt for producer and consumer attempts. It verifies the split runner
allowlists those fields into independent-verification evidence and that the
fields survive journal replay after controller SIGKILL/restart. This proves the
persistence/replay contract for an injected receipt; it does not run the
production coordinator callback. The callback now uses a shared bounded
worklog-summary reader, separately tested against allowlisted metrics, absent
records and exclusion of transcript/detail/cost fields. Token counts in the
canary come from its scripted harness response; monetary cost is not exposed.

Focused verification:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_workers_complete_verified_producer_consumer_chain
TMPDIR=/tmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_worker_telemetry_bounds_and_filters_fields
.venv/bin/ruff check src/ozagia/harness/split_project_runner.py src/ozagia/harness/project_runner.py tests/test_split_project_runner.py
```

Results: native restart test passed; full split-runner file 30 passed;
telemetry-boundary test passed; Ruff clean. The test receipt is synthetic and
does not validate token accounting in the coordinator run or extraction from a
real coordinator worklog. Coordinator `Step`-event token observations have a
separate unit test; monetary cost remains unobserved.
The native producer/verifier revocation canary pins the journal cursor
immediately after replacing the approved policy, then confirms the refused
runner tick changes no journal effects or adds a verifier-dispatch event, leaves
the consumer queued without an attempt, and records no acceptance evidence.
The already-running verifier is only observed; its passing receipt does not
override the revocation gate.

Rust work projection now includes canonical `evidence.recorded` entries as raw
read-only rows, preserving record ID, sequence, source, refs, detail, revision
pin and a stale-revision flag. This is not evidence qualification or acceptance.

The production project-runner callback now uses the tested `worker_telemetry`
reader to carry only model, token observations, turn/tool counts, elapsed time
and worker status from the coordinator worklog. The two-worker producer-consumer
SIGKILL/restart canary now drives the actual `Coordinator` callback offline by
scripted backend `Step`, `Tool`, and `Ozagia` events, then confirms its persisted
model/token/tool summary survives split-runner evidence recording, Python
journal reopen, and the Rust `work` projection. It separately runs the existing
native edit fixture; these are scripted component receipts, not live provider
calls or monetary-cost evidence. Focused verification:

```sh
TMPDIR=/tmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_project_runner.py tests/test_split_project_runner.py
.venv/bin/ruff check src/ozagia/harness/project_runner.py tests/test_project_runner.py tests/test_split_project_runner.py
```
The summary reader reads at most 65,537 bytes before rejecting a record larger
than 64 KiB, so concurrent file replacement cannot bypass the cap. It refuses
missing, invalid UTF-8, non-object and oversized worker records, and filters
transcript, detail, and monetary-cost fields. After adding the strict read-bound
and invalid-UTF-8 cases, runner tests passed (44 total) and Ruff was clean. The
scripted coordinator path proves worklog extraction through independent journal
replay; it does not measure live provider behavior or monetary cost.
The native two-worker producer-consumer controller-SIGKILL canary reads the
same persisted telemetry through Python journal replay and the Rust `work`
projection, asserting both workers' model and token counts from the Rust view.

Verification after the final changes:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_workers_complete_verified_producer_consumer_chain
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py
CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
.venv/bin/ruff check src/ozagia/harness/split_project_runner.py tests/test_split_project_runner.py
```
Results after the evidence-projection regression tests: Rust format check clean;
portfolio-client 19 tests passed across 2 suites; native restart canary 1 passed;
Ruff clean.

Evidence freshness is now computed against the final intent revision, not only
the revision active when an evidence event was replayed. The projection also
rejects evidence pinned to a syntactically valid but never-submitted revision.
Offline reducer coverage exercises current evidence, evidence recorded after a
later revision remaining stale, and unknown-revision refusal. Evidence stays a
raw projection; it does not establish validation or approval.

The Rust evidence projection now applies canonical evidence bounds without
upgrading evidence trust: source text is canonicalized and limited to 300
Unicode characters, refs are unique canonical strings with the 32-item/512-
character bounds, and nullable detail is limited to 2,000 Unicode characters.
Reducer tests reject whitespace-noncanonical sources, duplicate refs, and
oversized ASCII and multibyte detail.

Verification after the Unicode-bound regression:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_workers_complete_verified_producer_consumer_chain
```
Result: format check clean; 19 Rust tests passed; native evidence canary passed.

Verification after these final Rust edits:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_workers_complete_verified_producer_consumer_chain
```
Result: format check clean; portfolio-client 19 tests passed; native callback
SIGKILL/restart evidence canary passed.
Final verification after these edits:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/tmp/ozagia-bootstrap-rust-b1-target .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_workers_complete_verified_producer_consumer_chain
```
Result: format check clean; 19 Rust tests passed across two suites; SIGKILL/
restart telemetry canary passed.
portfolio run or production restart/claim coordinator.

## 18 December source-to-queue trace and B2 join

The authorized manifest `.ozagia/portfolio.json` was exported as graph snapshot
`36997e986e1f0db1dd461f8b9be2a473e2c9f09e2abac6c9a8c2b22cbcaec052`; the Rust
queue output carried the same snapshot digest. It reports zero candidates, 67
blocked, 60 unknown, zero verified-done, and zero ambiguous tasks. I traced
exactly one existing unclaimed SDK task, `ozma-sdk-coherence:sdk-coherence-01:C0`:

- The owning plan is `docs/sdk-delivery-dag.md`, row C0, owner `SDK + controller`,
  state `candidate`, with no declared prerequisites.
- Manifest source pin: `025969f299d83e4dd892fed785a282759ce569f6`.
  Observed checkout HEAD: `c7f4985d649197d482f3de560225effba69e7394`; the
  checkout has a local modification to `docs/sdk-delivery-dag.md`, so the pin is
  stale. Its changed A3 row is not used as evidence for C0.
- No CI receipt is supplied for this task. The owning C0 acceptance requires
  exact frozen SHA/pin/history and migration evidence; local source text alone
  cannot satisfy it.
- Queue classification: `unknown`, source revision `stale`, no candidates.
  No task was made eligible. Smallest missing facts: an authorized clean
  source revision/pin for the task and a task-bound CI receipt from the named
  SDK/controller owners. Do not substitute this local checkout or infer a
  passing CI result.

The existing disposable `/tmp/ozagia-admission-journal-join` adapter was rerun
against the B2 `FileJournal` and this branch's portfolio-admission and queue
crates. It binds the typed approved claim fields to one `QualifiedClaim` event,
then exercises concurrent overlapping claims (one winner), replay after
restart, exact lost-reply retry, cancellation/fencing, stale-snapshot refusal,
and overlap refusal without a second append. The adapter is external and
unchanged. SDK's RL1 handoff confirms the host capacity/lease authority is
OzmaOS's `DurableResourceGraphLeaseModel`; task claim epoch and host lease epoch
are distinct. Its current owner reports no renewal API and no B3 integration.
Consequently this offline join stops before host lease acquisition, and does
not establish host authority, G2, or dispatch eligibility.

Focused offline verification, single build job; artifacts under
`/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target`:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path /tmp/ozagia-admission-journal-join/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
```

Results: the disposable integration passed 3 binary tests and 2 integration
tests; admission passed 18 tests; queue passed 27 tests. The first attempt set
`TMPDIR` to the `/applications/data` build directory and failed with
`InvalidPath`; the journal's secure temp-path rules require `/tmp`. Rerunning
with `TMPDIR=/tmp` passed. The integration emitted nine unused-code warnings
from its binary test harness; these do not affect the passing assertions. No
source graph, journal, workspace, or external checkout was written.

## OzmaOS host-lease API gate

Inspected OzmaOS `core/ozmad/src/model/resource_graph_lease.rs` and the SDK's
RL1 boundary. OzmaOS exposes `DurableResourceGraphLeaseModel::{open,
open_on_kernel_boot,open_for_boot,observe_node,observe_node_sequence,grant,
grant_on_node,renew,begin_fence,confirm_fence,authorize,lease,held_capacity,
record_reclamation_receipt}`. The durable wrapper serializes state transitions
and keeps leases held across a changed boot; renewal CAS binds the existing
lease ID, owner, lease epoch, OS fencing token, expiry and TTL, while preserving
the OS fencing token. Fence confirmation needs an accepted newer token and
explicit effect-drained acknowledgement; reclamation receipts are separate.

This is a deterministic host model/wrapper, explicitly not a mesh authority or
backend fencing proof. The inspected OzmaOS path is not yet connected to the
B3 coordinator or the B2 adapter. There is no safe bootstrap-only join: calling
these functions from this branch would invent authenticated host identity,
capacity observations, workload digest binding, and the backend fence
acknowledgement. Those facts must come from the OzmaOS host owner and actual
backend; do not synthesize them in fixtures or claim that `grant` means an
external lease exists. B3 remains gated before any effect. The exact next
interface boundary is an OzmaOS-owned authenticated adapter returning a
persisted host lease receipt and fencing identity, with its test authority
clearly separate from the deterministic model.

## Fresh same-snapshot B1 SDK impact parity

Re-exported the authorized local manifest to `/tmp/ozagia-bootstrap-b1-shared-current.json`, then ran Python and Rust impact projections for
`ozma-sdk-coherence:interface-intent:I2` against the same graph bytes. Both
outputs were identical and bound to snapshot
`5b6d5bc4d6c2fd69df4d2046e63f18f9d57ab12b57d9a9d7739d6dc54bd2d284`. They
returned the SDK I2 task as `blocked`; seven consumers were visible, including
`ozmaos:ozmads:D3`. The explicit media impact edge to
`ozma-media:media-fulfilment:R-media.impl` remains `unresolved` and is excluded
from consumers. This demonstrates impact visibility without upgrading readiness
or treating the unresolved link as a dependency.

Commands:

```sh
.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-b1-shared-current.json
.venv/bin/python -m ozagia portfolio impact 'ozma-sdk-coherence:interface-intent:I2' --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-python-impact-same.json
rust/noncore/portfolio-client/target/debug/ozagia-portfolio impact 'ozma-sdk-coherence:interface-intent:I2' < /tmp/ozagia-bootstrap-b1-shared-current.json > /tmp/ozagia-bootstrap-rust-impact-same.json
```

Assertions verified Python/Rust JSON equality, snapshot identity, blocked
readiness, OS consumer visibility, and unresolved media-link exclusion. After
this canary: `tests/test_portfolio.py` passed 42; Rust portfolio-client passed
19 tests across its binary and CLI suites; Rust portfolio-view passed 14; Ruff
on the Python portfolio implementation, CLI and tests was clean. All build
artifacts used `/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target`,
with one Cargo job. No graph, checkout, journal, or production state was
written. This does not change the earlier C0 eligibility refusal or B2/G2/
host-authority gates.

## B1 queue-to-admission snapshot identity regression

Added an offline Rust admission test that first runs the portfolio queue on the
fixture graph, selects qualified task `sdk:p:T1`, then passes the exact queue
snapshot digest and candidate identity through schedule-gated claim preparation.
The assertion binds the queue candidate, returned capability, claim, graph
artifact digest and unchanged readiness. This tests the pure B1→B3 proposal
seam; no journal append, production approval, host lease, or dispatch occurs.

Verification:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Format check clean; admission passed 19 tests, including the new queue-to-
admission test; portfolio-client passed 19 tests across two suites. While
writing the test, first assumptions that only T1 would be queue-eligible were
falsified (both fixture tasks are eligible), so the test now explicitly selects
T1 by ID; the final run passed. This integration does not bridge the host
resource authority or qualify actual queue readiness.

## Fresh scripted B4 journey and B5 restart recovery

Reran the exact B5 native producer/consumer recovery canary together with the
entire native agent harness module on the current checkout:

```sh
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-autonomous-native .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_native_workers_complete_verified_producer_consumer_chain tests/test_harness_native.py
```

Result: 70 passed in 32.58s. The B5 canary exercises scripted native edits on
isolated worktrees, a real SHA-256-pinned process verifier, controller SIGKILL
and restart, and Python plus Rust read-only projections over the resulting
journal cursor. The native module reruns the scripted inspect/edit/test/repair,
checkpoint/review and tool-interruption cases. All model responses are stubbed;
no live provider, production queue, host lease, external dispatch or authorized
project write was involved. This confirms the local component seam only; the
bootstrap exit still requires an authorized current-source task, B2/G2 and
host-lease integration, independently authorized acceptance and a clean-start
portfolio run with incumbents absent.

## 18 Dec local integration checkpoint

Committed the remaining tracked bootstrap change (`2c880361bb`, portable MR1
smoke output path). No bootstrap-only branch merge was needed; the required
portfolio queue/view/admission/client and route-policy code and tests are
already in the `feat/ozma-bootstrap` history. Rust migration branches and
`main` were not integrated.

Final single-job Rust verification, using the isolated data-volume target and
offline dependencies:

```sh
export TMPDIR=/tmp
export CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target
export CARGO_BUILD_JOBS=1
cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
cargo test --offline --locked --manifest-path rust/noncore/portfolio-view/Cargo.toml
cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml
```

All passed: queue 27, view 15, admission 19, client 19, route-policy 33;
format check clean. No production journal/graph write or dispatch occurred.
Build artifacts under the crate `target/` directories remain untracked and
uncommitted; they were not deleted. Remaining operational blocker: the current
portfolio snapshot has no eligible queue candidate because SDK/media sources
are stale and Ozagia task evidence is dirty/unknown. No push, tag, pin change,
cutover, force operation, or worktree removal was performed.

## B2-B3 Ozagia-owned task eligibility gate

Checked the Ozagia member rows in this same B1 snapshot as an alternate local
pilot candidate. The source revision is clean at the commit level
(`aed099407b9ae806f6c8a09e3cc22c037712849b` declared and observed), but the
member has a nonempty dirty digest and every one of its 54 task CI records is
`unknown`; the snapshot contains no CI receipts. The queue reports no Ozagia
candidates. Completion-like status prose does not override dirty source or
missing prerequisite/CI evidence. No local task currently passes the shared
queue gate, so no claim or route request is authorized by this snapshot.

## B2-B3 media plan queue refusal from current scoped snapshot

Checked the same B1 snapshot for an independent media task. Its source vector
pins `ozma-media` declared at `fcd41b0bce26ec7d92185374e06b02e019e10326` but
observes `9af2dfd962e3a54d583d4033b8bdf547f8b82ee0`. All nine
`ozma-media:media-fulfilment:Phase0` through `Phase8` rows are `unknown`, have
`source_revision_state: stale`, and carry no task-level CI receipt; the graph's
`ci_evidence` object is empty. The Rust queue projection reports no media
candidates and leaves all nine unknown. No current-revision unclaimed media
row exists in this snapshot, so there is no B2 proposal candidate.

The exact next gate is a fresh authorized media snapshot after the source
owner reconciles the declared/observed revision and supplies authoritative
phase-level task/CI evidence. I did not inspect or change media files, infer
readiness from historical context, or construct a synthetic claim.
## B2-B3 real SDK C0 source and CI eligibility trace

Traced `ozma-sdk-coherence:sdk-coherence-01:C0` from the B1 snapshot
`db4fa073620167b2a713cf943997ee10a4ace9c889e4571e045c26ac1c8ba4f8`.
The row is described in the SDK plan at `docs/sdk-delivery-dag.md:57`:
old/new readers at `86be6a6` and `5a99252`, plus four-schema migration,
remain open. The local authorized SDK source checkout is at
`ee31db66b46d0a6d83caec1d0863abea0c9d4799`, while this snapshot's declared
revision is `025969f299d83e4dd892fed785a282759ce569f6`; the source is therefore
stale. The checkout also has an uncommitted change to the task DAG. Snapshot CI
summary has 127 unknown receipts, and `ci_evidence` is empty; C0's own receipt
states `no CI receipt supplied`. Dependencies are empty, but this does not
remove the source freshness or missing-evidence gate.

Ran the read-only queue projection against the exact saved snapshot:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo run --quiet --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml -- queue < /tmp/ozagia-bootstrap-b01-graph.json > /tmp/ozagia-bootstrap-c0-queue.json
```

C0 is `unknown` with `source_revision_state: stale`, not a candidate. The
precise missing owner action is SDK + controller completing and recording the
pinned old/new-reader and four-schema migration evidence, followed by a fresh
snapshot at the reviewed source revision. No readiness was inferred, no claim
was proposed, and the uncommitted external plan edit was left untouched.

## B0-B1 portfolio task identity whitespace alias refusal

The task projections previously checked that plan/local-ID fields were
nonempty after trimming and delimiter-safe, but did not require the source
fields themselves to be canonical. A qualified ID containing a leading or
trailing space could therefore be selected by brief/impact and might also be
considered a queue candidate. Portfolio queue and view now reject identities
whose plan or local ID differs from its trimmed form. Added queue cases for
leading/trailing whitespace on both identity fields and view cases proving
brief and impact refuse whitespace-aliased task identities.

Verified after the final code edit, offline with a single Cargo build job:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/portfolio-view/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

Results: queue 27 tests, view 15, and portfolio-client 19 total tests passed.
The change is limited to canonical identity validation; it does not change
authorization or task readiness semantics.

## Fresh joined B2 journal and portfolio-admission contract rerun

Re-ran the disposable external adapter at `/tmp/ozagia-admission-journal-join`
against the B2 journal crate in the isolated hardening worktree and this
branch's portfolio-admission/queue crates, with one Cargo job and target files
under `/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target`.
The join passed 5 tests: three binary unit cases and two integration cases.
They verify qualified task/address and snapshot/source binding into one
`QualifiedClaim`, a single winner under overlapping concurrent claims, active
overlap refusal, exact retry after restart, cancellation fencing an old
sender, and refusal for stale snapshot. Portfolio-admission passed 19 tests;
portfolio-queue passed 27 tests.

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path /tmp/ozagia-admission-journal-join/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
```

The harness is an external disposable fixture and was not modified. It binds
synthetic approval assertions to the journal event; these tests do not
authenticate operator/G2 approval, perform workspace-root authorization,
acquire the SDK host lease, validate a backend fencing receipt, or authorize
dispatch. No production graph/journal or external checkout was written.

## Rust MR1 preview refuses stale current-portfolio task C0

Built an offline preview fixture from the current authorized B1 graph export
and the route-policy example, binding the example's replay scope to the
caller-approved fixture scope and the inquiry to the graph's exact snapshot
digest. Requested `ozma-sdk-coherence:sdk-coherence-01:C0`, whose source
revision is `stale` in that graph. Rust returned exit status 2, emitted zero
stdout bytes, and reported `task source revision is not current`; no route
assessment or selection was produced. This is the expected fail-closed B3
boundary, not successful routing or authority.

The Python request builder also correctly refused an earlier fixture attempt
whose replay scope did not match the supplied caller scope. The final Rust
canary used the internally consistent `scoped-snapshot-01` replay fixture,
with the current graph snapshot digest bound separately to the inquiry.

```sh
jq '{schema,scope,attempts,observations}' rust/noncore/route-policy/portfolio-preview.example.json > /tmp/ozagia-bootstrap-stale-c0-replay.json
DIGEST=$(jq -r .snapshot_digest /tmp/ozagia-bootstrap-b01-graph.json)
SCOPE=$(jq -r .replay.scope rust/noncore/route-policy/portfolio-preview.example.json)
jq --slurpfile graph /tmp/ozagia-bootstrap-b01-graph.json --arg digest "$DIGEST" --arg scope "$SCOPE" '.portfolio=$graph[0] | .task_id="ozma-sdk-coherence:sdk-coherence-01:C0" | .replay_scope=$scope | .replay.scope=$scope | .inquiry.evidence_snapshot_digest=$digest' rust/noncore/route-policy/portfolio-preview.example.json > /tmp/ozagia-bootstrap-stale-c0-preview.json
CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 TMPDIR=/tmp cargo run --quiet --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml -- --portfolio-preview < /tmp/ozagia-bootstrap-stale-c0-preview.json
```

No live inference, route dispatch, quota reservation, graph write, or sibling
checkout write occurred. The synthetic route candidates in the pinned example
are not claims about current provider availability or approval.

## B3 inquiry acceptable-action input validation

The Rust portfolio route preview now refuses inquiry cases containing
whitespace-padded or duplicate `acceptable_actions` identifiers. These values
are used to determine whether one action is acceptable across every plausible
case; rejecting aliases avoids treating duplicate/malformed identifiers as
separate evidence or normalized consent. Added regression cases for both forms.

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml -- --check
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml
```

Format check clean; route-policy suite 33 passed across 5 suites. This is
strict offline preview-input validation only; it confers no route authorization,
provider dispatch, or host capability.

## Current MR1 replay-projection boundary audit

Reviewed `normalize_replay` and `evaluate_parts` in the Rust route-policy
crate. MR0 observations are rejected unless event IDs and qualified attempt
keys are unique, a matching completed attempt exists, and any attempt verdict
matches the observation exactly. Attempts with duplicate composite keys,
verdicts without decisions, repeated verdict IDs, non-completed verdicts, or
route-ID/decision mismatches refuse evaluation. Scoring additionally requires
matching phase, route ID, catalog ID, model revision, execution profile and
rubric; first reviewed evidence per task revision is counted once, and a
reopened verdict gets no credit. No source defect was found, so no redundant
regression was added.

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml
```

Result: 32 passed across 5 suites. This validates the offline simulator's
current replay projection contract only; it does not qualify raw journal
access, upstream MR0 evidence authorization, statistical independence, or
production dispatch.

## B5 second-client observation during an in-flight producer/consumer chain

Extended `test_producer_consumer_candidate_is_projected_to_second_cli_client`
to invoke the Python outcomes CLI and Rust read-only `work` projection
immediately after producer completion, before the consumer is run. Both
independent processes read the same journal cursor; Rust reports the producer
completed and the dependent consumer still queued or running. The existing
end-of-chain checks still assert final cursor and completion. This verifies
mid-run observation from durable state; it does **not** test a second client's
ability to issue control, claim work, or resume the coordinator.

```sh
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b5-second-client .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_producer_consumer_candidate_is_projected_to_second_cli_client
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b5-second-client-suite .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py
.venv/bin/ruff check tests/test_split_project_runner.py
```

Results: targeted case 1 passed; split-runner module 30 passed; Ruff clean.
Fixture mutations and scripted verification remain confined to disposable temp
repositories. Native model-provider responses, when exercised elsewhere in the
module, are stubbed; this test uses scripted workers and read-only clients only.
No host lease, external authority, live dispatch or authorized checkout write.

Current B5 concurrency and refusal canaries were also rerun:

```sh
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-current-b5 .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_split_project_runner.py::test_parallel_disjoint_native_workers_use_isolated_checkouts tests/test_split_project_runner.py::test_native_verifier_failure_keeps_dependent_consumer_gated tests/test_split_project_runner.py::test_native_verifier_pass_is_refused_after_candidate_drift tests/test_split_project_runner.py::test_native_split_recovery_across_controller_sigkill
```

Result: 4 passed in 3.55s. These cover parallel native writers on disjoint
worktrees with dependent serialization, failed verifier leaving downstream work
gated, candidate drift refusing a passed verifier receipt, and a SIGKILL during
an in-flight process verifier without duplicate launches on resume. This
synthetic fixture evidence does not supply shared host lease enforcement,
production B2 claim authority, or live dispatch approval.

The B2 six-case disposable journal contract and portfolio-admission suite were
rerun on current source with one Cargo job and the isolated
`/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target` directory:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
```

Results: B2 contract 6 passed; admission 19 passed. Admission already checks
qualified project/plan/local task agreement, source pin state, exact graph
artifact digest, same-snapshot scheduled candidate, and case-insensitive
workspace path collisions. No new regression was warranted. These remain
separate proofs: the B2 harness tests its disposable journal, whereas
portfolio-admission tests a fake journal. The missing link is still the
production-approved host adapter and authenticated G2/host-lease authority;
this run does not join the six B2 tests to the admission adapter.

## Fresh B0-B1 graph, queue and importer safety audit

On the current checkout, `tests/test_portfolio.py tests/test_cli.py` passed 82
tests and Ruff passed on the portfolio implementation, CLI and tests. Four
explicit edge-case regressions also passed: revoked-scope filtering before
hidden plan reads, stale CI not proving completion, dirty/stale source pins
remaining unknown, and malformed impact-link diagnostics remaining scoped.

A fresh graph export from the explicit `.ozagia/portfolio.json` manifest was
piped unchanged to the Rust queue CLI. Both shared snapshot
`1cf556efefb392fe593195416a9005c8eaa6790d2dc9c9c9a644af9e5f0aa80d`. Graph
contains 6 members, 7 plans, 127 task rows, 146 edges, 5 digest-only rejected
rows and 1 unresolved link; omissions and ambiguous IDs are zero. Queue reports
0 candidates, 67 blocked, 60 unknown, 0 verified-done and 0 ambiguous. All 127
CI states are unknown. Therefore current portfolio export has no eligible
unclaimed work; these counts are snapshot facts, not evidence of completeness
or acceptance.

## Fresh B0-B1 cross-project CLI and Rust client demonstration

Ran the shared portfolio `graph`, `brief` and `impact` CLI commands using the
explicit local `.ozagia/portfolio.json` plan manifest, then piped the exact
JSON graph bytes into Rust `portfolio-queue` and `portfolio-client impact`.
The shared export had 6 members, 7 plans, 127 task rows, 146 edges, 5 rejected
rows, and one unresolved impact link; no omissions or ambiguous task IDs. The
queue projection returned 0 candidates, 67 blocked and 60 unknown.

The bounded brief for `ozma-sdk-coherence:interface-intent:I2` points to
`docs/interface-intent-plan.md:34`, preserves its `SDK + controller` owner,
unknown status, blocked readiness, same-plan consumers `I3/I4/I5`, and source
snapshot `db4fa073620167b2a713cf943997ee10a4ace9c889e4571e045c26ac1c8ba4f8`.
Its impact query reaches the declared downstream tasks in SDK plus
`ozmaos:ozmads:D3`, spanning two projects. Rust and Python impact JSON are
byte-semantically equal after key sorting on the same graph bytes. Downstream
readiness remains blocked/unknown; this demonstrates declared impact, not
that SDK work is accepted or that an impact edge is a dependency.

```sh
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b01-e2e .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-b01-graph.json
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b01-e2e .venv/bin/python -m ozagia portfolio brief ozma-sdk-coherence:interface-intent:I2 --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-b01-I2-brief.json
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b01-e2e .venv/bin/python -m ozagia portfolio impact ozma-sdk-coherence:interface-intent:I2 --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-b01-I2-impact.json
CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 TMPDIR=/tmp cargo run --quiet --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml < /tmp/ozagia-bootstrap-b01-graph.json > /tmp/ozagia-bootstrap-b01-queue.json
CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 TMPDIR=/tmp cargo run --quiet --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml -- impact ozma-sdk-coherence:interface-intent:I2 < /tmp/ozagia-bootstrap-b01-graph.json > /tmp/ozagia-bootstrap-b01-I2-impact-rust.json
```

No additional B0-B1 code gap emerged in this audit. Existing offline regression
coverage remains the guard for access-before-read, stable shared snapshots,
unknown/stale source and CI semantics, malformed links, and Python/Rust view
parity. Manifest roots are explicit local planning inputs; this is not a claim
of whole-portfolio completeness or authority to write in member repositories.
The focused current-source checks passed: portfolio + CLI Python tests 82;
portfolio/Rust-client/queue Ruff checks clean; Rust portfolio-client tests 19;
Rust portfolio-queue tests 27.

```sh
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-b01-regress .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py src/ozagia/portfolio_cli.py tests/test_portfolio.py tests/test_cli.py
CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml
CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 TMPDIR=/tmp cargo test --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml
```

## 18 December real-task eligibility trace: SDK C0

Selected `ozma-sdk-coherence:sdk-coherence-01:C0` from the explicitly listed
SDK delivery plan. The manifest pins SDK source `025969f299d83e4dd892fed785a282759ce569f6`;
the observed checkout is `ee31db66b46d0a6d83caec1d0863abea0c9d4799` and has one
dirty entry, `docs/sdk-delivery-dag.md` (dirty digest
`e5aac048e1134f8b21ca4fb4348764b9c0d4d35f3dea74d6f45186f81a4b02e9`). The
imported C0 row is `candidate`, explicitly owned by `SDK + controller`, has no
declared prerequisites, and names `docs/sdk-delivery-dag.md:57`; it is not
queue-ready because its `source_revision_state` is `stale` and its CI receipt
is `unknown` (`no CI receipt supplied`).

The C0 acceptance text requires immutable frozen SHA/pin/FS0 and 82/4 history
evidence, pin-only commits and schema/proto/generated deltas, with runtime
consumers unchanged; it also explicitly leaves old/new reader runs at
`86be6a6`/`5a99252` and four-schema migration required. The existing baseline
`docs/fs0-data-compatibility.md` records portable-app reader evidence and
identifies missing schemas and unresolved migration semantics; it does not
supply the task's outstanding complete four-schema migration proof. No
candidate-specific CI receipt was in the authorized snapshot. Therefore the
smallest blockers are owner confirmation of the intended C0 plan revision
(the pinned commit versus the current dirty checkout), a reviewed/clean source
snapshot, and linked evidence for the remaining historical-reader/schema
migration acceptance plus CI status. The named SDK + controller owners must
resolve these; I did not move the external pin, infer CI success, or claim C0
accepted.

Commands and evidence:

```sh
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-real-task-trace .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-real-task-trace-graph.json
CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 TMPDIR=/tmp cargo run --quiet --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml < /tmp/ozagia-bootstrap-real-task-trace-graph.json > /tmp/ozagia-bootstrap-real-task-trace-queue.json
```

Snapshot `cea3fc0feec1609ee609b2d35304805395999bbffc29b424a858a5feb6a7634e`:
0 candidates, 67 blocked, 60 unknown; this is a scoped local snapshot, not
portfolio completeness. C0's dependency list is empty; related declared edges
show C4, C5 and R1 depend on C0. All 127 rows have unknown CI in this snapshot.

The Python graph's `critical_path` and Rust portfolio-client `critical-path`
projection were also compared on these exact exported bytes. Their projections
are identical: a 13-task path, `state=partial`, and
`unresolved_dependencies=true`; both outputs carry snapshot
`1cf556efefb392fe593195416a9005c8eaa6790d2dc9c9c9a644af9e5f0aa80d`. This
confirms that the Rust reader preserves unresolved dependency uncertainty
instead of presenting the computed path as complete. Command:

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo run --quiet --offline --locked --manifest-path rust/noncore/portfolio-client/Cargo.toml -- critical-path < /tmp/ozagia-bootstrap-final-current-graph.json
```

## Fresh MR1 and B4 replay join verification

The Rust MR1 route-policy suite passed 32 tests, including the scripted B4
replay projection case. That case credits exactly the matched
`resumed:review-2` acceptance; reopening withdraws credit, and a superseding
rejection is counted as a failed outcome. Missing cost and delivery evidence
remain null rather than being inferred. MR0's independent replay projector
passed all three tests. The Python bridge suite passed 41 tests across
`test_route_request.py` and `test_route_evidence.py`, covering authorization
scope, snapshot and qualified task binding, and validated projection inputs.

```sh
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo test --offline --locked --manifest-path rust/noncore/route-policy/Cargo.toml
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_evidence.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py
```

This is offline policy preview and replay parity, not a production router.
No route dispatch, registry mutation, quota reservation, provider observation,
or live inference occurred. Remaining boundaries include a production-approved
snapshot/replay source, availability and cost freshness, atomic budget/quota
admission, and verifier-provenance controls at the dispatch host.

Commands:

```sh
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-current-b1-audit .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_cli.py
.venv/bin/ruff check src/ozagia/core/portfolio.py src/ozagia/portfolio_cli.py tests/test_portfolio.py src/ozagia/cli.py
TMPDIR=/tmp .venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-final-current-graph.json
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-bootstrap-b2-build/target CARGO_BUILD_JOBS=1 cargo run --quiet --offline --locked --manifest-path rust/noncore/portfolio-queue/Cargo.toml < /tmp/ozagia-bootstrap-final-current-graph.json > /tmp/ozagia-bootstrap-final-current-queue.json
TMPDIR=/tmp OZAGIA_STATE_DIR=/tmp/ozagia-bootstrap-current-b1-audit .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py::test_scoped_cli_filters_members_and_links_before_plan_reads tests/test_portfolio.py::test_stale_ci_cannot_make_completed_task_verified tests/test_portfolio.py::test_dirty_or_stale_source_revision_cannot_prove_task_readiness tests/test_portfolio.py::test_non_array_impact_links_are_rejected_and_scoped_diagnostics_stay_private
```
