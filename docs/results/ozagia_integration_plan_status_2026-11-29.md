# Ozagia integration plan status

Date: 2026-11-29

This status maps the proposal in `internal/dev-manager/OZAGIA_INTEGRATION_PLAN.md`
to evidence in this Ozagia worktree. “Partial” means the code or test exists,
but the phase exit criteria have not been demonstrated end to end.

| Phase | Status | Evidence and unmet exit criteria |
| --- | --- | --- |
| 0. Contract and feasibility | Partial | `docs/outcomes_dev_manager_pilot.md` records a real local outcomes/effect run and a process sample. The current adapter has read and host-effect contracts plus a bubblewrap test. There is no real Dev Manager/OpenCode/Ozagia concurrent-workspace test covering plugin loading, model and workspace binding, cancellation, daemon/server loss, or cleanup. The recorded cgroup is ambient, not a dedicated pilot cgroup. |
| 1. Foundation and project visibility | Partial | The local outcomes journal, validators, gates, binding adapter, one-shot host-effect capability, and bounded HTTP host client exist. The client matches the staged host grant response (`grant_id`, `grant_epoch`), caps edits at the host's 1 MiB limit, and imports the exact host result as an idempotent `dev_manager.effect_receipt`; response-loss recovery reuses the same grant. There is no integrated capability discovery/settings surface, project/repository status UI, artifact-reference lifecycle, or general operation journal. The host executor remains a separate staged service, not a deployed integration. |
| 2. Preflight and contextual task execution | Not started | No Dev Manager task-to-graph context, freshness check, context digest, or supported OpenCode/MCP session binding exists in this worktree. |
| 3. Review and validation evidence | Not started as an integration | Local effect validation and pending gates exist, but Dev Manager reports, coverage, manifest hashes, and findings are not imported into an attempt review workflow. |
| 4. Multi-repository, research, and scientific work | Not started as an integration | Ozagia has underlying research and federation features; this project has no Dev Manager project-scoped bridge for them. |
| 5. Infrastructure and guarded operations | Not started | No Dev Manager-facing IaC, operations, live jobs, cleanup preview, or guarded infrastructure actions are implemented. |
| 6. Evaluation and rollout | Not started | One local demonstration is not a matched-task evaluation. No task mix, repeat distribution, independent success rate, attributable resource overhead, rollout monitor, or rollback has been measured. |

## Next independent work

Complete the offline Phase 1 adapter contract before connecting more host
surfaces: add capability discovery and readiness reporting; bind durable
artifact references to the host grant and final content hash; and exercise
restart recovery through the host's exact DTOs. Receipt import, duplicate
replay, response-loss handling, and concrete HTTP transport have temporary
tests. The host executor remains a separate staged service; an end-to-end test
against that service and a supported capability-discovery surface are still
needed before Dev Manager can use the boundary. This work can continue without
claiming the OpenCode topology gate is complete.

After this foundation, Phase 0's real-server feasibility test remains the gate
for task context and capture. Phase 2 must not claim graph-aware execution until
the host can prove session-to-workspace-to-graph identity across concurrent
sessions and restart. Review/report import (Phase 3) can then follow using the
same operation and artifact provenance model.

## Current local verification

The isolated adapter/effect test set is run with:

```text
PYTHONPATH=src python3 -m pytest -q tests/test_outcomes*.py

154 passed
```

These tests exercise local code and temporary workspaces. The bubblewrap case
uses a test host broker; it does not invoke the staged Dev Manager HTTP service
or establish production runtime topology.
