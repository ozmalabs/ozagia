# Native workspace · ninth integration run

[Launch instructions](native-workspace.md) · [Previous checkpoint](native-workspace-eighth.md) · [Roadmap](../plans/2026-12-24_native_intent_workspace.md)

## Organize tasks and plan capacity

In **Projects**, open a task and enter comma-separated labels or a parent task ID. Confirm each edit. Inspect parent and child links from the cards. A task can have one parent in the same project link, goal and revision. Cycle checks include tasks outside the current filter. The notification inbox reports these changes without displaying label text. [Hierarchy and validation](native-projects.md).

Assign both seeded tasks to `Sprint A`, estimate them at five and three points, then choose **Iteration capacity → Sprint A · publish → Set capacity…**. Enter six points. The preview shows the two-point overrun before confirmation. The limit is advisory. It does not block task creation, dispatch work or spend an inference budget.

![Eight points planned against six in the Qt demo](../ui/preview/native-capacity.png)

Limits are whole numbers from 0 to 99,999 scoped to the project link, goal revision and iteration name. Clearing a limit requires another reviewed journal event. The demo includes tasks hidden by board filters. Local inspection respects its input filters and flags incomplete totals. Unknown estimates or a partial snapshot prevent a claim of remaining capacity. The screen lists iterations with assigned tasks; reusing a name within the same scope reuses its budget.

## Resume a sandbox calculation

Choose **Sessions → Start session → Confirm reviewed text → Allow once and checkpoint**. Inspect progress, then **Restore checkpoint and continue → Confirm → Allow once**. The deterministic worker counts the remaining characters rather than reprocessing the prefix. It requires fresh read consent. The checkpoint survives service replacement within the sandbox. It cannot restore arbitrary workers. [Checkpoint rules](native-sessions.md).

![Qt checkpoint review](../ui/preview/native-checkpoint.png)

## Handoff and verification

The final [combined selection](native-workspace-eighth.md#verification) passed 371 tests in 131.48 seconds, including Qt, Orca, Rust, live Pyright and rollback. Ruff passed for `src`, `tests` and `scripts`. This selection covers the native workspace and targeted owner regressions.

The [connected client drill](native-handoff.md) authenticated two independent client processes to a loopback owner. A delayed confirmation from the previous writer was refused. A lost response was reconciled by receipt lookup, and rollback remained in effect after restart. All processes ran on one trusted machine. This does not qualify cross-machine exclusion or production authentication. U4 remains closed.

The offline wheel built the Qt host and rendered all eight sections. Firefox 146.0.1 passed 150 interactions and 44 automated accessibility and reflow checks, including correction of a parent cycle, capacity confirmation and checkpoint restoration. The decision trace retained one decision and zero attempts, and refused a stale activation.
