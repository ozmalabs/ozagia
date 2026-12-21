# Ocelot proposal comparison, 2026-12-21

Nine approved OMP runs used `9router/cx/gpt-6-luna`, medium thinking, no
tools or session reuse, one attempt per cell, three concurrent processes,
and a 120 second deadline. The fixture asked for a JSON replacement map
for a target and its transitive dependents. A deterministic check required
exact IDs and replacement texts. The text condition omitted dependency
edges, leaving some examples ambiguous. Graph supplied the edges; Ocelot
also supplied bounded dependency witnesses from the original bundled profile
(`bf2713ab` digest prefix). The later checkpoint changes were not benchmarked.

| Fixture | Context | Exact | Input tokens | Output tokens | Wall seconds |
|---|---|---|---:|---:|---:|
| Software | Text | No | 5246 | 191 | 5.889 |
| Software | Graph | Yes | 5279 | 70 | 3.329 |
| Software | Ocelot | Yes | 5729 | 31 | 3.184 |
| Document | Text | No | 5249 | 159 | 4.382 |
| Document | Graph | Yes | 5282 | 69 | 3.340 |
| Document | Ocelot | Yes | 5745 | 33 | 2.229 |
| Cross-domain | Text | No | 5247 | 352 | 7.737 |
| Cross-domain | Graph | Yes | 5280 | 84 | 3.333 |
| Cross-domain | Ocelot | Yes | 5757 | 31 | 2.279 |

Graph and Ocelot tied on correctness. Witnesses increased overall token use
despite lower output counts. Provider cost fields were zero, so dollar cost
is unknown. Times include CLI startup and network service. These synthetic
proposals do not measure actual editing, project success or statistical
significance. `scripts/benchmark_ocelot_live.py` requires fresh approval for
another run, `--live`, `OZAGIA_EVAL_LIVE=1`, and an unused output directory.
