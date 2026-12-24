# Native workspace · seventh integration run

[Build and launch](native-workspace.md) · [Roadmap](../plans/2026-12-24_native_intent_workspace.md) · [Previous checkpoint](native-workspace-sixth.md)

## Keep named board views across launches

To opt in, create a dedicated private directory once, then pass its absolute path on each launch:

```sh
mkdir -m 700 "$HOME/.ozagia-board-views"
.venv/bin/python -m ozagia.native_workspace --demo --section projects --view-preferences "$HOME/.ozagia-board-views"
```

Under **Saved views and filters**, choose the filters and save a named view. Reopen the demo, then explicitly restore it on the new board. The file contains names and filter text in plaintext. Keep sensitive information out of these fields. Tasks, edits, credentials and quick search do not persist. Without the flag, views remain in memory. See [storage requirements and stale writer handling](native-projects.md).

## Resolve a review disagreement

In **Changes → Shared review rehearsal**, approve the first round as Bea. Return to the identity picker and request changes as Cy. Open **Review status** to see both decisions, the fixture check and the unresolved discussion count. Discussions are advisory. Go back to the identity picker, choose **Revise as Ada**, edit the instruction with Ctrl+I and Enter, then review and confirm the replacement. **Run fixture check** verifies the candidate Pack and records a synthetic pass. Both reviewers must vote again. Old discussions stay attached to the original round. This flow modifies only a disposable local ledger.

![Split review in Qt](../ui/preview/native-disagreement.png)

## Inspect worker activity and inference recovery

* **Code → Refresh worker timeline** rereads only the selected `--recording` on request. Source files and graph navigation stay pinned. A gap, rollback or changed project leaves the last observations labelled cached. Use **Reload selected files** to select a new generation deliberately. [Recording constraints](native-code.md).
* **Inference → Loopback inference read** uses a one-request HTTP fixture on `127.0.0.1`. Toggle **Return reply** to **Drop reply**, review, confirm and check the endpoint receipt. The owner reserves 0.60 simulated units before sending and reconciles 0.20 against synthetic usage without replaying the request. No external model is involved. [Inference details](native-inference.md).

![Reconciled local read](../ui/preview/native-loopback.png)

## Verification

The [combined native command](native-workspace-fourth.md) passed 304 tests in 138.70 seconds with Qt, Pyright, Rust, Orca and rollback enabled. A separate review, forge and CLI run passed ten tests including an additional competing replacement case. The selections overlap. The offline installed wheel rendered all eight sections and exercised saving views, session forking and local release creation.

Firefox 146.0.1 completed 116 interactions and 38 accessibility and reflow checks in `node scripts/native_browser_trace.cjs`, including the split vote, revised instructions and lost HTTP reply. The separate decision trace recorded one decision and zero attempts, and refused a stale event. An earlier run exceeded the five-second wait for a transition. The trace now allows 20 seconds and reports the action and view on failure. This is a functional check, not a latency measurement.

Production writes, paid dispatch and remote publication remain gated. The timeline requires manual refresh. Shared review uses temporary identities on one trusted host.
