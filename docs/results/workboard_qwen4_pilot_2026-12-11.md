# Workboard v1: first local Qwen4 pilot

One run per route, using `llama-cpp/qwen4-35b-a3b` and OpenCode 2.4.6.
Each route started from fixture commit `5c53b7a7a75a01f6f46a3b5baf7a759209dddef6`,
with a 180-second cap and run order Qwen4 direct, planned, then direct OpenCode
(seed 31). Cache state was uncontrolled. Times below exclude acceptance.

| Route | Execution | Acceptance | Observed failure |
| --- | ---: | ---: | --- |
| Ozagia direct | 180.167 s, timed out | 0/5 | Missing README and a syntax error in the candidate blocked CLI checks. |
| Ozagia planned | 12.278 s, stopped before delegation | 0/5 | Planner could not read `SPEC.md`. The first plan had malformed follow-up data; the retry assigned three editing workers and failed plan validation. |
| Direct OpenCode with Ozagia editing permissions | 180.115 s, timed out | 2/5 | Workflow and rejected-write rollback passed. Missing README, incorrect snapshot ordering, and an HTTP disconnect during concurrent requests blocked the remaining checks. |

No route produced a verified build. The early planning stop is not a time
saving, and one incomplete run per route cannot establish a harness effect.
The pilot does establish that three minutes was too short for these two direct
runs under the restricted editing profile. The planned route now receives
the full public spec and an explicit one-worker assignment constraint. Test
that change in a new pilot with a shared, longer time cap before using these
routes for a model comparison.

Original report and retained trajectories:
`/tmp/opencode/workboard-pilot.PebNgV/run/report.json` (local artifacts).
