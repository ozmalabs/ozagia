# Stage 1B Ozagia-managed HyperQwen pilot

Date: 2026-12-02. Status: **the exact proposal was approved and applied to the primary checkout.** This is a real Ozagia-managed local documentation task, not a synthetic frame task. The original pilot artifacts below remain a historical snapshot of the disposable checkout; the primary application and decision are now recorded in the primary checkout's canonical `.ozagia/outcomes/` journal.

## Workflow

- Project snapshot: isolated from the primary checkout at source HEAD `09c41f4bd0cfec9cfa29bda8a112baa8be5e4a22`; the selected current working-tree files were copied into a synthetic local baseline commit `a4e1ffa4fa71670cff8f4bc3b382890c7f0bd266`. It used its own `.ozagia/outcomes/` journal.
- Model: local HyperQwen service, API alias `qwen3.8-27b`, Swift 1.5 Qwen3.8-27B W4A16; service profile in `~/code/setup/services/hyperqwen/README.md`. API key was read from the local key file and is not included in this evidence bundle.
- Harness: `ozagia agent --mcp coding --mcp-tool-deny-all --sample-process-tree`; graph plugin loaded. MCP tools were denied. Prompt asked for a read-only proposal and no file edits.
- Task: add a short operator procedure to `docs/ops.md` explaining how to resume canonical outcomes work, distinguish it from caller-curated ops receipts, and stop on pending decisions, stale authority, or uncertain effects.
- Model run: exit 0, 43.681 seconds, 12 graph-plugin calls captured, 0 passthrough calls, 0 fallbacks. The model did not edit the target; a post-run comparison found all 1,505 tracked paths still matched the baseline, and the target hash was unchanged. Its full proposed document is `proposed-docs-ops.md`.
- Canonical journal: `artifacts/canonical-outcomes-journal.jsonl`, one workflow store for the pilot. It records intent, work, attempt, effect, evidence, required review gate and transition to `waiting_decision`.
- Effect: `or-00000005-21281fda8d37`, target `docs/ops.md`, base SHA-256 `028b5ff0b87d9876d64210214b14c50cb215a0978a0bb8797cd0be8b009ac7dc`, new SHA-256 `e52b444a289fd7761b621f897ab810c9482b2acd805a3c4a580fa1d6ce775d77`.
- Validation: `git diff --check` and bounded content assertions passed; the documented `show` and `return-to-work` commands/options were checked against CLI help. `outcomes validate` correctly refused because the target is Markdown and that validator requires `.py`/`.pyi`. This limited check is recorded as current-revision evidence; it is not human review.
- Recovery: a separate CLI invocation replayed the effect as duplicate and left target bytes unchanged. Reopened `show` and `return-to-work` agree on the current attempt/evidence and expose the exact pending gate. See the reopened artifacts.
- Gate: `stage1b-operator-review`, record `or-00000007-17555b7a2f81`, pinned to the intent revision, action digest, target and base hash. No decision has been recorded. The attempt is terminal succeeded, but the intent waits for the user’s decision.

## Resource and measurement limits

The harness process-tree sampler captured 50 samples: peak RSS 810,860,544 bytes, PSS 702,804,992 bytes, 5 processes and 49 threads. These include the local CLI/OpenCode/daemon process tree for this one run, not the HyperQwen server, operator attention, idle memory, or a comparable Dev Manager workload. The shared-cgroup peak is not attributable to this run and is retained only as a limitation in the machine summary. No attention, interruption, or context-regain measurement is claimed.

## Decision and primary-worktree application

The user approved the exact `proposed-docs-ops.md` content in ChatGPT after
review. The action digest was recomputed against the primary checkout's current
`docs/ops.md` base and matched the pilot gate digest
`53101e2bb7fbfc06f16a2e5a9b6db54ca864aa76f848cb5a61974557172ef560`.
The primary canonical journal records intent
`stage1b-primary-docs-ops-20261202`, required gate `stage1b-operator-review`,
approved decision `or-00000005-ee0e2a6fe72c`, effect receipt
`or-00000007-86bf93365aed`, validation evidence `or-00000008-e90481b6ff3a`,
satisfied outcome `or-00000010-31c3cf660ccf`, and terminal intent transition
`or-00000011-9a80376bc05b`. `effect-local` applied the exact bytes through
`edit/txn.py`; the change was base-hash checked and backed up under
`.ozagia/edits/backups/`. The target now has SHA-256
`e52b444a289fd7761b621f897ab810c9482b2acd805a3c4a580fa1d6ce775d77`.

The pilot's archived `canonical-outcomes-journal.jsonl` still shows its own
gate as pending because that file records the disposable checkout at capture
time. It is historical evidence, not a second live workflow store. The
primary checkout's `.ozagia/outcomes/` journal is the current canonical store.
This closes the local Stage 1B approval/application milestone, but does not
establish productivity improvement or complete the first-three-real-outcomes
characterization.
