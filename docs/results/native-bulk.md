# Native Projects: bulk priority

In the disposable demo, open **Projects → Saved views and filters → Set priority for multiple tasks…**. Toggle 2–5 unfinished tasks from the current filtered board. Choose a priority different from every selected task’s current priority. If all four priorities are represented, narrow the selection. Review each ID, title, revision and exact priority transition in selection order. Cancel or Back discards the proposal. Confirm applies it once.

For example, choose `review` and `release`, then `low`. Review shows `review: high → low` and `release: unset → low`. After confirmation, the result lists each write status and the priority read back from the journal. Return to the board to inspect individual task histories. The local controller stays read-only and the default board controls retain their order.

The owner API approves one append at a time. The controller checks the selected snapshot before writing and renews each proposal only at the expected cursor, comparing all reviewed fields except the advancing cursor and its token. A stale selection, intervening event or owner failure stops processing. Earlier writes remain. The result distinguishes recorded writes, unconfirmed attempts and unattempted tasks; an unavailable readback is marked explicitly. There is no automatic retry or rollback.

Checks in the worktree virtual environment:

- `.venv/bin/python -m pytest -q tests/test_native_bulk.py` — 8 passed, including workspace handles, filtering, limits, cancellation, stale rejection, interrupted writes and lost receipts.
- `.venv/bin/python -m pytest -q tests/test_native_projects*.py` — 89 passed.
- `.venv/bin/python -m ruff check src/ozagia/native_projects.py src/ozagia/native_projects_bulk.py tests/test_native_bulk.py` — passed.
