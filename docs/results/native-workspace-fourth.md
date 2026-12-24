# Native workspace · fourth integration run · 24 December 2026

[Launch instructions](native-workspace.md) · [Roadmap](../plans/2026-12-24_native_intent_workspace.md) · [Earlier section trials](native-workspace-third.md)

## Follow one issue across sections

Run `.venv/bin/python -m ozagia.native_workspace --demo --section delivery` after building the host. This eighth entry opens a disposable Atlas project. The others retain their independent fixtures.

![Issue 42 and its linked records](../ui/preview/native-delivery.png)

1. Inspect issue 42 and its recorded session. The project journal explicitly associates one revision and task with a session ID, a proposal and two Pack generations. The session did not author the example patch. The routing simulation makes no inference request.
2. Open **Review source diff → Trace identifier to its test**. The index uses the two files read from the pinned Pack. Open the test node, inspect the reference and return to the original comparison. A content check matches fixed fixture bytes. No project code or candidate tests are executed.
3. Review as Bea and Cy. Each approval needs its own confirmation. As integrator, create the new Pack, then verify the receipt. Select **Record on issue 42** and confirm. This appends a reference to the issue journal. The issue stays queued; no attempt was dispatched. A changed journal cursor invalidates the preview.
4. With Git installed, open **Inspect Git publication**. Review the receipt, reviewers, synthetic check, generation and expected Git base. Confirm to advance a disposable bare repository's `main`. Verify again to reconcile the same commit. The [publication tests](native-forge-publication.md) cover branch races, changed permissions, corrupted output and a process killed after the ref update. There is no remote transport or production publication control.

## Evidence and limits

[Qt view after reopening the acceptance owner](../ui/preview/native-acceptance.png)

The combined native selection passed **232 tests in 104.14 seconds**, including the restart, CLI baseline and recording, Orca, rollback, Qt, Rust and Pyright checks. After adding a workspace assertion for owner reopening and clarifying the review message, the Projects and journey selection passed all 66 tests separately. These counts overlap. To repeat with the built host, Linux accessibility prerequisites and a local SDK intent helper:

```sh
PATH="$PWD/.venv/bin:$PATH" PYTHONPATH=.:src:tests OZAGIA_ATSPI=speech \
  OZAGIA_ROLLBACK_DRILL=1 OZAGIA_LIVE_LSP=1 OZAGIA_DRILL_RUST=1 OZAGIA_NATIVE_TEST=1 \
  OZAGIA_INTENT_HOST=/tmp/opencode/ozagia-plan-host/debug/ozagia-intent-host \
  xvfb-run -a .venv/bin/python -m pytest -q tests/test_native*.py --tb=short -rs
```

* [Qt schema trace and timings](native-workspace-qt-4.json): 18 authored and 18 widget frames validated, including a graph mouse click and focus restoration on the original diff. Over 100 Xvfb samples, p95 was 152.916 ms for initial rendering and 19.117 ms for transitions before the next paint. The offline installed wheel built the native libraries and rendered all eight sections.
* [Authenticated decision drill](native-decision-owner.md): the native controller used the console's real session, grants, assurance and audit with a test OIDC provider. Qt recorded one rejection and verified its journal receipt. The trusted fixture handles one operation. It does not provide production login or durable restart reconciliation.
* [Human acceptance restart](native-projects.md#reopen-and-lost-replies): on the seeded Projects review task, use **Reopen acceptance owner** after independent review, inspect **Review recorded**, then return to complete the task. The UI recreates the owner in-process. Separate interpreter tests terminate before and after journal append. Private receipts and exact journal records must agree. Registry edits invalidate the scope; closing the demo removes all state. Recovery assumes trusted local storage and does not protect against coordinated rollback.
* [Codex CLI comparison](native-session-reference.md): both products retained session-specific context across switching and resumption. The experiment used synthetic requests and controlled model substitutes. It covered service behavior, excluding UI usability.
* [Session archive](native-sessions.md): the temporary inbox can hide and restore stopped sessions. A restart test checked transcript preservation and prevented continuation from an archived entry. The recent-session limit still applies.
* [Offline downgrade](native-rollback.md): upgraded from an archived HEAD wheel to the candidate and restored HEAD in read-only mode. The restored journal retained two decisions, a pending reservation and revocations. Both wheels had version `0.1.5.dev0`; the harness explicitly replaced the artifacts.
* Firefox 146.0.1 exercised 50 interactions and 22 automated accessibility and reflow checks at 320 and 1024 px. This includes the two approvals, integration, receipt recording and local publication. The separate decision trace recorded one rejection and zero attempts and refused a stale event. Reproduce with `node scripts/native_browser_trace.cjs` with Git and the browser dependencies from the previous run.

* [External Linux accessibility](native-accessibility.md): AT-SPI and Orca exposed missing board details, a mislabeled tree identifier and an extra tab stop. The rebuilt host passed stricter checks after all three fixes. The timing trace above predates these accessibility changes.

U4 remains closed. Production credentials, independent distributed writer exclusion, remote collaboration, versioned platform updates, human listening and representative user trials remain outside this evidence. No new production writers, paid model calls or release changes were enabled.
