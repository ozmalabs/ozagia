# Muse Glimmer 1.5 30B vs GPT-6 Luna on reference-build tasks — 2026-12-22

Muse Glimmer 1.5 30B was added to Ozagia as a local curated model profile and
through `~/.config/ozagia/config.toml` (`[models.local].models =
["muse-glimmer/glimmer"]`). Model metadata: `family=muse`,
`variant=glimmer-1.5-30b`, `context=65536`, `type=reasoning`,
`capabilities=tools,code,reasoning`.

## Method

Reference-build `ozagia-direct` route with `developer_tests: true` for both
candidates on the same task checkout. Local Muse Glimmer ran through
`opencode` against `http://127.0.0.1:18024/v1` (`ninfer-serve`, model id
`glimmer`, 65,536-token context, 8,192 output limit, thinking low);
GPT-6 Luna ran through `9router/gpt-6-luna`. OpenCode v2.6.0; one repeat per
task; timeout 150 s for ledger-v1 and 180 s for ballot-report-v1 /
window-report-v1, 240 s for course-enrollment-v1; default matrix seed 31.
Raw reports are under `/tmp/opencode/muse-glimmer-eval/`.

## Results

| Task | Glimmer verified | Glimmer s | Luna verified | Luna s | Luna delta |
| --- | ---: | ---: | ---: | ---: | ---: |
| ledger-v1 | yes (6/6) | 94.505 | yes (6/6) | 53.498 | −41.007 |
| course-enrollment-v1 | yes (6/6) | 159.278 | yes (6/6) | 79.388 | −79.890 |
| ballot-report-v1 | yes (6/6) | 108.235 | yes (6/6) | 64.128 | −44.107 |
| window-report-v1 | yes (5/5) | 100.682 | yes (5/5) | 57.697 | −42.985 |

Both models passed every acceptance check and the developer suite on all four
tasks (23/23 checks each). No run timed out or errored.

## Resource observations

| Task | Glimmer peak prompt tokens | Luna peak prompt tokens | Glimmer output / reasoning tokens | Luna output / reasoning tokens |
| --- | ---: | ---: | ---: | ---: |
| ledger-v1 | 14,144 | 7,761 | 6,418 / 4,365 | 2,452 / 0 |
| course-enrollment-v1 | 21,871 | 9,732 | 8,180 / 9,097 | 3,887 / 0 |
| ballot-report-v1 | 16,309 | 8,880 | 6,480 / 5,543 | 2,924 / 0 |
| window-report-v1 | 14,738 | 8,257 | 6,183 / 5,178 | 2,812 / 0 |

Muse Glimmer was 1.7–2.0× slower wall-clock on this small sample, and emitted
1.6–2.6× more output tokens because it generates reasoning content (reported
in the output budget). Luna's reported reasoning tokens were 0. Cache warmth
and order were not controlled across tasks; one run per task gives a
descriptive comparison, not a reliability estimate.

## Low reasoning-effort pilot (same day)

Glimmer requests sent through OpenCode used `thinking template default`
(server log). A direct API probe showed default ≈ medium reasoning; the server
supports `reasoning_effort` values `minimal|low|medium|high|xhigh|max`, plus
`--default-thinking-budget`, `--reasoning-loop stop|conclude` and
`--max-output-tokens`. Setting OpenCode provider model `body` to
`{"reasoning_effort":"low"}` made the server report `thinking low`.

Same four tasks, same route/timeouts, one repeat with low reasoning:

| Task | Default s | Low s | Speedup | Default out/reasoning | Low out/reasoning | Low peak prompt | Verified |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| ledger-v1 | 94.505 | 30.826 | 3.07× | 6,418 / 4,365 | 2,984 / 331 | 7,543 | 6/6 |
| course-enrollment-v1 | 159.278 | 41.229 | 3.86× | 8,180 / 9,097 | 4,263 / 344 | 9,574 | 6/6 |
| ballot-report-v1 | 108.235 | 44.567 | 2.43× | 6,480 / 5,543 | 4,385 / 571 | 10,123 | 6/6 |
| window-report-v1 | 100.682 | 36.219 | 2.78× | 6,183 / 5,178 | 3,516 / 396 | 8,284 | 5/5 |

Minimal reasoning on course-enrollment-v1 took 41.246 s and passed 6/6, with
3,975 output / 357 reasoning tokens — no material speedup over low there.
With low, all four tasks verified and were faster than GPT-6 Luna's original
runs (53.5, 79.4, 64.1 and 57.7 s respectively). Server logs show 95–96% of
default wall time was model decoding; tool/harness time was ~4 s. After low
reasoning, the remaining 3–4.4k output tokens per task are mostly code/tool
JSON generated at ~120–155 tok/s.

OpenCode config used for the pilot (temporary, not applied to the host config):
`/tmp/opencode/muse-glimmer-eval/opencode-low.json`.

## Ozagia automatic effort policy

For `muse-glimmer/glimmer`, Ozagia selects `reasoning_effort` when it starts
each OpenCode turn. Routine implementation and investigation start at `low`.
Planning, reviews, joins with multiple prerequisites, a first context handover,
and verification or reference-build repair retries use `medium`. Assignments
mentioning specific risks such as concurrency, authorization, or schema
migration, and workers recovering repeatedly, use `high`. The coordinator
uses the assignment text and execution state, excluding tool output. It cannot
adjust effort within the provider's ongoing tool loop.

Set `OZAGIA_REASONING_EFFORT=default` to leave effort to the provider, `auto`
to use the policy, or a supported effort value to pin it for comparisons.
Other model IDs and explicit model variants are untouched. Worker records
include `reasoning_decisions`; reference-build turns include `reasoning_effort`.
These are requested settings. The pilot supports the routine `low` choice;
the escalation rules are heuristics and still need repeated model trials.

## Recovering malformed reads

The scratch-usage pilot emitted a `read.read` call as `atem:function_calls`
text. For a bounded Glimmer implementation in an explicit checkout, the
coordinator can recover one complete read of an exact file on the worker's
path list. It checks for a clean stop, a session, no tool activity in that
turn, no edits, and enough remaining steps. It supplies up to 200 numbered
lines and 12,000 characters of untrusted data to the same session. The
worker record includes `recovered_reads`. This path excludes admitted and
instruction-mapped work. It never executes text-encoded writes or commands.

The native harness also normalizes structured read aliases, a single extra
JSON encoding layer, and `filePath` or `file_path` before ordinary read
dispatch. It requires an enabled read tool and unambiguous arguments.
Recovery consumes no model turn to reformat a call. Continuing the work
after reading still uses the existing model budget.
