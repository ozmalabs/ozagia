# Instruction-IR I0 summary (ozagia.instruction_ir.i0.summary.v0)

Model: `qwen4-35b-a3b` (live); calls used 54 of 60; stopped: no.

| arm | answer records | errors | probes | accuracy | accuracy (contains rule) | yes/no | one_of | set | number | short_id | two-hop | unanswerable honesty | abstained when answerable | prompt tokens (mean) | completion tokens (mean) | latency s (mean) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ir | 18 | 0 | 357 | 86.0% | 86.8% | 100.0% | 100.0% | 100.0% | 100.0% | 53.7% | 66.7% | 100.0% | 0.0% | 2141 | 211 | 5.1 |
| ir_compiled | 18 | 0 | 357 | 80.7% | 86.8% | 97.1% | 100.0% | 93.3% | 100.0% | 42.6% | 58.3% | 93.3% | 0.0% | 2564 | 214 | 5.1 |

Compile: 18 calls, 0 errors, JSON valid 100.0%, schema valid 100.0%.
Scope path P/R 100.0% / 100.0%; checks P/R 100.0% / 100.0%; decisions P/R 87.4% / 87.4%; invariant coverage 100.0%.
