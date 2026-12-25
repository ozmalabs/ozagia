# OzmaSpan local interoperability run

[Execution DAG](../plans/ozmaspan-dag.md) · [OTLP binding](ozmaspan-otel.md) · [SDK draft c567487](https://github.com/ozmalabs/ozma-sdk/commit/c567487) · [Studio 7940ab4](https://github.com/ozmalabs/ozmastudio/commit/7940ab4)

## Reproduce

Use a development installation of Ozagia, with the optional `ozmaspan` extra for the Collector check. For the first example only the normal application dependencies are needed. Supply new output directories. Use only trusted captures and trusted checkouts: the interoperability script executes the SDK validator and runs Docker.

```sh
python scripts/ozmaspan_example.py /tmp/span-example
python -m ozagia.native_ozmaspan /tmp/span-example/capture.json --terminal
docker pull otel/opentelemetry-collector@sha256:1c7c8745b2f64fe1c4e4cd47afa77178e8efa22ecb756e788d7e0b74a316d88c
python scripts/ozmaspan_interop.py /path/to/ozma-sdk /tmp/span-wire
```

The installed `ozagia-span` command opens the same reader. Omit `--terminal` with the native Qt host configured. Open `snapshot.json` in the Studio graph application and bind `overlay.json` to it. Select the third visit: it revisits the first edge after a revision request. The owner supplied the fixture's completeness separately. Opening `capture.json` alone correctly reports unconfirmed coverage. Raw capture records contain private correlation identifiers; share only authorized projections.

## Evidence

* The independent SDK and Ozagia validators accepted both positive and rejected all six negative SDK vectors. SDK tests: 25 passed across the observation, registry and SDK graph selections.
* Python SDK 1.46.2 emitted five named logs on one ordinary span. The pinned Collector 0.148.0 received OTLP/HTTP JSON and protobuf in separate disposable containers on loopback. Each file export preserved five exact observations, including trace and span identifiers. Both were validated against the SDK. The binary success response included an empty partial-success message; the probe decodes its fields before deciding acceptance.
* Studio admitted the generated snapshot and overlay. Firefox traversed all five visits, including the repeated `n1 → n5` crossing. TypeScript build and 139 Node tests passed. The dedicated browser fixture passed in Firefox 146.0.1 and Chromium headless shell 159.0.8154.6. [Studio screenshot](../ui/preview/studio-ozmaspan.png).
* The [native Qt inspection](../ui/preview/native-ozmaspan.png) uses the shared workspace resolver. Atlas delivery also exposes a partial verification observation from its actual fixed parser test. Its timestamp is check completion, not the function entry time. Legacy receipts without observation metadata retain ordinary trace navigation.

The Studio projection requires a finalized, authorized, fully disclosable single journey and forward execution visits. It refuses ambiguous parallel edges and incomplete captures. The producer must allocate a unique snapshot identity per projection and enforce access and revocation. The sequential SLO cross-check requires independent owner records and a matching complete route. `attempt` in those owner records denotes the logical occurrence; internal retry IDs do not increase the denominator. Standalone observations cannot establish a healthy objective.

These checks cover a local synthetic pipeline, including SDK limits and malformed input tests. They do not qualify a hosted backend, collector persistence or failover, other language emitters, live multi-tenant authorization, independent accessibility trials or production accounting. The checksum detects accidental truncation only. No automatic exporter is enabled.
