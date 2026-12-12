# Workboard v1: ten-minute local Qwen4 pilot

One run per route, using `llama-cpp/qwen4-35b-a3b` and OpenCode 2.4.6.
The task, fixture, verifier, order (seed 31), and editing permissions were
the same as in the [first pilot](workboard_qwen4_pilot_2026-12-11.md).
This pilot raised the shared cap to 600 seconds and supplied `SPEC.md` to
the tools-off planner. Cache state was uncontrolled.

| Route | Execution | Acceptance | Observed failure |
| --- | ---: | ---: | --- |
| Ozagia direct | 230.516 s, exit 0 | 0/5 | Circular import prevented CLI startup; developer tests exceeded the verifier's 15-second cap. |
| Ozagia planned | 12.419 s, stopped before delegation | 0/5 | Both planning responses chose one worker, but its assignment exceeded the 600-character validation limit. |
| Direct OpenCode with Ozagia editing permissions | 359.541 s, exit 0 | 2/5 | HTTP concurrency and rollback passed. Cycle detection, legacy import, and the submitted developer suite failed. |

No candidate verified. Both direct arms finished within the longer cap,
so the remaining failures cannot be attributed to the build timeout. The
planned arm still produced no build; its elapsed time is not paired with
the other routes as a delivery-time comparison. The traces identify a
concrete coordinator defect: the planner's output contract did not disclose
the validator's character limits. The prompt now lists those limits, the
retry identifies the rejected field, and Workboard asks for a concise task
that points the worker to `SPEC.md`.

Original report and trajectories: `/tmp/opencode/workboard-pilot2.DT4BBp/run/report.json`
(local artifacts).

## Planned-arm follow-up

Disclosing the field limits and giving field-specific retry feedback did not
by itself unblock local Qwen4. Both responses again restated the spec and
exceeded the task limit. This isolated run took 13.915 seconds and started no
worker. Its report is at
`/tmp/opencode/workboard-plan-check.rbKxNj/run/report.json`.

Placing the spec before the instructions and asking for a one- or two-sentence
assignment also failed: the retry still exceeded 600 characters. The third
planned attempt stopped after 11.566 seconds, with no worker. Its report is
at `/tmp/opencode/workboard-brief-check.3AZsib/run/report.json`.

A concrete short example also failed. Qwen4 again exceeded the task limit on
retry and stopped after 10.339 seconds without starting a worker. See
`/tmp/opencode/workboard-example-check.aMFgIp/run/report.json`. These were
separate calibration attempts, not independent repeats of a fixed route.
The parser diagnostics now explain the failure, but prompt changes alone did
not qualify the planned route.

### Overview-only planner input

Giving the planner the public overview and keeping the full spec in the
worker's checkout produced a valid plan on the first turn. The planner took
6.845 seconds, the worker took 81.146 seconds, and total execution took
88.041 seconds. The build passed delivery, HTTP/concurrency, and invalid-write
rollback (3/5). It accepted a dependency cycle, and after rejecting an invalid
import it exported an empty dependency list where the prior snapshot required
`['retired']`. No full build verified.

This establishes that the overview-only route delegated successfully once.
It does not establish a timing or quality advantage over the earlier direct
runs: the config changed during calibration and none of the builds verified.
The report is at `/tmp/opencode/workboard-overview-check.EGTVth/run/report.json`.
