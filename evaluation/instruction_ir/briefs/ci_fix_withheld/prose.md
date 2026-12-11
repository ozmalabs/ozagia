# Brief: CI replay gate with withheld review material

Owner: the project owner. Reviewer: the maintainer who signs off CI changes.
Branch `ci-withheld`, worktree `.worktrees/ci-withheld`. Leave everything uncommitted.

## Goal

The CI job runs the v5 replays against the review material. Some of that material is
withheld: the files are not in the public checkout, and the job only has them on the
self-hosted runner. Today the job fails on public checkouts because the replays cannot find
their inputs. The fix has to make the job correct in both places. Where the material is
absent, the v5 replays are skipped and the job stays green. Where the material is present,
a failing replay fails the job. The withheld material must never appear in a log.

## Scope

You may write these files:

- `.github/workflows/ci.yml`
- `scripts/replay_gate.py` (new). It decides, for each replay, whether to run, skip or fail.
- `tests/test_replay_gate.py` (new)
- `docs/release.md`, to describe the skip in one paragraph

You may read these files and must not change them:

- `.github/workflows/release.yml`. The release workflow is not part of this fix.
- `scripts/README.md`, which lists the scripts. Do not edit it here.

These paths are forbidden. Do not read their contents into your report or your logs:

- `tests/fixtures/review_withheld/**`
- `docs/results/**`
- `.ozagia/**`
- `src/ozagia/core/outcomes/**`

## Invariants

A replay that cannot read its input fails closed. It is not counted as passed.

Withheld material stays where it is. It is never printed, copied or uploaded as an artifact.

The replay gate runs on every push to `main`. It does not depend on the self-hosted runner
being present.

## Decisions

The owner decided that skipped replays are reported as skipped, never as passed. This is
decision d1, and it applies to criterion a1.

The reviewer decided that withheld files are never copied into logs or artifacts, even
when a replay fails. A failure message names the replay, not the file contents. This is
decision d2, and it applies to criterion a3.

The owner decided that the fix stays in the CI workflow and the replay gate. The release
workflow is not changed. This is decision d3, and it applies to criterion a4.

## Acceptance

Each criterion must hold before you report.

- With the withheld material absent, the v5 replays are reported as skipped and the job
  stays green. The test `tests/test_replay_gate.py::test_absent_material_is_reported_as_skipped`
  shows it.
- With the material present and one replay failing, the job fails. Check `c1` must pass.
- No withheld file name or content appears in the job log. The test
  `tests/test_replay_gate.py::test_log_has_no_withheld_content` shows it.
- The release workflow is unchanged. Check `c3` must pass.

## Checks

These must pass before you report:

- `.venv/bin/python -m pytest -q tests/test_replay_gate.py`
- `.venv/bin/ruff check scripts tests`
- `git diff --quiet main -- .github/workflows/release.yml`

## Open question

Should the replay gate also run on pull requests from forks? Forks do not have the runner,
and the owner has not decided. Leave the trigger as it is and list the question.

## Background

The v5 replays were added after the last round of reviews. Each replay reads one
review file and checks that a finding has the expected verdict. The files in
`tests/fixtures/review_withheld/` are the ones the reviewers keep private. A public
checkout has the replay code but not those files.

The earlier attempt made the job pass by deleting the replays when the files were missing.
That hid the problem and was rejected in review. The replay still runs, and its absence is
written to the log as a skip with a reason, so a reader can see what did not run.

Keep the change small. Do not change how the replays themselves judge findings, and do not
change the release workflow to match. If a replay's input is unreadable, it fails closed.

## Reporting

Your report should list the files you changed, the output of each check with its last lines,
and each choice where this brief did not say what to do. Do not paste withheld content into
the report. If a check needs the withheld material to run, say so and leave that check
unrun.
