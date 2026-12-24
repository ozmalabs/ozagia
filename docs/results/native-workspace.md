# Native workspace · execution checkpoint · 24 December 2026

**Experimental Linux build. U4 remains blocked.** The [roadmap](../plans/2026-12-24_native_intent_workspace.md) now has interactive SDK/Qt workflows and a shared text presentation. Keep existing production interfaces available. No new production approval, dispatch, publication or settings writer has been enabled.

Screens captured under Xvfb using synthetic data: [Home](../ui/preview/native-home.png) · [Board](../ui/preview/native-projects.png) · [Sessions](../ui/preview/native-sessions.png) · [Code graph](../ui/preview/native-code.png) · [Discussion](../ui/preview/native-changes.png) · [Inference](../ui/preview/native-inference.png) · [Settings](../ui/preview/native-settings.png).

**Current:** [Nineteenth integration run](native-workspace-nineteenth.md) · [Journey requirements](native-journey-requirements.md) · [Behavior and SLOs](native-behavior-trace.md) · [Local inference and concurrent reviews](native-workspace-eighteenth.md) · [Persistent chat and host recovery](native-workspace-seventeenth.md) · [Remaining work DAG](../plans/native-remaining.md)

**Earlier runs:** [Worker processes and local questions](native-workspace-sixteenth.md) · [Socket feeds and HTTPS delivery](native-workspace-fifteenth.md) · [Model inventory and migrations](native-workspace-fourteenth.md) · [Scale and live inference](native-workspace-thirteenth.md) · [Recovery and process isolation](native-workspace-twelfth.md) · [Signed runtime and notifications](native-workspace-eleventh.md) · [Subscriptions and runtime packaging](native-workspace-tenth.md) · [Capacity and checkpoints](native-workspace-ninth.md) · [Notifications and monitoring](native-workspace-eighth.md) · [Persistent views and review revisions](native-workspace-seventh.md) · [Session forks and local releases](native-workspace-sixth.md) · [Search, routing comparison and comments](native-workspace-fifth.md) · [Linked delivery and release gates](native-workspace-fourth.md). The delivery table below is historical.

## Run

From the Ozagia checkout with its development environment, [Qt5 prerequisites and SDK candidate](native-host.md):

```sh
bash scripts/native_host_build.sh
.venv/bin/python -m ozagia.native_workspace --demo
```

The wheel includes the host build sources. After installation run `ozagia-build-native /path/to/ozma-sdk` once with a trusted checkout containing the pinned SDK, then `ozagia-workspace --demo`. The library and resolver need a local build. Install the Python tag language for the example. Unset `OZAGIA_STATE_DIR` for isolated demos. Tab and Shift+Tab change focus; Space or Enter activates. Escape goes back. Ctrl+F filters labels in the current list where offered; clear the text and submit to restore it. `--terminal` runs a linear interactive alternative without Qt. `--intent` outputs the authored application and interface records. These records describe local navigation; they cannot grant owner access.

### Walkthrough

* **Linked delivery → Review source diff → Trace identifier to its test.** Explore the graph and return to the diff. On issue 42, approve as Bea and Cy, inspect integration and create the Pack. Record its receipt on the issue and separately review publication to temporary local Git. Start directly with `--demo --section delivery`.
* **Needs you → release · check-tests → Review rejection → Confirm rejection.** Check the receipt and return to the queue. The owner rechecks the exact journal position before commit.
* **Projects → Review installation instructions.** Try a due date and a milestone, approve each, return and choose Group by → Timeline. Inspect dependencies, clear a manual blocker with a reason and check the separate Done requirements.
* **Sessions → Start with lost reply.** Confirm, then look up the original request. Inspect worker activity, cancellation and continuation. This uses a disposable socket, editable prompts and a simulated worker.
* **Code → Edge evidence.** Select the relationship to inspect a reference. Compare the text tree and native arrows. Open a symbol for its definition, source, diff and directional traversals.
* **Changes → Delta review inbox → change-1.** Inspect the thread and diff. Pass the synthetic check, approve as Bea, request changes as Cy and resubmit. Check that the replacement requires new checks and votes. Reopen the ledger to inspect saved state. Only the temporary Delta target can advance.
* **Inference → Budget and recovery.** Run a local fixture read with no acknowledgement. Inspect the hold, try missing evidence and recover with the fixture receipt. Try catalog pins and a reviewed temporary settings change separately.
* **Settings → Project members.** Review a change in the temporary member registry. For repository settings, open a value, preview a change, confirm and inspect readback. Rollback requires a second review.

