# Native workspace · nineteenth integration run

This work is separate from the [CI research proposal](../plans/2026-12-25_ci_research.md). No new CI runner or dashboard is included. The native example binds one observed function call to one test case. The journey SLO evaluator operates on supplied records; no production monitoring has been deployed.

* [Bulk priority](native-bulk.md) reviews changes to two through five visible, unfinished demo tasks. The existing owner writes sequentially, and interrupted operations show per-task results.
* [User journey requirements](native-journey-requirements.md) attach directed graphs to project tasks. Actors can be human or nonhuman, and transitions can cross actor boundaries.
* [Behavior and evidence](native-behavior-trace.md) connects the Atlas review to a typed requirements graph and defines how runtime journey observations feed a fixed-window service objective.
* [Pack history](native-pack-history.md) lets a reader compare a resource with its pinned revision.
* [Inline review](native-inline-review.md) adds revision-bound line and range discussions.
* Sessions → **Turn records** displays recorded model choices, requester, approver and request digest where available. A request record cannot establish actual execution or cost.
* In the [local inference workspace](native-workspace-eighteenth.md), **Search conversations** searches questions and answers in the active ledger and up to four explicitly named existing same-model ledgers. Repeat `--also-read /absolute/path/to/ledger` for each. Archive numbers follow argument order. All directories remain exclusively locked while open. Opening each ledger checks model metadata with the local daemon. Search runs in memory and does not add results to model context. Closing the search clears its query and results.

The Python 3.13 worktree selection passed 84 tests with Qt enabled, covering Sessions, bulk priority, inline review, Pack history and local inference. Ruff passed. U4 remains closed.
