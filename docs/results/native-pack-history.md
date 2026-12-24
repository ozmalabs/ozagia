# Native Changes: Pack revision history

Open a resource in Changes, choose **Revision history**, and select an older
generation to inspect its content and metadata. **Compare to pinned revision**
appears after the existing rows. It shows only the selected resource and
representation, from the historical generation to the generation where the
history visit began. Opening history again from an older preview narrows the
timeline while retaining that original comparison target. Back restores focus.

History lists changes newest first, 30 per page. SQLite filters by binding and
generation and returns at most 31 rows for the UI, including the lookahead for
**Next page**. The public browser page limit remains 100. Selecting a removal
keeps the generation navigation and adds the same resource comparison, with
the earlier side marked removed. A restored identical revision reports no
differences.

Comparisons resolve the two bindings directly on the open read-only Pack.
Only complete text previews (up to 8,192 bytes per side) produce unified
diffs. Other previews report their state, revision and size; metadata changes
are shown separately. Links are never followed and content is never executed.

Verification: 50 passed with
`.venv/bin/python -m pytest -q tests/test_native_pack_history.py tests/test_native_changes*.py tests/test_native_forge*.py`.
Coverage includes an explicit older pin, nested navigation across pages,
representation isolation, removals, metadata-only edits, binary and partial
previews, and a byte-for-byte check of the source Pack.