Each demo section uses an independent fixture. Closing the process disposes of the demo. Explicit `--view-preferences DIR` keeps named board views only. No model access or Git remote required.

Local inspection examples (replace capitalized arguments). Append `--json` for the initial page without Qt. Use only as the trusted local operator on data you can fully read. Local access is separate from signed-in console membership. Never serve the CLI as a remote endpoint or expose a socket, package or transcript to an untrusted principal.

```sh
ozagia-workspace --root REGISTRY --project ID --section decisions
ozagia-workspace --root REGISTRY
ozagia-workspace --root REGISTRY --project ID --section projects --group-by timeline
ozagia-workspace --root REGISTRY --project ID --section projects --blocked --group-by assignee
ozagia-workspace --root REGISTRY --project ID --agent-service SOCKET --section sessions --query parser
ozagia-workspace --root REGISTRY --project ID --agent-service SOCKET --session SESSION_ID
ozagia-workspace --root REGISTRY --project ID --agent-service SOCKET --section inference
ozagia-workspace --source src/ozagia/decision_view.py --symbol src/ozagia/decision_view.py::snapshot --direction callers
ozagia-workspace --source calc.py --baseline earlier --recording activity.jsonl
ozagia-workspace --pack PROJECT.ozma --at HEAD
ozagia-workspace --pack PROJECT.ozma --at HEAD --base BASE --offset 0
```

Registry-only mode supports switching active projects. Combine `--root REGISTRY --project ID`, `--pack`, `--source` and `--agent-service` for a single local menu. The operator supplies each source independently; no provenance link is implied. Project switching is disabled with attached external sources. Each source path must be an explicitly selected relative regular UTF-8 file, with no symlinks. Install the corresponding tag languages (`lang-python` for the example). Pack pages cover 30 items with up to 8 KiB of text preview per side. Views are snapshots; reopen after external changes. A failed read replaces the view with an unavailable state. Underlying errors are suppressed because they may contain private data.

## Second-cycle delivery status (historical)

| Work | Implemented evidence | Still open |
|---|---|---|
| N0/N1 | [SDK native host](native-host.md), authored Application IR, InterfaceIntent, local Interaction records and shared navigation. The Rust resolver checks the authored subjects before a second SDK widget compilation and admission. | One Qt candidate. Python still maps content to widget records. No general intent synthesizer, continuous revocation, exact scroll restoration or browser parity. The terminal uses the local reducer directly. |
| N2/N3 | [Planning](native-projects.md), responsive board, timeline, scheduling, blocker resolution and [two-process restart drill](native-recovery-drill.md). | Human acceptance needs authenticated evidence and independent review. No cross-machine writer exclusion or release rollback qualification. |
| N4/N5 | [Inference](native-inference.md) routing, settings and reservation recovery; [sessions](native-sessions.md) inbox, workers, lost reply, continuation and cancellation. Includes temporary real service read tests. | Rehearsals use fixed data. Live profile changes, unrestricted authoring, tool consent and handoff remain open. |
| N6 | [Code](native-code.md) graph nodes, links, text tree, sources, diffs, edge evidence and saved views. | Dense layouts, linked worker feed, full repository scale, Studio spatial parity and assistive technology. |
| N7 | [Pack/Delta](native-changes.md) pinned tree, history, highlighted diffs, threads, replacement proposals, checks and two votes with temporary ledger reopen. | Shared review service, atomic cross-store integration, production merge and remote writer. |
| N8 | Installed-wheel build, Qt keyboard, Rust fixture parity, [Gitea](native-forge-reference.md), Git, Pyright and LiteLLM comparisons | Production distribution of native libraries, other platforms, real assistive technology, human comparisons and independent sign-off. |

