# Cycle 19 · Native Forge inline review

Open a proposal, choose **Comment on lines** for a changed resource, then choose the first and last line. Choose the same line twice for a single line. The preview shows the resource, inclusive line numbers, after-revision ID, half-open character offsets and quote. Back cancels without writing. Submitting opens the saved thread.

The picker uses 30 lines per page and counts Unicode characters. It preserves internal line endings and excludes the last line ending unless the final line is blank, in which case its separator anchors the blank line. Selection covers complete lines in the proposed text, including unchanged context. Only complete, nonempty native text previews qualify. The existing whole-text action and review row order remain available.

The controller captures the proposal point when displaying the change. It checks that point, open status and comment access during selection. The existing `Client.comment` verifies the current point, access and Pack revision at submission. A stale selection never moves to a newer proposal.

## Verification

```sh
QT_QPA_PLATFORM=offscreen OZAGIA_NATIVE_TEST=1 .venv/bin/python -m pytest -q tests/test_native_inline_review.py tests/test_native_journeys.py tests/test_native_local_read_qt.py tests/test_native_forge*.py --tb=short
```

61 passed. Coverage includes workspace row activation, Qt submission and thread readback, replay refusal, Unicode and CRLF offsets, pagination, cancellation, reversed endpoints, binary and truncated previews, empty bodies, revoked access and closed reviews. No separate browser automation was run.
