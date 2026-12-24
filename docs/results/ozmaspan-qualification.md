# Hardware and traversal qualification

The [SDK hardware profile](https://github.com/ozmalabs/ozma-sdk/blob/bfe207e/spec/prose/core/span-hardware.md) records cumulative bytes crossing one oriented hardware boundary. The observed port, accounting layer, direction, device and shared pool stay bound to an exact graph edge. This works for machines without an interactive user. The Linux implementation reads two local netdev samples on explicit request. There is no packet collection or automatic upload.

```sh
ozagia-hardware --interface eth0 --device host --pool uplink --owner local --graph physical --revision fixture1 --edge ingress --flow receive --capture /tmp/hardware.json
ozagia-span /tmp/hardware.json
python scripts/ozmaspan_interop.py /path/to/ozma-sdk /tmp/hardware-test --hardware /tmp/hardware.json
```

Choose a fresh private output path and an authorized local interface. The first command takes caller-supplied graph identities; it does not discover or authenticate topology. The second opens the Qt inspector; add `--terminal` for text. The third is optional and submits the capture to the disposable local Docker Collector described in [interoperability](ozmaspan-interop.md). Use only authorized samples. Hardware evidence uses `org.ozma.hardware.counter` log events with exact decimal strings; a metric exporter can separately report cumulative bytes using [OTel system.network.io](https://opentelemetry.io/docs/specs/semconv/system/system-metrics/). Do not export unbounded event IDs as metric dimensions.

## Bandwidth interpretation

At one layer and direction, mean bit/s = 8 × change in bytes / elapsed seconds. The rate bounds use the measured duration plus or minus uncertainty from both reads. A zero delta is observed idle time. Missing evidence, a changed counter epoch, a decrease, excessive delay or overlapping time bounds give unknown. Reject mismatched observations. A configured, stable and comparable usable capacity permits a utilization fraction; a 62,500,000 byte increase over one second at 1 Gbit/s gives 50%. Never sum ingress and egress of the same transfer or independently allocate shared lanes twice.

The local [Linux counter](https://docs.kernel.org/networking/statistics.html) run observed 97,539 received bytes in 1,000,530,301 ns, or 779,898.42 bit/s. Only local read latency is bounded; driver refresh delays, undetected resets, multiple wraps and hardware time synchronization remain unqualified. Link state, carrier change count and interface index are checked. The adapter deliberately leaves capacity unknown. Neither packet delivery to a particular workload nor [available path capacity](https://www.rfc-editor.org/rfc/rfc5136.html) follows from aggregate port counters. PCIe, DMA, disk and GPU producers need their own counter definitions and hardware verification.

## Local checks

* Both live samples passed SDK JSON Schema validation with the base contract resolved offline. Collector 0.148.0 preserved both records and their exact computed rate over OTLP HTTP JSON and protobuf. The raw local capture is excluded from Git.
* TypeScript SDK tests: 91 passed. Python assembled all six machine observations from the independent TypeScript example; TypeScript read the five Python observations. SDK Python selections: 25 passed.
* [Studio v2](https://github.com/ozmalabs/ozmastudio/commit/2b5ed62) admitted four Collector observations after deliberately withholding the second event before export. One missing predecessor was marked; the five-visit v1 control remained complete. The gap discloses no missing ID. V2 identifies the exact edge by snapshot index. Parallel edges can overlap visually. Studio: 141 Node tests and Firefox and Chromium smoke checks passed; revocation uses simulated events.
* [Journal](ozmaspan-journal.md) tests cover actual process interruption, late arrival, eight concurrent writers and scoped revocation. It stores base observations only. Hardware captures require their separate protected sample files.
* Local Python 3.13 assembly benchmark: 21 runs per size, reversed chain, no I/O. At 256 observations median 2.41 ms, 20th ordered sample 2.54 ms, peak traced allocation 235,874 bytes. At 4,096 median 40.54 ms, 20th sample 43.46 ms, peak 3,906,294 bytes. Allocation measured separately using tracemalloc. These are single-host observations without deployment thresholds.

The operating owner must independently qualify capture authorization, clock accuracy, loss rates, storage policy, device coverage and budget under sustained load before relying on this evidence for admission, production SLOs or capacity reservations.
