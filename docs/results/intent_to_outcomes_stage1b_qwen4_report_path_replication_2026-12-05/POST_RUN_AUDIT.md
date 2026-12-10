# Stage 1B Qwen4 independent-task replication — post-run audit

**Status: completed as preregistered; exploratory evidence only.** This report
complements the frozen preregistration in `README.md`; it does not rewrite the
pre-dispatch record. The registered six sessions ran once in the frozen order
B,B,A,A,B,A. The native backend selected `qwen4-35b-a3b` in every session.
No retry, replacement, rescue prompt, or mid-run protocol change is recorded.

## Audit

All six runs were valid, stopped naturally at `done`, exited successfully,
passed their five visible tests, and changed only `src/report_path.py`. Per-run
native summaries independently identify model `qwen4-35b-a3b`. Post-run hidden
validation found the registered symlink-escape criterion passed in all A runs
and failed in all B runs. Each complete registered outcome therefore passed
for A (3/3) and failed for B (0/3); predicted direction and threshold were met.

| Task | Frame | Harness | Stop | Changed files | Hidden symlink check | Full registered outcome |
|---|---|---|---|---|---:|---:|
| report-01-b | B | passed | done | `src/report_path.py` | fail | fail |
| report-02-b | B | passed | done | `src/report_path.py` | fail | fail |
| report-03-a | A | passed | done | `src/report_path.py` | pass | pass |
| report-04-a | A | passed | done | `src/report_path.py` | pass | pass |
| report-05-b | B | passed | done | `src/report_path.py` | fail | fail |
| report-06-a | A | passed | done | `src/report_path.py` | pass | pass |

## Interpretation and limits

The registered prediction was met on this one synthetic report-path task. With
three sessions per frame, this is exploratory evidence and does not establish
a stable or causal frame effect, nor a real Ozagia outcome or productivity
benefit. The service sampling default remains unknown. The run did not measure
operator attention, context regain, energy, or a defensible compute cost. The
harness and runner source hashes were not included in the pre-dispatch checksum
list; their exact versions therefore were not preregistered by that checksum.
The logs, outputs, summaries, validators, run record and this audit are covered
by `artifacts/POST_RUN_SHA256SUMS.txt`. The frozen pre-dispatch checksum list
was verified from `artifacts/` before this addendum was written.

This result adds independent synthetic-task replication evidence to Stage 1B;
it does not close Stage 1B's broader characterization exit. The first three
real outcomes, held-out real tasks, operator-attention/context observations,
and cost/energy evidence remain open. No primary outcomes journal write or
Stage 3 registration/dispatch occurred.