## Second integration run

* **122 native tests passed** under Xvfb with Pyright, native Qt and Rust recovery opt-ins. **809 additional tests passed** in the selected intent, gate, Pack, Studio, assurance, registry and OIDC suites. These are targeted runs, not a full repository test.
* [Raw Qt evidence](native-workspace-qt.json) includes schema checks for both authored and toolkit records, six painted sections, one temporary decision with zero attempts, and 100 samples each of initial frame rendering and repeated transitions. Initial rendering includes QApplication construction, both SDK resolver checks and a window grab, excluding fixture setup. Transition time measures drawing the current frame, delivering a simulated key and resolving the next frame before its paint. This cannot establish physical input-to-display latency.
* A fresh offline wheel installation compiled the host from its included build sources into a new directory, painted all six sections and performed the decision rehearsal from outside the repository. Requires cached Cargo and Python dependencies and system Qt development libraries.
* Gitea 1.25.4 kept the PR open after a request for changes; Delta rejected the round. Neither changed the base. The Gitea trial used default branch policy, so equivalent merge protection remains untested.

```sh
PATH="$PWD/.venv/bin:$PATH" PYTHONPATH=.:src:tests OZAGIA_LIVE_LSP=1 OZAGIA_NATIVE_TEST=1 OZAGIA_DRILL_RUST=1 \
  xvfb-run -a .venv/bin/python -m pytest -q tests/test_native*.py
xvfb-run -a .venv/bin/python scripts/native_workspace_qualification.py --sdk ../ozma-sdk-coherence
.venv/bin/python scripts/native_install_drill.py --sdk ../ozma-sdk-coherence
```

The qualification script additionally requires `jsonschema` in the test environment.

## First integration run (historical)

On Linux x86-64, Python 3.14.8, in the working checkout (which also had unrelated JavaScript indexing edits):

* Combined intent, native, Studio, Pack/Delta, assurance and gate selection: **775 passed** before the final demo additions. Latest native suite: **68 passed** with Qt and Pyright enabled. Owner and console regression selection: **315 passed**. These counts overlap. Scoped Ruff and `git diff --check` passed. No full-repository test claim.
* Built an offline wheel and installed with `lang-python` into a separate environment. From outside the checkout under `python -I` and Xvfb, the installed package and separately built SDK host painted all six sections and details. Qt keyboard input accepted the second temporary Delta vote and selected the pinned inference simulation. The test suite also drives the decision receipt and return sequence.
* `scripts/native_workspace_bench.py`: 100 runs over 100 pending optional gates, p95 list 0.719 ms, select 0.003 ms, return 0.728 ms. The fixture journal remained byte-identical. Warm local Python projection and navigation only; excludes SDK resolution, Qt painting and user time. No end-to-end latency claim.
* [LiteLLM 1.82.6](native-reference.md): four matching outcomes; unexpected 503 produced backup completion in LiteLLM and uncertain spend in Ozagia. The fifth outcome remains incomplete in Ozagia. Known outages were predeclared only for Ozagia.
* `tests/test_native_publication.py`: Git and Pack agreed on three file changes. A stale remote refused publication. After a fresh publication to an isolated bare repo and discarded reply, readback matched the proposed tree, generation trailer, parent and one added commit. No real remote contacted.
* `tests/test_native_workspace.py`: Pyright 1.1.414 agreed on the definition and caller line for a two-file fixture. This checks two locations; it does not measure graph precision generally. GitHub Projects, VS Code Agents, Sourcegraph and GitLab user trials remain unmeasured. No product parity claim.

```sh
PATH="$PWD/.venv/bin:$PATH" PYTHONPATH=.:src:tests OZAGIA_LIVE_LSP=1 OZAGIA_NATIVE_TEST=1 \
  xvfb-run -a .venv/bin/python -m pytest -q tests/test_native*.py
.venv/bin/python scripts/native_workspace_bench.py
```
