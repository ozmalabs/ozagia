# Native workspace · third integration run · 24 December 2026

[Run the workspace](native-workspace.md) · [Delivery plan](../plans/2026-12-24_native_intent_workspace.md) · [Current menu](../ui/preview/native-home.png)

**Status: experimental. U4 has not authorized production effects.** Use the disposable demo to exercise writes. Local projects, service data, selected files and supplied Packs remain inspection-only. A demo identity is a fixture, not a login. Demo sections use separate stores, so changing a member in Settings does not change the human acceptance drill's roles.

## Operator paths

With a newly built host (`host_step_v3`), Ctrl+I selects an editable field, Enter submits its value and Ctrl+F selects a filter. Ordinary text is visible to the local user, accessibility clients and opt-in captures. Do not enter secrets. In `--terminal`, prefix text with `>` and a filter with `/`. Changes to a field disable old row actions in the native window until the new value is submitted or discarded. Submitted text can appear in owner history. The generic intent document carries field roles and opaque handles, not draft text.

| Area | Exercise | Boundary |
|---|---|---|
| [Projects](native-projects.md) | Create a titled task, enter a date, milestone or blocker, inspect the history, and use Group by → Milestone summary. On the seeded review task assign the editor, resolve the blocker, then separately approve start, verify, independent review and complete. | Only the two pinned deliveries have a trusted manifest. The auditor and worker are simulated principals. Receipts are session-local. A typed evidence reference alone still cannot complete work. |
| [Inference](native-inference.md) | Open the service drill, drain capacity, preview a switch to standby, confirm, restart, drain again, inspect recovery, reconfirm, roll back and resume. | Real disposable service with synthetic profiles and usage, no paid request or production configuration. Provider quotas and endpoint health are outside the drill. |
| [Sessions](native-sessions.md) | Start a session with edited text. Confirm, allow or deny one sandbox read, cancel or continue a turn and prepare a local handoff note. Prefix a question with `?` for offline session help. | Deterministic worker; help is limited to known topics. Notes have no delivery service. General tool permission, human transfer, fork and pause are open. |
| [Code](native-code.md) | Compare selected paths with `--baseline earlier` and inspect an offline Studio export with `--recording activity.jsonl`. Navigate changed files and expand a bounded graph up to 1,000 nodes. | Baseline and recording must be explicitly trusted relative inputs. The exported assignments are project-level observations. No inference of per-symbol activity or causation. |
| [Changes](native-changes.md) | Open Shared review rehearsal. As Bea, inspect the proposed change, enter a comment and approve. Back to the identity picker, approve as Cy, then as local integrator review creation of a separate verified Pack. | Separate example from the original authoring inbox. Trusted POSIX clients coordinate through a private directory; check results are assertions. No Git push. The demo deletes its durable store on exit. |
| Settings | Inspect a small allowlist of settings and effective sources. Preview a typed change, review the repository diff and read back the result. Test the separate rollback confirmation. View scoped members and rehearse a project role change. | Local mode is trusted operator inspection only. Temporary settings use fixture repository values and defaults. No running provider or UI theme is reconfigured by these exercises. |

## Evidence

* Native selection: **185 passed**, including Qt, Pyright and offline Rust opt-ins. Broader regression selection: **944 passed**. The latter ran before the final task creation precondition; the five affected outcome suites were run again with the native tests. One new milestone-summary navigation test failed because the command was on a second page. The group menu now shows the complete set and the native suite passed on rerun. The counts are separate runs, not a full-repository qualification.
* [Writer fencing](native-fencing.md) covers persisted epochs, two independently connected clients, revocation, crashes, restart and read-only rollback at one trusted owner. It does not prove independent machine isolation or production retirement. [Earlier two-process recovery](native-recovery-drill.md) remains separate evidence.
* The installed-wheel drill built the host outside the source tree and exercised all seven sections and decision readback. [Qt trace and samples](native-workspace-qt-3.json): 13 authored frames and 13 widget frames validated, one decision and no attempts. In 100 samples each, p95 initial rendering was 154.689 ms; repeated transition time was 20.431 ms before the following paint. Timing was recorded before a final layout adjustment for short detail text. These are Xvfb measurements.
* The independent Firefox 146.0.1 DOM test consumed the same typed local records using a private subprocess pipe with synthetic data. 24 events, one decision, no attempts, expired activation refused, custom milestone read back. Axe 4.11.4 reported no violations for the selected WCAG A/AA tags on 16 checks across 320 and 1024 pixels (home, decision review, projects, sessions, code, changes, inference and settings). Chromium's GPU process repeatedly exited with code 139. Browser delivery, Chromium parity, spoken output and manual accessibility assessment are unverified. The DOM adapter is test-only; it opens no network listener.
* Scale probes (100 samples each): 10,000 projected board rows with filtering, p95 3.035 ms; bounded 100-node traversal on 100,000 synthetic edges, 36.066 ms; first 30 comparisons on 1,000 changed Pack files, 4.133 ms. These time specific Python operations, excluding project journal creation, full indexing and native painting. They do not show 10,000 simultaneous controls.
* [Gitea Issues comparison](native-tracker-reference.md) led to custom task creation, milestone totals, timestamped history and previous → new due dates. The native side was rerun. The [review](native-forge-reference.md) and [routing](native-reference.md) product trials remain functional comparisons; no human usability parity claim.

## Reproduce

From the Ozagia checkout with the development environment and SDK prerequisites described in the [host notes](native-host.md), plus existing Playwright, Firefox and axe-core in the web development environment:

```sh
bash scripts/native_host_build.sh
.venv/bin/python -m ozagia.native_workspace --demo
PATH="$PWD/.venv/bin:$PATH" PYTHONPATH=.:src:tests OZAGIA_LIVE_LSP=1 OZAGIA_NATIVE_TEST=1 OZAGIA_DRILL_RUST=1 \
  xvfb-run -a .venv/bin/python -m pytest -q tests/test_native*.py
node scripts/native_browser_trace.cjs
.venv/bin/python scripts/native_scale.py
xvfb-run -a .venv/bin/python scripts/native_workspace_qualification.py --sdk ../ozma-sdk-coherence
.venv/bin/python scripts/native_install_drill.py --sdk ../ozma-sdk-coherence
```

Release still requires production authentication and durable owner integration, cross-machine handoff, continuous access invalidation, independent package and rollback review, assistive technology and representative user trials. No release switch or SDK product pin was changed.
