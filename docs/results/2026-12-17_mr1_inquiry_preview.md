# MR1 inquiry-first portfolio preview

2026-12-17 · `ozagia-bootstrap-01` · offline implementation checkpoint.

The read-only Rust portfolio preview now requires caller-supplied inquiry data bound to the exported portfolio `snapshot_digest`. The data states the consequence, affected parties, intended recipient outcome and acceptance evidence, plausible cases, explicit model-assistance permission, and alternative costs kept in separate nullable dimensions. It computes the acceptable-action intersection deterministically. Sufficient evidence or a common acceptable action excludes model routes from the preview; a model route is only an eligible candidate when no common acceptable action exists and the caller permits assistance. There is no inference, dispatch, execution authorization, or capacity claim. Recipient outcomes are marked unverified (or reported but not independently verified); contribution remains unestablished without a recipient-level comparison against a stated alternative.

Python `build_portfolio_preview` and its CLI require the inquiry object. The Rust crate README documents the changed input. The inquiry fixtures are synthetic; they are not outcomes or calibrated costs.

## Verification

Commands after the final code edit:

```sh
cargo fmt --manifest-path rust/noncore/route-policy/Cargo.toml
cargo test --locked --offline --manifest-path rust/noncore/route-policy/Cargo.toml
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_route_request.py tests/test_route_evidence.py
.venv/bin/ruff check src/ozagia/eval/route_request.py tests/test_route_request.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portfolio.py tests/test_route_request.py tests/test_route_evidence.py
.venv/bin/python -m ozagia portfolio graph --manifest .ozagia/portfolio.json --json > /tmp/ozagia-bootstrap-portfolio-smoke.json
```

Results: Rust route-policy tests 18 passed across five suites; focused route-request/evidence tests 8 passed; Ruff passed; portfolio/request/evidence tests 19 passed. The authorized local graph smoke emitted schema `ozagia.portfolio.v1`, six members, seven plans, 104 tasks, zero ambiguous task IDs, and a partial 13-task critical path with unresolved dependencies. Snapshot digest: `f7d4d77abcc62559e80ef78b4213b8dadc93469a81e82ffaa5d4e1ccc4a95cbf`. The graph command reads the manifest/checkouts and writes only its redirected output under `/tmp`; no graph or task journal was modified.

The required repository-wide command `.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests` completed with `9956 passed, 90 skipped, 31 failed, 16 errors`; because pytest failed, the chained Ruff invocation did not run. Ruff was run separately as `.venv/bin/ruff check src tests` and passed. Targeted `tests/test_capabilities.py tests/test_self_graph.py` initially exposed an undeclared portfolio CLI surface; after declaring the read-only capability, both files passed (38 tests). The full-suite failures include the existing test harness's AF_UNIX socket path limit under its long `/applications/data/projects/ozmadev/.worker-recovery/.../pytest-47` base paths, environment-sensitive repo-shape checks tied to the checkout name, a GLIBC 2.43 dependency unavailable to the Ocelot native extension, and unrelated console/temp-space assertions. The targeted portfolio and routing tests passed independently as recorded above. The repo-shape checkout-name failures were not changed.

## Gates and limitations

This is a read-only preview. Caller still authorizes portfolio and replay exports, verifies candidate compatibility/disclosure/economics, obtains independent recipient outcome evidence, and separately performs any execution authorization. No live model/provider was called. The alternative-cost fields are caller inputs, not measured data; this work makes no claim of improved recipient outcome, contribution, capacity, or model economics. Existing G2/B2 claim/journal and host-lease gates remain unchanged. No live driver, external write, production graph write, merge, push, or release.
