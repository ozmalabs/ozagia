# Native workspace · fourteenth integration run

[Execution DAG](../plans/native-remaining.md) · [Previous run](native-workspace-thirteenth.md) · [Build the Qt host](native-workspace.md)

## Inspect local models

Use `ozagia-workspace --ollama` for Qt or append `--terminal`, `--json` or `--intent`. This explicit, standalone operator source reads `/api/tags` and `/api/ps` at `127.0.0.1:11434`. It assumes a trusted local service. It makes no generation, model load, download or configuration requests. Refresh reads both endpoints again and clears comparisons. A changed digest between snapshots, duplicate model names or an unavailable service hides the inventory. Requests are synchronous with two-second socket timeouts, a 1 MiB response limit and a maximum of 512 models per response.

Search by model name, filter to loaded models, inspect the digest, reported memory and VRAM, then pin one model and open another to compare sizes. The pin lasts only in this view and never changes routing. The Qt image uses synthetic data.

![Example local model inventory](../ui/preview/native-ollama.png)

The actual local service reported nine installed models and zero loaded before evaluation. The [persistent evaluation drill](native-local-read.md) ran one reviewed question against `gemma3:4b` and settled 20 input plus 3 output tokens. A separate process reopened the same settlement without offering generation. The live inventory then reported one loaded model. The temporary private ledger was removed after readback. The validation initially refused a group-writable ancestor; the successful run used a dedicated private directory under the operator home. There is no new production dispatch route.

## Recovery and delivery

* **P** — [Signed runtime recovery](native-upgrade.md) now verifies and publishes intact pending files at verified startup after installer death, only when the committed version and manifest match. Missing or damaged staging still requires operator recovery. No power-loss or cross-platform claim.
* **W** — [Worker restart](native-checkpoint-workflows.md) migrates compatible v1 grammar and ledger checkpoints to v2. Inspect the migration before confirming and granting a fresh read. Other worker types remain unsupported.
* **M** — After publishing to disposable main, select **Linked delivery → Inspect disposable remote**. A real Git push updates a separate temporary bare receiver under an explicit expected-ref lease. [Lost reply reconciliation](native-delivery-remote.md) checks the receiver without another push. No external server or hosted branch controls are involved.

## Integration checks

The combined native and project-owner selection passed **622 tests in 262.62 seconds**, including the upgrade drill, accessibility, rollback, live Pyright and Rust. The first run had failed on an unsafe temporary ancestor, a missed recording update and interrupted Orca speech. Tests now use a private fixture directory, recording events force a fresh read and the speech harness gives Orca time to announce required controls. Overlapping follow-ups covered the final timeline changes and live inventory comparison. `OZAGIA_OLLAMA_INSPECT=1` enables comparison of model names and digest prefixes with `ollama list` and `ollama ps`; both matched in a later idle snapshot.

The installed wheel rendered all eight sections, verified the review owner and pushed to the disposable Git receiver. Firefox 146.0.1 completed 207 interactions and 66 automated accessibility and reflow checks including lost-reply recovery. The decision trace produced one decision, zero attempts and rejected stale activation. The full repository suite and human trials were not run.

## Responsiveness

The [fresh-process measurements](native-cold-20261224.md) include 600 Qt launches under Xvfb. Default local picker and board p95 were 228 and 252 ms. **The disposable board missed the two-second target in 12 of 100 trials** (p95 3.916 s). In a separate tmpfs run demo p95 was 243 ms. Load and host builds differed; the second sample does not close the default startup issue.

The [sustained timeline trace](native-timeline-worker.md) retained all 100 updates. Recording-to-workspace p95 fell from 5.882 s to 719 ms with the v5 host's 250 ms timeline timer. Rebuild the host to use the shorter interval. Existing v4 binaries keep two-second timers, as do inbox and session monitors. The benchmark ends before paint. Direct service subscriptions and independent user measurements remain open.
