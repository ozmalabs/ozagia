# OzmaSpan synthetic process fixture

Run once in a dedicated Linux interpreter with procfs and `memfd_create` available:

```sh
PYTHONPATH=src python3 -m ozagia.native_workload_span --run-synthetic \
  --owner local --graph fixture --revision v1 --edge overwrite
```

The command emits one JSON report on stdout. Each observation carries the supplied graph pin and edge. These labels are caller assertions; the fixture does not resolve graph membership. No command, PID, path, payload or iteration count is accepted.

The fixture overwrites the same 64 KiB of an anonymous memory file 1,024 times. The hardware sample pair represents `/proc/self/io` `wchar` at the process write boundary. Its delta counts bytes accepted by write calls, including repeated overwrites. It says nothing about disk persistence, physical bandwidth or shared device utilization. Reading procfs itself affects `rchar`, which is excluded. Short writes, unexpected deltas, invalid timing and counter windows over five seconds fail the capture.

`cpu_ns` measures process user plus system CPU time during the work. `elapsed_ns` uses the monotonic clock inside the wider I/O sampling interval. The `cpu.busy` gauge expresses CPU time as a percentage of one logical CPU over that window. If CPU exceeds elapsed time, the gauge is null; raw times remain available. The process must be single-threaded at both checks. Transient threads, signal handlers and interpreter overhead cannot be isolated by these counters. No host, network, GPU or other process measurements are assigned to this workload.

## Local qualification

One live run with the pin above returned **67,108,864 wchar bytes**, 4,849,063 ns process CPU and 4,859,217 ns elapsed (99.791036292%). The values describe one run; only the byte count is fixed.

`PYTHONPATH=src python3 -m pytest -q tests/test_ozmaspan_workload.py` passed all seven cases, including the live fixture, graph and schema validation, CLI restrictions, counter reset and extra writes. The live case skips when the Linux facilities or a single-threaded runner are unavailable.
