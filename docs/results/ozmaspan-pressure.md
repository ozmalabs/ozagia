# Ozmaspan: Linux pressure stall information (PSI)

Call `ozagia.native_pressure.capture(interval_ms=1000)` explicitly to measure
system-wide stalls. The sampler reads only `/proc/pressure/{cpu,memory,io}`
in binary read-only mode, twice at most per file, with a 4096-byte limit and
one extra byte to detect overflow. It never enumerates processes, writes
triggers, runs a background collector or exports results.

`some` counts time when at least one task stalled on a resource. `full`
counts time when all non-idle tasks stalled on it. Linux defines system-wide
CPU `full` as a compatibility zero, so the sampler omits it. Missing or
unreadable files and kinds absent from either read yield no corresponding
rows. An empty list means no paired evidence. A measured zero is retained.

The requested sleep is an integer from 10 through 60,000 ms. Each row uses
the difference in cumulative `total` counters and the elapsed monotonic time
between that file's read midpoints, in microseconds. Files are read sequentially;
their windows can differ. Oversized samples, malformed recognized counters,
counter decreases, nonpositive elapsed time, stalls exceeding elapsed time or
`full` deltas above `some` raise `ValueError` for the capture. Short windows
can be sensitive to kernel accounting and read timing. A reset followed by
enough new stalls to mask the decrease cannot be detected from two samples.
These measurements cannot attribute a stall to a process, device or graph edge.

## Local check

`.venv/bin/python -c 'from ozagia.native_pressure import capture; print(capture())'`
returned the following on one Linux host with the default interval:

| resource | kind | stall_us | elapsed_us |
|---|---|---:|---:|
| cpu | some | 23381 | 1000233 |
| memory | some | 0 | 1000231 |
| memory | full | 0 | 1000231 |
| io | some | 398545 | 1000240 |
| io | full | 312590 | 1000240 |

`.venv/bin/python -m pytest -q tests/test_native_pressure.py` passed 19 tests.
`.venv/bin/ruff check src/ozagia/native_pressure.py tests/test_native_pressure.py`
passed. Missing files, resets and invalid samples were tested with fixtures;
the live check covered one window without a controlled workload.
