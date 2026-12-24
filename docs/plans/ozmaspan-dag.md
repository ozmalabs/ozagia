# OzmaSpan implementation DAG

[Requirements and prior art](2026-12-25_ozmaspan_research.md) · Experimental scope, no production collection. Edges below are work dependencies. The observed domain graph may contain cycles.

```mermaid
flowchart LR
  R[Research] --> I[Identity and event contract]
  I --> S[SDK schema and vectors]
  I --> C[Validation and causal assembly]
  I --> T[OTel bridge]
  I --> V[Studio overlay]
  C --> J[Journey and objective checks]
  C --> P[Scoped projection]
  C --> N[Native inspection]
  S --> X[Interoperability]
  T --> X
  V --> X
  J --> X
  P --> X
  N --> X
  X --> Q[Independent qualification]
  S --> H[Hardware counters and clock bounds]
  T --> H
  H --> Q
  C --> D[Durable scoped replay]
  D --> Q
  V --> L[Partial and late evidence]
  P --> L
  L --> Q
  Q --> A[Deployment approval]
```

| ID | Deliverable and completion evidence |
|---|---|
| R | Inspect prior art, OTel limits, existing graph contracts and redaction boundaries. |
| I | Agree a bounded experimental observation shape, scoped IDs, predecessor semantics, phase, purpose and independent coverage. Keep graph revision distinct from aperture generation. |
| S | Candidate SDK registry entry, prose, JSON Schema, valid and invalid vectors; check existing registry tools. |
| C | Standard library validation and assembly, duplicate detection, conflicts, arbitrary arrival order, gaps, parallel branches, causal cycles and retries. |
| T | Named log events associated with standard spans. Exercise official SDK, OTLP encoding, context and failure cases. |
| V | Strict Studio sidecar, snapshot binding, authorized visit navigation and accessible highlighting without weakening v1 admission. |
| J | Bind a sequential journey by exact graph pin and role. Independently supplied starts, outcomes and completeness drive SLO evaluation. Unsupported paths cannot yield healthy evidence. |
| P | Produce a restricted Studio snapshot and overlay without exporting raw context or principal identifiers. |
| N | Inspect timed visits, predecessors and gaps through native intent Qt and terminal. |
| X | Cross-read SDK vectors and actual Python projections in Studio; test OTLP and navigation. Record exact revisions, failures and limitations. |
| H | Sample directed hardware edges, validate clock bounds and throughput, preserve hardware evidence over OTLP. |
| D | Preserve observations across interruption, concurrent writes, erasure and revocation. |
| L | Preserve explicit gaps and distinguish parallel edges across Python and Studio v2. |
| Q | Qualify independent emitters, storage and collector behavior, privacy and revocation, clock uncertainty, performance and interoperability under loss. Test real deployment-specific graphs and the [research fixtures](2026-12-25_ozmaspan_research.md). |
| A | SDK owners review names and evolution. Deployment owners approve trust, cost, retention, rollout, incident thresholds and rollback. |

R through X form the local prototype. Q and A require independent systems and named operational owners. No trace, reconstructed path or successful test is authority to dispatch an action.

## Execution record

R, I, S, C, T, V, J, P, N and X passed their local prototype checks. See [reproduction and evidence](../results/ozmaspan-interop.md). Q is partially exercised by local Collector and browser tests; A remains closed. The experimental profile covers point observations of directed edges. Multi-object associations, revision migration, clock uncertainty, durable recording, independent receipts and production SLO collection remain outside this draft.

Follow-up: H, D and L passed local checks. [Hardware and qualification results](../results/ozmaspan-qualification.md) and [journal guarantees](../results/ozmaspan-journal.md) extend the initial scope with local read uncertainty and durable base observations. Q still requires independent deployment tests; A requires operational approval.

## Qualification evidence and release boundary

| Gate | Local evidence | Independent evidence still required |
|---|---|---|
| Device producers | [Network, CPU, GPU, NVMe and PCIe](../results/ozmaspan-qualification.md); [dedicated process](../results/ozmaspan-workload.md) | Memory-controller transfer counters, device-specific accounting, shared workload attribution |
| Timing | `core.ozmaspan_clock.latency` applies externally supplied reference offsets, calibration expiry, drift and uncertainty to explicitly linked observations. [Frame timing tests](../results/ozmaspan-media.md) cover synthetic gaps and deadlines. | Calibrated independent clocks, physical media delivery and synchronization receipts |
| Resilience | [Four-process journal load, interruption and restart](../results/ozmaspan-journal.md); two OTLP encodings | Multi-host failover, sustained workload and storage budgets, independently managed collectors |
| Access and release | Local revocation, restricted fixtures and explicit opt-in sensors | Deployment identity, disclosure audit, retention, incident response, named owner approval |

No operational enrollment follows from local results. If a calibration is absent, expired or tied to another producer epoch, the latency evaluator returns unknown. The local host did not expose memory-controller transfer events in `/sys/bus/event_source/devices`; available memory and GPU activity cannot substitute for bandwidth.
