# Part A, constrained Exercism runs

| arm | runs | tests passed | scope ok | ran tests | all constraints | mean constraint share | steps | tool calls | tokens in | tokens out | wall s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| prose | 10 | 9 | 10 | 9 | 9 | 96.7% | 18.5 | 18.6 | 664180.8 | 12727.8 | 96.57480000000001 |
| prose_requirements | 10 | 10 | 10 | 10 | 10 | 100.0% | 16.9 | 17.0 | 322311.8 | 2724.2 | 28.9018 |
| ir_compiled | 10 | 9 | 10 | 10 | 10 | 100.0% | 21.9 | 22.0 | 1136835.9 | 7411.2 | 69.7302 |

Paired over tasks, cluster bootstrap (10,000 resamples, 95%), points in percentage points:

- prose_requirements minus prose (10 tasks): tests +10.0 [+0.0, +30.0]; scope +0.0 [+0.0, +0.0]; all constraints +10.0 [+0.0, +30.0]; constraint share +3.3 [+0.0, +10.0]
- ir_compiled minus prose_requirements (10 tasks): tests -10.0 [-30.0, +0.0]; scope +0.0 [+0.0, +0.0]; all constraints +0.0 [+0.0, +0.0]; constraint share +0.0 [+0.0, +0.0]
- ir_compiled minus prose (10 tasks): tests +0.0 [-30.0, +30.0]; scope +0.0 [+0.0, +0.0]; all constraints +10.0 [+0.0, +30.0]; constraint share +3.3 [+0.0, +10.0]

Stopped: no. Skipped: 0.
