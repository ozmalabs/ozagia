# Stage 3 live-driver gate hardening

Date: 2026-12-03.

The NumPy #32401 local HyperQwen baseline was launched by directly
constructing `CommandDriver`, with `OZAGIA_EVAL_LIVE=1` but without the
explicit `make_driver(..., live=True)` factory path. The user had authorized
local HyperQwen testing, but this invocation did not follow the repository's
documented live gate.

`CommandDriver` and `NativeDriver` now carry an internal capability only when
`make_driver(..., live=True)` constructs them. Their `run()` methods require
that capability and recheck `OZAGIA_EVAL_LIVE=1` before spawning a process.
Direct construction is refused. The CLI remains the normal path and requires
both `--live` and the environment variable. No model was called for this
hardening change.

## Verification

- `.venv/bin/python -m pytest -q tests/test_eval_agent.py`: **104 passed**.
- `.venv/bin/ruff check src/ozagia/eval/agent.py tests/test_eval_agent.py`:
  passed.
- `scripts/docs/generate_docs.py --check`: 47 generated pages current.
- `git diff --check` on the implementation, regression test, docs and plan:
  passed.

The test suite includes direct-construction refusals for both command and
native live drivers while the environment variable is set, alongside the
factory path's positive and negative gate tests. This repairs the dispatch
guard for future runs; it does not retroactively change the NumPy run's
recorded process deviation or its task outcome.
