# Native workspace · twelfth integration run

[Release DAG and execution plan](../plans/native-remaining.md) · [Launch instructions](native-workspace.md) · [Previous run](native-workspace-eleventh.md)

Six parallel implementation workstreams covered A, R, I, C, G and D. The integration work added the dependency checks and comparison scorer (T), then exercised the combined workspace (Q).

## Try the changes

* **Sessions → Start session**: enter `Total ledger`, submit and confirm. Allow once and checkpoint, inspect the partial total of 100, restore, confirm and grant fresh consent. The final balance is 155. [Two fixed checkpoint workflows](native-checkpoint-workflows.md).
* **Inference → Loopback inference read**: toggle to drop the reply, review and confirm. Go back to **Budget and recovery → Recover loopback read** and inspect the receipt. Settlement reduces the 0.60 synthetic hold to a 0.20 charge. [Client replacement and concurrent settlement](native-inference-recovery.md).
* **Changes → Shared review rehearsal**: open a reviewer and approve the proposal. Reopen to check the ledger. [Owner process and loopback TLS](native-forge-transport.md) use a disposable ledger, selectable identities and the same local OS user. The separate [decision handoff](native-handoff.md) now supports an independently restarted client looking up a lost reply.
* **Code → Worker timeline**: [watch a selected recording](native-timeline-worker.md). One background read can run at a time. A blocked read holds the slot; full source reload remains synchronous.
* [Signed launcher](native-verified.md): configure the five absolute trusted paths and start `ozagia-verified-workspace`. The ordinary launcher remains available. Deployment policy must still control which entry points and trust roots are accessible.

## Verification

* The combined native and project-owner selection passed 531 tests in 185.13 seconds, including Qt, Orca, Pyright, Rust and rollback. A subsequent overlapping 17-test selection covered the final trial CLI and timeline worker. The full repository suite was not run. Ruff and Git whitespace checks passed.
* `node scripts/native_browser_trace.cjs` — Firefox 146.0.1, 191 interactions and 54 automated accessibility and reflow checks, one decision, zero attempts, stale activation refused.
* `TMPDIR=/tmp/opencode .venv/bin/python scripts/native_install_drill.py --sdk ../ozma-sdk-coherence` — offline wheel, signed launcher menu, all eight Qt sections, isolated review vote, saved view, fork and disposable local release passed on this Linux machine.
* The DAG and trial tests exercise synthetic comparisons and check the three scorer exit codes. They provide no human timings or parity result. Production authority, worker dispatch, external publication and release remain gated.
