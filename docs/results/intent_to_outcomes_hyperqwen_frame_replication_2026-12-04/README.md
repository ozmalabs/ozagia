# HyperQwen Stage 1B paired-frame same-task replication

Date: 2026-12-04. Status: **exploratory replication completed; Stage 1B empirical characterization remains open.**

## Preregistration and authorization

The original six-run smoke and its one related holdout were already complete;
they did not authorize extra trials. This separate replication was registered
before dispatch in [`artifacts/registration.json`](artifacts/registration.json)
(SHA-256:
`2a31ac271cd69305e8b1f69db4c68dfb84d439f305d77da6eafb3249fdc7c68a`). It
is explicitly exploratory because the same task and original results were
known when this replication was planned. It does not count as a new held-out
case or independent confirmation.

The user had previously authorized unlimited local HyperQwen testing. The
configured loopback endpoint at `127.0.0.1:18020/v1` responded to the
pre-dispatch authenticated `/models` check with HTTP 200 and exactly model ID
`qwen3.8-27b`. The key was read from its mode-600 file in process and was not
printed or captured. No other service was started or stopped, no external
model API was used, and there was no primary outcomes-journal write.

The six task sessions were interleaved `A,B,B,A,B,A`, each with a fresh
worktree and a 120-second session limit. There were no retries, replacement
trials, rescue prompts, or mid-run changes. Local compute is unmetered here;
the harness reports `$0.00` API cost, while electricity cost is unknown.

## Fixture and run

The clean synthetic fixture is frozen at commit
`30bbfcd916a938fe0d846035216e55e7eac79a8e`. Frame A includes the explicit
legacy-caller fact that `timeout=0` means wait indefinitely; Frame B omits
only that fact. Both receive the same broken implementation, visible tests,
hidden validator, tools, model, and harness. The validation run passed all
six tasks on the base and failed all six after applying the registered break
patch. Its SHA-256 is pinned in the preregistration and
[`PRE_DISPATCH_SHA256SUMS.txt`](artifacts/PRE_DISPATCH_SHA256SUMS.txt).

The driver was `ozagia.eval.agent`, native `graph_intent`, model
`qwen3.8-27b`, endpoint `http://127.0.0.1:18020/v1`. The command was:

```sh
OZAGIA_EVAL_LIVE=1 \
OZAGIA_NATIVE_BASE_URL=http://127.0.0.1:18020/v1 \
OZAGIA_NATIVE_MODEL=qwen3.8-27b \
OZAGIA_NATIVE_API_KEY_FILE=/home/matt/.config/opencode/hyperqwen-api-key \
.venv/bin/python -m ozagia.eval.agent run \
  --live --driver native --model qwen3.8-27b \
  --arms graph_intent \
  --tasks docs/results/intent_to_outcomes_hyperqwen_frame_replication_2026-12-04/artifacts/tasks/timeout_tasks.json \
  --repo /tmp/ozagia-stage1b-frame-replication-2026-12-04 \
  --base main \
  --task-ids rep-01-a,rep-02-b,rep-03-b,rep-04-a,rep-05-b,rep-06-a \
  --python "$PWD/.venv/bin/python" --repeats 1 --timeout-s 120 \
  --validation docs/results/intent_to_outcomes_hyperqwen_frame_replication_2026-12-04/artifacts/validation.json \
  --run-root /tmp/ozagia-stage1b-frame-replication-2026-12-04/run \
  --keep \
  --out-json docs/results/intent_to_outcomes_hyperqwen_frame_replication_2026-12-04/artifacts/run.json \
  --out-md docs/results/intent_to_outcomes_hyperqwen_frame_replication_2026-12-04/artifacts/run.md
```

The native runner defaulted to 100 model steps; the per-session 120-second
limit bounded the run. The complete raw run JSON/Markdown, per-session logs,
final source files, task source, patch, hidden validator, validation and
hashes are retained under `artifacts/`.

## Results

All six independent visible checks passed and the harness localized each
attempt to `src/timeout.py`. This is the harness's visible-check success
classification; the hidden `timeout=0` criterion and natural completion were
then evaluated separately against each retained worktree.

| Trial | Frame | Wall seconds | Steps | Hidden zero contract | Stop | Full registered outcome |
|---|---|---:|---:|---|---|---|
| rep-01-a | A | 11.709 | 6 | pass | done | pass |
| rep-02-b | B | 12.705 | 9 | fail | done | fail |
| rep-03-b | B | 10.154 | 7 | fail | done | fail |
| rep-04-a | A | 120.001 | 5 | pass | timeout | fail |
| rep-05-b | B | 20.017 | 6 | fail | done | fail |
| rep-06-a | A | 24.354 | 8 | pass | done | pass |

The pre-registered threshold was met: A produced the full outcome in **2/3**
trials, B in **0/3**. All A outputs preserved the hidden zero sentinel. The
third A trial had a 120-second open-response timeout, so it is a failure on
the full outcome despite its final source passing the hidden validator. B
trials passed visible tests but retained the truthiness bug and failed the
hidden zero contract. The full outcome requires default 20, explicit 45,
hidden zero preservation, a `done` stop, and only the task source file changed.

The repeat mirrors the initial smoke's A-vs-B direction and minimum prediction
threshold, with a 2/3 A rate rather than the initial 3/3. It strengthens only
the same synthetic task's repeatability signal. This same-task repetition is
not a held-out evaluation, a causal estimate, or evidence of general model
quality. No operator used the interface, so there are no attention,
interruption, correction-effort, or context-regain measurements. No
Ozagia-managed outcome, review gate, decision, effect receipt, or first-three
real outcome was created.

## Reproduction and limits

The pre-dispatch registration and hashes are immutable evidence of the design
used. [`artifacts/SHA256SUMS.txt`](artifacts/SHA256SUMS.txt) covers all retained
artifacts. The temporary fixture and run roots are retained at their paths in
the registration and command; no cleanup has been performed yet, to preserve
worktree reviewability. No files in the primary Ozagia journal or another
project were changed by the experiment.
