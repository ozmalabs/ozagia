# OzmaSpan causal path accounting

`ozagia.core.ozmaspan_path.analyze(walk, intervals)` requires a finalized, complete
`Traversal` of observed, completed, forward execution events. The caller supplies
one exact dictionary per event in a list, in any order:

```python
{'key': identity(event), 'start_ns': 2, 'end_ns': 10, 'kind': 'gpu'}
```

Use a single monotonic clock and positive half-open durations with unsigned
64-bit integer endpoints. Kinds are `cpu`, `io`, `gpu`, `lock`, `network`,
`scheduler`, `dependency`, `backoff`, `presentation`, and `other`. Invalid input
raises `ValueError`, including a predecessor finishing after a successor starts.
The caller establishes clock compatibility and evidence provenance. Event
timestamps and display order establish no additional edges.

`path` lists identities along the causal chain with the greatest summed
duration (`accounted_ns`). `by_kind` aggregates only that chain. If several
chains tie, `ambiguous` is true and the lexicographically first chain is shown.
`elapsed_ns` spans the earliest start to latest end across all intervals.
`gap_ns` is elapsed minus accounted; it can include concurrent or disconnected
work and does not establish idle time. For example, two independent 8 ns and
6 ns branches starting together contribute 8 ns to the longest path.

Traversal validation retains the 4,096 observation and 128 predecessor limits.
After validation, reverse topological scoring takes linear time and space in
events plus predecessor links. It stores one winning successor and a tie flag
per event without enumerating paths.
