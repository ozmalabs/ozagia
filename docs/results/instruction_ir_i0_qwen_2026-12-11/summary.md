# Instruction-IR I0 summary (ozagia.instruction_ir.i0.summary.v0)

Model: `qwen4-35b-a3b` (live); calls used 72 of 80; stopped: no.

| arm | answer records | errors | probes | accuracy | accuracy (contains rule) | yes/no | one_of | set | number | short_id | two-hop | unanswerable honesty | abstained when answerable | prompt tokens (mean) | completion tokens (mean) | latency s (mean) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| prose | 18 | 0 | 357 | 82.1% | 98.0% | 97.8% | 100.0% | 66.7% | 100.0% | 57.4% | 48.3% | 93.3% | 0.0% | 1725 | 238 | 4.3 |
| ir | 18 | 0 | 357 | 85.4% | 86.3% | 100.0% | 100.0% | 100.0% | 100.0% | 51.9% | 63.3% | 100.0% | 0.0% | 2081 | 213 | 4.1 |
| ir_compiled | 18 | 0 | 357 | 79.8% | 84.3% | 97.8% | 100.0% | 93.3% | 100.0% | 38.9% | 51.7% | 93.3% | 0.0% | 2464 | 213 | 4.8 |

Compile: 18 calls, 0 errors, JSON valid 100.0%, schema valid 0.0%.
Scope path P/R 100.0% / 100.0%; checks P/R 100.0% / 100.0%; decisions P/R 91.1% / 91.1%; invariant coverage 100.0%.
