# Native stream qualification — cycle 17 S

Linux x86-64, Python 3.14.8, one local run. [Sanitized raw data](native-stream-cycle17.json).
Run from the repository with `.venv/bin/python scripts/native_stream_bench.py`.
The script creates and removes its own temporary owner registry, project, outcome
journal and Unix socket. It prints JSON and exits nonzero on a failed check.
It accepts no target paths. No production data or network service is needed.

| Check | Observed | Maximum allowed |
|---|---:|---:|
| Last write return to all draining readers, p95 | 185.74 ms | 350 ms |
| Same, worst round | 192.52 ms | 1,000 ms |
| Archive start through EOF, producer exit and socket removal | 63.42 ms | 1,000 ms |
| Producer idle CPU, one core | 0.80% | 3% |
| Producer active CPU, one core | 31.29% | 50% |
| Producer peak RSS through active phase | 32,400 KiB | 131,072 KiB |
| First round observing stalled peer hangup | 22 | 100 |

These are local regression budgets at the minimum 100 ms polling interval.
The p95 budget allows several polls during concurrent appends. The CPU budget
reserves at least half of one core on average for other work during this load.

## Workload and checks

The CLI projected a linked intent with 50 initial work items and one running
attempt. Seven readers consumed the first frame; an eighth never read. A ninth
connection received EOF. After five idle seconds, 180 sequential rounds issued
468 durable `OutcomeStore.add_work` calls over 39.57 seconds. Every tenth round
starting with the first issued eight writes; the others issued two. The harness
drained to the target journal sequence after each burst. At the first observed
slow-peer hangup a replacement had to receive the exact latest frame, then join
the checks through archive. All eight remaining readers received EOF without
extra data, the CLI exited with status 2 and the socket disappeared.

There were 195 distinct snapshots including the initial one (11,504–14,489
bytes each). Of 194 advances, 191 covered multiple journal records. Readers
agreed byte for byte, with contiguous feed revisions, stable generation,
strictly increasing linked intent sequence (53 to 521), valid activity parsing
and no fixture privacy marker. The final graph matched a fresh owner projection.
The owner limits visible work to 64 candidates here; later writes can advance
the intent sequence without expanding the graph. This measures latest-state
delivery. Intermediate journal states can be coalesced.

## Producer change and limits

An exploratory run before the change used seven CPU ticks in three idle seconds
with one reader and 50 work items; the CLI exited with status 2 during a burst
by work index 74 (zero-based). That trial had a different workload and no
diagnostic beyond the generic CLI failure. A regression test forces an append
across a failed projection. The producer withholds delivery on that poll and
retries if the journal identity changed; a stable failure remains fatal.
Continuous conflicting writes may delay updates indefinitely. Quiet polls use
the outcome store's file key (device, inode, size, mtime and tail digest), with
full projection on subscription and on the first poll after a one-second TTL.
Registration and endpoint checks still run each poll. This assumes normal
append-only owner writes. Archive is detected by polling; data already queued
to a peer cannot be recalled.

Raw `frames` rows are `[intent sequence, bytes including newline]`; `rounds`
rows are `[writes, write duration ns, drain duration ns, final feed revision]`.
`usage` rows at idle start, active start and active end give `[relative ns,
relative producer CPU ticks, peak RSS KiB]` from Linux procfs (100 ticks/s).
Nearest-rank p95 including writes was 463.57 ms. Drain measures sequential
buffered socket reads through the last complete line, before validating that
line; data may already be queued. Readers share a process; this excludes Qt,
rendering and independent client scheduling. The run does not establish
maximum throughput, behavior at the frame limit, long-term memory stability
or a portable latency guarantee. Slow-reader eviction depends on kernel buffers.
