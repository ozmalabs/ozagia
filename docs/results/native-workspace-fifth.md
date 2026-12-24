# Native workspace · fifth integration run · 24 December 2026

[Build and launch](native-workspace.md) · [Previous qualification results](native-workspace-fourth.md) · [Roadmap](../plans/2026-12-24_native_intent_workspace.md)

## Three operator journeys

* **Projects → Review installation instructions → Custom: Task comment…** Enter a single line with Ctrl+I and Enter. Check the proposed comment, actor and destination before approving. Open **Human change history** for the timestamped result. [Comments](native-projects.md) advance the journal and can invalidate a pending delivery review. They confer no approval or evidence. Local inspection omits the comment bodies.
* **Inference → Compare routing scenarios.** Change the task, exact pin or evidence on either side. The other side retains its settings. Both share the same budget view. Compare maximum prices, fallback and exclusions. The [policy simulation](native-inference.md) issues no requests or reservations.
* **Code → Search symbols.** Search a fragment of `file::name`, open its graph and go Back to the original query and selection. Open a file first to limit the search. [Symbol search](native-code.md) uses only the in-memory selection. For local inspection, try `ozagia-workspace --source src/ozagia/native_workspace.py`. **Reload selected files** reopens the selected paths, baseline and recording, clears saved views and expires old handles. An unreadable or symlinked input clears the view. Reload reads files in sequence; it cannot guarantee a single filesystem revision across concurrent edits.

![Native comparison of automatic routing with a cloud pin under host-only policy](../ui/preview/native-routing.png)

## Verification

The combined native selection passed **248 tests** in 121.14 seconds with all opt-ins enabled. After committing, the seven task comment tests and pinned downgrade drill passed again. The offline wheel rendered all eight Qt sections. Ruff passed across `src`, `tests` and `scripts`.

Separate regression selections: **1,123 passed, 11 skipped** for gates, projects, OIDC and outcomes (four multiprocessing `fork` warnings); **146 passed, 3 skipped** for JavaScript and tag languages. The latter skips concern C, C++ and Swift upstream tag queries lacking reference captures. These are targeted runs, not the full repository suite.

The offline Firefox 146.0.1 adapter exercised 63 events and 28 automated accessibility and reflow checks at 320 and 1024 px, including task comment readback, scoped symbol navigation and routing comparison. The decision trace retained one decision, zero attempts and rejected a stale activation. Reproduce with `node scripts/native_browser_trace.cjs` under the conditions in the [earlier run](native-workspace-third.md).

The [rollback drill](native-rollback.md) now pins the original pre-workspace commit, so checking out the new code still tests a downgrade. Use the [combined test command](native-workspace-fourth.md) with that history available.

The demo retains disposable state. The public local workspace remains read-only. Production identity, distributed writer retirement, remote collaboration and user trials remain open under U4.
