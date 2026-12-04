# Repository verification — 2026-12-04

This run verifies the current working tree after the Stage 3 v3 controller,
native loopback transport, Stage 4 calendar service evidence, and current
documentation updates. The complete suite was run with the configured actual
remote worker target:

```sh
OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19 .venv/bin/python -m pytest -q
```

Result: **8,233 passed, 31 skipped, 8 multiprocessing fork deprecation
warnings in 869.03 seconds** on Python 3.14.8. Exit status was 0. The warnings
come from Python's multiprocessing `fork` behavior; they did not fail tests.

Final checks also passed:

- `.venv/bin/ruff check src tests` — all checks passed.
- `.venv/bin/python scripts/docs/generate_docs.py --check` — 47 pages up to
  date.
- `git diff --check` — clean.

This verifies repository tests and static checks only. It does not close the
remaining Stage 3 two-case comparison or the Stage 4, 6, and 7 external exit
requirements.

## Current-tree re-verification (2026-12-04)

After the Stage 3 v4 study and bounded `finish_reason` diagnostics landed, the
complete suite was run again from the current working tree:

```sh
.venv/bin/python -m pytest -q
```

Result: **8,297 passed, 40 skipped, 8 multiprocessing fork deprecation
warnings in 871.98 seconds** on Python 3.14.8. Exit status was 0. The warnings
are the same Python multiprocessing `fork` deprecation warnings and did not
fail tests. `.venv/bin/ruff check src tests`,
`.venv/bin/python scripts/docs/generate_docs.py --check` (47 pages), and
`git diff --check` also passed on this tree.

This re-verification includes the finish-reason capture tests. It does not
retroactively explain the v4 CASE_A failure, authorize a new model run, or
close the remaining staged-plan exits.


## Current-tree re-verification after Stage 3 receipt hardening (2026-12-04)

After Stage 3 v5 offline receipt hardening and the Stage 7 telemetry test
assertion correction, the current tree passed the full suite:

```sh
.venv/bin/python -m pytest -q
```

Result: **8,321 passed, 40 skipped, 6 multiprocessing fork deprecation
warnings in 948.96 seconds** on Python 3.14.8. Exit status was 0. This run did
not set `OZAGIA_SSH_WORKER_TARGET`; the target-enabled executor suite was run
separately with `matt@192.168.40.19` and passed **20 tests in 19.70 seconds**.

Final repository checks passed: `.venv/bin/ruff check src tests`,
`.venv/bin/python scripts/docs/generate_docs.py --check` (47 pages), and
`git diff --check`. The result verifies offline implementation and repository
behavior. It does not close Stage 3 live readiness, Stage 4 human/operational
evidence, Stage 6 cloud provider lifecycle and cost, or Stage 7 trusted
organization publication and retrieval.


## Final current-tree verification after v5 read-boundary hardening (2026-12-04)

After the final Stage 3 v5 bounded-read changes, Stage 6 local Podman hard-cap
regressions, and Stage 7 queue assertion correction, the complete repository
suite passed:

```sh
.venv/bin/python -m pytest -q
```

Result: **8,342 passed, 40 skipped, 6 multiprocessing fork deprecation
warnings in 1,347.80 seconds** on Python 3.14.8. Exit status was 0. The run
did not set `OZAGIA_SSH_WORKER_TARGET`. The separate target-enabled SSH
executor suite passed **20 tests in 29.15 seconds** with
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`.

Final static checks passed: `.venv/bin/ruff check src tests`,
`.venv/bin/python scripts/docs/generate_docs.py --check` (47 pages), and
`git diff --check`. This verifies the current offline implementation and
repository behavior. Stages 3, 4, 6 and 7 remain open for the plan's live
empirical and external gates.

## Latest verification attempt after final Stage 3 v5 changes (2026-12-04)

The CASE_B prompt/rubric alignment, typed runtime-binding replay event,
bounded native transport and two-stream plan updates landed after the full
8,342-test run above. Their focused checks are recorded in the Stage 3 v5
current status report. A fresh `.venv/bin/python -m pytest -q` run was stopped
at the user's request at about 32% after severe host I/O throttling. One
failure marker had appeared before pytest printed a failure report, so its
test and final suite result are unknown. The isolated resource-monitor test
`tests/test_daemon_jobs.py::test_job_records_limits_and_a_short_job_is_not_killed`
passed separately (1 passed in 1.15 seconds). This interrupted run does not
count as a completed full-suite verification.

After the plan and roadmap edits, repository-wide Ruff, generated-doc checks,
`git diff --check`, and the 29-entry v5 package checksum verification passed.
