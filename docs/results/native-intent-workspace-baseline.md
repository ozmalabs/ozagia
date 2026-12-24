# Native intent workspace · baseline checks, 24 December 2026

[Delivery plan and product comparison](../plans/2026-12-24_native_intent_workspace.md) · Ozagia `main` at `addab0ec`, Linux, existing checkout and virtual environment. Concurrent JavaScript indexing work was present; this was not a clean release build.

## Reproduction from the Ozagia root

```sh
python3 scripts/studio_graphs.py --check
cargo build --locked --manifest-path rust/noncore/intent-host/Cargo.toml --target-dir /tmp/opencode/ozagia-plan-host
OZAGIA_INTENT_HOST=/tmp/opencode/ozagia-plan-host/debug/ozagia-intent-host PYTHONPATH=.:src:tests .venv/bin/python -m pytest -q -rs tests/test_intent*.py tests/test_studio_*.py tests/test_ozmapack.py tests/test_project_delta.py tests/test_*assurance*.py
```

* Verified 82 Studio files at `a0851648f535028d75e911abfc40c97a805d3453`.
* Initial Python run without the Rust host: 566 passed, five skipped. Built the locked Rust host, then ran the host contract and decision view suites: seven passed. Full selected rerun with the host: **571 passed, zero skipped in 54.24 s**. Counts overlap; do not add them.
* This covers selected owner, integration and pilot checks, including fail-closed U4 tests. The Rust host inspects snapshots. No live native SDK journey, browser write, accessibility session, packaged rollback, complete repository suite or competitor usability trial was run. **U4 remains blocked.**

## Comparison record for N0

The five linked reference manuals in the plan were checked for feature scope. All five hands-on comparisons are pending. For each trial retain a sanitized row with the following columns, plus a manifest describing the build, seed, environment, grants and task completion oracle. Use `unavailable` or `unmeasured` for missing observations, never a numeric zero.

```csv
journey,task,fixture,product,version,tier,host,role,participant,order,attempt,success,assisted,elapsed_ms,actions,wrong_targets,recovery_steps,owner_effects,model_calls,violation,evidence_ref
```
