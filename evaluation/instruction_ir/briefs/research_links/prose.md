# Brief: research links between sources and claims

Owner: the project owner. Reviewer: the maintainer who reviewed the research section.
Branch `research-links`, worktree `.worktrees/research-links`. Do not commit from the
worktree. The supervisor makes the commit.

## Goal

A research link connects a source to a claim it supports or contradicts. Links are written
through one function, and every write must be safe when two people or two processes write
at once. This brief finishes the link store and its tests. It does not change how the
research views look.

## Scope

You may write these files:

- `src/ozagia/core/research_links.py`
- `tests/test_research_links.py`
- `docs/research.md`

You may read these files, and you must not change them:

- `src/ozagia/core/research_views.py`, which renders the research pages from the store
- `src/ozagia/core/journal.py`, which orders the writes

These paths are forbidden. Do not edit, create or delete anything under them:

- `src/ozagia/core/outcomes/**`
- `tests/fixtures/research/**`
- `web/**`, including the research page in the web front end

Anything outside the write list is out of scope. Report a needed change instead of making it.

## Invariants

Link writes are idempotent. Setting a link that already exists reports a duplicate, not a
change, and it writes nothing new to the journal.

Public read-only mode never writes. A public viewer can read links, and every write path
refuses in that mode before it touches the store.

A malformed research file is skipped with a warning. It never breaks a shared page. The
warning names the file, so that the owner can fix it.

## Decisions

The owner decided that racing link writes are ordered by the journal, so exactly one of
them reports a change. This is decision d1, and it applies to criterion a1.

The reviewer decided that the research folder lives under the per-project state directory,
never under a shared path. Two projects on one machine must not see each other's links.
This is decision d2, and it applies to criterion a3.

The owner decided that when a link is moved, unlinking happens before linking. A move
therefore never leaves the old link behind if the second step fails. This is decision d3,
and it applies to criterion a2.

## Acceptance

Each criterion must hold before you report.

- Two racing links to one target report one change and one duplicate. The test
  `tests/test_research_links.py::test_two_racing_links_report_one_change_and_the_second_as_a_duplicate`
  shows it.
- A moved link leaves no stale link behind. The test
  `tests/test_research_links.py::test_move_unlinks_first` shows it.
- The research folder is read only from the per-project state directory. Check `c1` must
  pass.

## Checks

These must pass before you report:

- `.venv/bin/python -m pytest -q tests/test_research_links.py`
- `.venv/bin/ruff check src tests`

## Open question

Should public read-only mode show research provenance, such as which source a claim came
from? The owner has not decided. Show the links exactly as they are stored, and list the
question in your report.

## Background

Each link is one line in the journal, with the source identifier, the claim identifier and
the time the link was written. The store rebuilds its view of the links from the journal at
each read. That is why a racing write can be decided by journal order alone.

The earlier review found a problem with links that were moved. The old link was removed after
the new one was written, so a failure between the two steps left both in place. The order
was reversed to fix that, and the test named in the acceptance list checks it.

Public mode is used when the research section is shared on the web without a sign-in. Keep
the read path free of any write, including the cache refresh. If a cache refresh would write,
it must be skipped in public mode.

## Reporting

Report the files you changed, the check output with the last lines, and each choice you
made where this brief did not say what to do. Do not change the research views. Do not
change the web front end.
