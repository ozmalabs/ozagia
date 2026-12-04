# Agent end-to-end evaluation

- Driver: `native` (live backend; see docs/features/AGENT_E2E_EVAL.md)
- Backend: `native`, model `qwen3.8-27b`
- Total reported cost: $0.0
- Base: `main`
- Arms: graph_intent
- Repeats per task and arm: 1
- Tasks: 1
- Check interpreter: `/home/matt/ozmadev/ozagia/.venv/bin/python` (explicit --python)
- Validated before the run: yes (reused `/tmp/ozagia-hyperqwen-frame-study.NE0lJV/holdout-validation.json`), 1 of 1 task(s) passed with `/home/matt/ozmadev/ozagia/.venv/bin/python`
- Success over valid runs: graph_intent 1/1.
- Per task (agent time, without setup and index): graph_intent 11.3 s.
- Amortized over 1 task on one revision ((index cold + 0 × index repeat) / 1 + setup + per task): graph_intent 11.5 s.

## Per arm

| arm | runs | valid runs | invalid runs | success | success rate | paired rate | mean wall s | mean prep s | prep failures | driver errors | mean tokens in | mean tokens out | mean cost USD | mean tool calls | mean MCP calls | localization rate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| graph_intent | 1 | 1 | 0 | 1 | 1.0 | 1.0 (1/1) | 11.324 | 0.1 | 0 | 0 | 11989.0 | 1279.0 |  | 7.0 | 0.0 | 1.0 |

Success and success rate count the arm's valid runs: a run whose check failed as `harness` or `environment` for a reason the agent cannot have caused (see Invalid runs) is invalid. Paired rate counts only the (task, repeat) cells valid in every arm (successes/cells), so arms compare over the same runs. Token, cost and tool columns cover every run and are blank where the driver reports no value. MCP calls count calls to the ozagia MCP server. Prep (dev_memory snapshot and tag cache) runs before the driver timer; mean prep s is 0 for baseline.

## Time per component

Mean seconds per run. Setup is per session (every task is a session), index cold per revision, index repeat what a later session on the same revision pays instead (snapshot load + refresh + tag cache). Pay-once = setup + index cold. Amortized = (index cold + 0 × index repeat) / 1 + setup + per task.

Each arm's own valid runs, the runs of its success rate (see Invalid runs); the headline compares arms over the (task, repeat) cells valid in every arm.

| arm | runs | runs with breakdown | timed out | setup | index cold | index repeat | model | model without hint | tools | in ozagia | in built-in | daemon overhead | other | timeout tail | hint waited | per task | pay-once | amortized | check | uncached input tokens | cached input tokens |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| graph_intent | 1 | 1 | 0 | 0.0 | 0.1 | 0.1 | 11.0 |  | 0.2 | 0.1 | 0.1 |  | 0.1 | 0.0 |  | 11.3 | 0.1 | 11.5 | 0.1 | 9397.0 | 2592.0 |

Model is the wait from one step's end to the next step's first tool call, plus a step's last tool end to its finish (prefill and generation together). Model without hint leaves out the plugin's hint wait that falls in model time (arms with the plugin only). Tools is the union of tool-call intervals; in ozagia, in built-in and daemon overhead are sums over calls, so with parallel calls they can exceed it. Other is the rest of the driver wall: start-up, the first request's wait and exit. Timeout tail is, for a run killed at its timeout, the time after its last event (an unanswered request or a running tool). Hint waited is the time the plugin waited for the daemon's task hint (at most 6 s per hint; it lies in model or other). Check is not agent time. * marks a partial setup sum (a lower bound). Blank cells are unknown. Definitions: docs/eval_agent.md.

### Tools (mean per run)

| arm | tool | calls | driver s | in ozagia s | in built-in s | daemon overhead s | plugin and IPC s |
|---|---|---|---|---|---|---|---|
| graph_intent | edit | 1.0 | 0.1 | 0.1 | 0.0 |  |  |
| graph_intent | grep | 1.0 | 0.0 | 0.0 | 0.0 |  |  |
| graph_intent | read | 3.0 | 0.0 | 0.0 | 0.0 |  |  |
| graph_intent | shell | 2.0 | 0.1 | 0.0 | 0.1 |  |  |

## Graph daemon and plugin

| arm | runs | mean captured calls | mean passthrough calls | total fallbacks | plugin-load failures | daemon failures |
|---|---|---|---|---|---|---|
| graph_intent | 1 | 5.0 | 2.0 | 0 | 0 | 0 |

Captured calls are tool calls the graph layer handled. Passthrough calls are calls it left to the built-in by design (not mapped). Fallbacks are calls where the graph layer failed: for the daemon, the plugin's fallback reports (daemon error, timeout, outcome unknown), one per call; for the native loop, intent-layer exceptions. A plugin-load failure is a run whose daemon recorded no `hello` (or gave no stats).

## Agent tests and check

The agent's last pytest in its transcript (class and summary) next to the check's class. The two can differ: another interpreter, other tests, edits after the agent's last run.

| task | arm | repeat | agent last pytest | agent summary | check | note |
|---|---|---|---|---|---|---|
| heldout-retry-a | graph_intent | 1 | none |  | passed |  |

## Per task (paired)

| task | graph_intent |
|---|---|
| heldout-retry-a | 1/1 |
