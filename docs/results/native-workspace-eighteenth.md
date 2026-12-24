# Native workspace · eighteenth integration run

[Release dependencies](../plans/native-remaining.md) · [Previous run](native-workspace-seventeenth.md) · [Qt setup](native-workspace.md)

## Local inference

![Live local inference with a fresh ledger](../ui/preview/native-local-inference.png)

```sh
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.native_local_inference --live \
  --model gemma3:4b --state-dir "$HOME/.ozagia-example-chat"
```

The installed command is `ozagia-inference`. Use `--terminal` for linear navigation.
Choose a trusted installed model and a private directory. The [chat ledger](native-chat-owner.md)
stores plaintext messages. The home screen shows the available accounting units,
the number required to send a message and the selected deployment's reported memory.
Use **Compare installed models** to inspect other models without changing the
conversation binding. **Manage model memory** permits one reviewed load or unload
per launch. A load uses shared resources and an unload can disrupt other clients.
An uncertain change requires inspection and a new launch before chatting. A lost
chat response keeps the reservation across launches. The normal workspace's
`--ollama` command remains read-only.

The [isolated Ollama drill](native-chat-drill.md) exercised two-process contention,
reopened a completed 23-token turn and discarded a second real reply before
settlement. The next owner retained the 2,176-unit hold, with 14,185 available,
and refused both preview and send. This is local accounting. No paid fallback or
production worker dispatch was enabled.

## Product comparisons

The [trial kit](native-trial-kit.md) can open validated aggregate results in Qt or
the terminal. It reports completion, incidents and paired time and action ratios
against the console and reference product. The UI tests use synthetic rows.
No representative participant results or release decisions are claimed.

## Timeline and concurrent reviews

* [Worker feed to Qt](native-feed-qt.md): the initial 100-round test exposed that a long timeline could hide the latest assignment. A new shortcut keeps it among the first twelve presented rows. All 100 follow-up updates passed with p95 721.02 ms from before the write and 612.10 ms from write return. The benchmark includes Qt window capture and teardown on Xvfb.
* [Review concurrency](native-review-race.md): seven client processes connected to a single loopback mTLS owner. Two competing revisions yielded one replacement. Reviewers needed fresh votes and checks, and the integrators obtained a single receipt. Explicit retry IDs for initial comments and checks let a client repeat the same operation without appending a second event.

## Verification

The combined native and project-owner selection passed 817 tests in 273.45 seconds.
Overlapping follow-ups covered the final timeline changes (103 tests) and the
inference and trial results screens (61 tests), plus review, delivery and release
behavior after the retry changes (82 tests). Firefox 146.0.1 and Chromium
159.0.8154.6 each completed 211 interactions and 70 accessibility and reflow
checks on the offline demo, with one decision, zero attempts and stale activation
refused. The installed wheel exposed the
new command and rendered all eight Qt demo sections. No production writer was
enabled. Independent identity, deployment, worker, provider and participant
qualification remain open.
