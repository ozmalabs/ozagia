# Agent end-to-end evaluation

- Driver: `opencode` (live backend; see docs/features/AGENT_E2E_EVAL.md)
- Backend: `opencode`, model `opencode-go/deepseek-v4.1-flash`
- Total reported cost: $0.0
- Base: `b265412e500cda2a2aa4b90c409807eda70523e5`
- Arms: baseline
- Repeats per task and arm: 1
- Tasks: 1
- Check interpreter: `/tmp/nv314/bin/python` (explicit --python)
- Validated before the run: yes (reused `/tmp/ozagia-numpy-deepseek-runs-c/validation-c.json`), 1 of 1 task(s) passed with `/tmp/nv314/bin/python`
- Success over valid runs: baseline 1/1.
- Per task (agent time, without setup and index): baseline 336.2 s.
- Amortized over 1 task on one revision ((index cold + 0 × index repeat) / 1 + setup + per task): baseline 336.8 s.

## Per arm

| arm | runs | valid runs | invalid runs | success | success rate | paired rate | mean wall s | mean prep s | prep failures | driver errors | mean tokens in | mean tokens out | mean cost USD | mean tool calls | mean MCP calls | localization rate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline | 1 | 1 | 0 | 1 | 1.0 | 1.0 (1/1) | 336.152 | 0.0 | 0 | 0 | 62447.0 | 5224.0 | 0.0 | 45.0 | 0.0 | 1.0 |

Success and success rate count the arm's valid runs: a run whose check failed as `harness` or `environment` for a reason the agent cannot have caused (see Invalid runs) is invalid. Paired rate counts only the (task, repeat) cells valid in every arm (successes/cells), so arms compare over the same runs. Token, cost and tool columns cover every run and are blank where the driver reports no value. MCP calls count calls to the ozagia MCP server. Prep (dev_memory snapshot and tag cache) runs before the driver timer; mean prep s is 0 for baseline.

## Time per component

Mean seconds per run. Setup is per session (every task is a session), index cold per revision, index repeat what a later session on the same revision pays instead (snapshot load + refresh + tag cache). Pay-once = setup + index cold. Amortized = (index cold + 0 × index repeat) / 1 + setup + per task.

Each arm's own valid runs, the runs of its success rate (see Invalid runs); the headline compares arms over the (task, repeat) cells valid in every arm.

| arm | runs | runs with breakdown | timed out | setup | index cold | index repeat | model | model without hint | tools | in ozagia | in built-in | daemon overhead | other | timeout tail | hint waited | per task | pay-once | amortized | check | uncached input tokens | cached input tokens |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline | 1 | 1 | 0 | 0.6 | 0.0 |  | 139.0 |  | 191.6 | 0.0 | 207.0 | 0.0 | 5.6 | 0.0 |  | 336.2 | 0.6 | 336.8 | 139.0 | 62447.0 | 1080320.0 |

Model is the wait from one step's end to the next step's first tool call, plus a step's last tool end to its finish (prefill and generation together). Model without hint leaves out the plugin's hint wait that falls in model time (arms with the plugin only). Tools is the union of tool-call intervals; in ozagia, in built-in and daemon overhead are sums over calls, so with parallel calls they can exceed it. Other is the rest of the driver wall: start-up, the first request's wait and exit. Timeout tail is, for a run killed at its timeout, the time after its last event (an unanswered request or a running tool). Hint waited is the time the plugin waited for the daemon's task hint (at most 6 s per hint; it lies in model or other). Check is not agent time. * marks a partial setup sum (a lower bound). Blank cells are unknown. Definitions: docs/eval_agent.md.

### Tools (mean per run)

| arm | tool | calls | driver s | in ozagia s | in built-in s | daemon overhead s | plugin and IPC s |
|---|---|---|---|---|---|---|---|
| baseline | edit | 2.0 | 3.3 | 0.0 | 3.3 | 0.0 | 0.0 |
| baseline | shell | 43.0 | 203.6 | 0.0 | 203.6 | 0.0 | 0.0 |

## Agent tests and check

The agent's last pytest in its transcript (class and summary) next to the check's class. The two can differ: another interpreter, other tests, edits after the agent's last run.

| task | arm | repeat | agent last pytest | agent summary | check | note |
|---|---|---|---|---|---|---|
| numpy-maskedarray-fillvalue-32401 | baseline | 1 | passed | 4425 passed, 2 xfailed in 8.13s | passed |  |

## Per task (paired)

| task | baseline |
|---|---|
| numpy-maskedarray-fillvalue-32401 | 1/1 |
