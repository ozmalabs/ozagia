# OzmaSpan Linux block counters

From an installed checkout, choose one kernel block name and pin the observation to a graph revision and edge. Example local labels:

```sh
python -m ozagia.native_storage --block nvme0n1 --device host --pool local \
  --owner local --graph storage --revision r1 --edge reads --flow read \
  --interval-ms 1000 --diagnostics
```

Use `--flow write --edge writes` for a separate write window. Both modes only read sysfs. The sampler issues no workload, opens no device node and performs no discovery. `--capture PATH` optionally creates a new private file (0600 subject to umask) containing two linked `org.ozma.span.hardware/1` samples. Choose a trusted directory; the records include local identifiers. The summary and optional diagnostics go to stdout. Captures replay through `measure` without the diagnostics.

## Accounting and validity

- `/sys/class/block/<block>/stat` reports sectors in **512-byte units**, including on 4 KiB devices. Read sectors (field 3) map to host receive and write sectors (field 7) to host transmit. Discards, flushes and merged operations add no bytes. Choose one boundary; summing partitions, mapped devices and underlying disks can count the same traffic repeatedly. Graph labels convey no process or request attribution. Capacity and utilization remain unknown.
- Each stat read is bracketed by checks of major:minor, positive `diskseq` and directory inode. Missing identity, changes during a read, invalid counters, unsupported layouts and byte totals exceeding uint64 fail closed. Across reads, changed identity or decreasing directional completions invalidate the epoch. Falling byte totals produce unknown through the hardware contract. Counters that reset and catch up between samples can escape detection.
- The interval is 10–60000 ms. Rates use monotonic read midpoints and half-read uncertainty rounded up. Overlapping windows or elapsed time plus uncertainty above twice the requested interval produce unknown. Unknown results omit diagnostics.
- `--diagnostics` reports directional completions per second and `await_ms` (delta of directional request milliseconds divided by completions, including queue and service time). Linux does not isolate queue-only latency here. `device_avg_queue_depth` uses weighted I/O milliseconds divided by elapsed milliseconds across the device; `device_in_flight` is the final gauge. Timing counter decreases suppress the affected estimate, preserving byte accounting. No completions means null latency. Sampling and kernel accounting granularity limit precision.

## Passive validation

Two separate 1000 ms observations of `nvme0n1` (259:0, diskseq 9), with diagnostics and no capture file or generated test traffic:

| Flow | Elapsed ns | Bytes | bit/s | IOPS | await ms | Device average queue depth |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Read | 1000433072 | 4227072 | 33801937 | 463.80 | 0.235 | 0.112 |
| Write | 1000467571 | 147456 | 1179097 | 35.98 | 0.028 | 0.010 |

These are ambient activity snapshots. They provide no benchmark of device limits. Synthetic sysfs fixtures and a controlled clock exercise byte scaling, graph binding, private capture replay, generation changes, resets, idle windows and malformed input:

```sh
python -m pytest -q tests/test_ozmaspan_storage.py tests/test_ozmaspan_hardware.py
```
