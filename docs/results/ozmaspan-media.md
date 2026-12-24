# Synthetic frame timing at a graph edge

`ozagia.core.ozmaspan_media.measure(first, last, period_ns=20)` compares two
consecutive metadata reads. The harness in `tests/test_ozmaspan_media.py` uses
invented integer ticks and sequence numbers. It opens no devices or media files.

Each `observation` uses the existing `org.ozma.span/1` schema. The completed
observation describes a monitor read. Both reads must agree on graph owner,
ID and revision, edge, direction, actor, occurrence, attempt and stream. The
second read must name only the first as predecessor. The caller authenticates
the source, verifies graph membership and supplies consecutive reads from a
linear stream with unit sequence increments. Pair validation cannot establish
those facts independently.

The enclosing metadata supplies `stream`, `source_epoch` (change on a seek or
restart), `clock`, `sequence`, `monotonic_ns`, `uncertainty_ns`, `deadline_ns`
and `deadline_uncertainty_ns`. Numeric fields are unsigned decimal strings;
both deadline fields may be null together. Deadlines must already be expressed
in the local monotonic clock with conversion error included. The event's wall
and ingestion timestamps do not enter the calculation.

With an exact 20 ns period and ±2 ns per read, the synthetic run gives:

| Sequences | Elapsed ns | Observation | Signed jitter bounds (ns) |
| --- | ---: | --- | --- |
| 10 → 11 | 20 | adjacent | −4 to 4 |
| 11 → 14 | 67 | gap of 2 | 3 to 11 |
| 14 → 14 | 11 | duplicate sequence | unavailable |
| 14 → 15 | 15 | adjacent | −9 to −1 |

Jitter here is elapsed time minus sequence advance times the declared period,
bounded by the sum of endpoint errors. Across a gap this describes only the
endpoints. A gap counts skipped sequence positions at this monitor. Later
reordering remains possible. A duplicate requires two distinct observations.
Neither result establishes content identity, loss, delivery or presentation.

The second read is on time when its latest possible tick is at or before the
earliest deadline, late when its earliest tick exceeds the latest deadline,
and indeterminate otherwise. An absent deadline yields unknown. Source,
epoch or clock changes, incomplete coverage, sequence regression and uncertain
time ordering suppress the comparison. Invalid metadata or incompatible graph
boundaries raise `ValueError`.

Run `.venv/bin/python -m pytest -q -rs tests/test_ozmaspan_media.py tests/test_ozmaspan.py`.
Local result: 58 passed, one existing Qt-dependent test skipped. Ruff passed
for both media Python files.
