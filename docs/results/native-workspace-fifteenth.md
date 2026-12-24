# Native workspace · fifteenth integration run

[Release DAG](../plans/native-remaining.md) · [Previous run](native-workspace-fourteenth.md) · [Launch instructions](native-workspace.md)

## Reviewed Qt evaluation

![Local evaluation confirmation in Qt](../ui/preview/native-evaluation.png)

The separate [local evaluation command](native-local-read.md) now opens the native inventory with `--qt`. Choose **gemma3:4b → Local evaluation → Run one local question**. The confirmation shows the fixed synthetic prompt, model digest, endpoint, generation limit and reservation. Generation runs in one background job. Leaving the page preserves the job and returning shows progress or the result. Closing waits for completion. The ordinary `--ollama` workspace stays read-only.

The live `gemma3:4b` check matched Atlas and recovered the settled 20 input and 3 output tokens after reopening the private ledger. One automation attempt exceeded the Qt test action's six-second refresh window. The successful asynchronous trace waited for the job before asking Qt to collect its result. These were separate synthetic evaluations, each with a fresh temporary ledger. No external provider or project data was used.

## Integration evidence

* **F — [OIDC session changes](native-oidc.md).** Two Chromium sessions reviewed the same gate. Logout invalidated one confirmation. Role downgrade invalidated both outstanding reviews even after the role was restored. Fresh confirmation recorded one audited rejection and zero attempts. Provider-initiated logout and independent machines remain open.
* **S — [Demo startup](native-cold-cycle15.md).** Keeping an idle SQLite connection during disposable fixture seeding reduced observed `fsync` calls from 66 to 49. In two 100-launch batches, p95 went from 1,431.537 to 457.910 ms. No post-change launch exceeded two seconds. Peak RSS at p95 rose by 1,736 KiB. Machine load was uncontrolled.
* **S — [Worker feed](native-feed.md).** Selected Code can observe a trusted local producer on a private Linux Unix socket. Tests use full synthetic Studio snapshots and a separate producer. Gaps, stale snapshots and permission changes prevent publication. The consumer sends no project data. A deployed streaming producer is still required.
* **M — [Git receiver](native-delivery-remote.md).** Linked delivery pushes and fetches over smart HTTPS with disposable mutual TLS and a bearer credential. Receiver policy binds the update to the reviewed commit and expected main tip. Lost-reply reconciliation uses a fresh fetch. The receiver stays on loopback; no hosted Git account or multi-machine qualification is implied.

## Verification

The final focused selection passed 93 tests, including both Chromium OIDC cases, HTTPS Git delivery, local evaluation, startup, monitoring and socket feeds. The counts overlap the combined run. Ruff and whitespace checks passed.

The combined native and project-owner suite passed 663 tests with two optional Chromium OIDC cases skipped. Both ran in a separate integration selection. The combined run began before the final TLS changes. The installed wheel rendered eight Qt sections and verified the new command, review owner, disposable receiver push and local release. Firefox 146.0.1 completed 207 interactions and 66 accessibility and reflow checks, with one decision, zero attempts and stale activation refused. The longer `node scripts/native_browser_trace.cjs --chromium` trace failed during the first audit because Chromium's GPU process crashed. Chromium parity, human usability and U4 approval remain open. The full repository suite was not run.
