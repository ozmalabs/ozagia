# Why is my computer slow? — performance inquiry DAG

[Local inquiry results](../results/performance-inquiry.md) cover the example and [comparison logic](../../src/ozagia/core/performance_inquiry.py). An example can explain the interface. A diagnosis needs authorized observations from the affected operation and comparable runs. Missing attribution stays unknown.

This is a read-only inquiry over an authorized, bounded set of observations. An operation may belong to a human, service, device or agent. The explanation must name the affected intent, comparison, observed waits, candidate changes, uncertainty and the next useful measurement. An agent can consume the same answer as the native UI.

```mermaid
flowchart TD
  S[OzmaSpan] --> W[Wait and pressure evidence]
  S --> B[Comparable history]
  S --> A[Process attribution]
  W --> C[Critical path]
  A --> C
  C --> R[Latency comparison]
  B --> R
  R --> H[Candidate explanations]
  D[Historical pins and Delta references] --> H
  H --> I[Structured inquiry]
  I --> N[Native intent and JSON]
  I --> V[Studio evidence]
  H --> P[Counterfactual estimate]
  P --> T[Opt-in isolated intervention]
  T --> E[Restoration and outcome check]
  N --> Q[Qualification]
  V --> Q
  E --> Q
```

| Gate | Acceptance condition |
|---|---|
| S/A/W | Use existing graph pins and dedicated process evidence. Sample host PSI only on request. Pressure is context; never ascribe it to an operation by proximity. |
| B/D | Match actor, operation, environment, workload and journey revision. Compare earlier distinct occurrences. Surface changed artifact or configuration pins and owner-supplied change references. |
| C/R | Count parallel work once. Show elapsed, accounted and unexplained time. Reject impossible causal intervals. Preserve ambiguous critical paths. Compare with an explicit target or a median and declared tolerance. |
| H/I | Rank increased critical-path categories. Distinguish observations, hypotheses and unknowns. Missing evidence cannot establish health. |
| N/V | Support a natural question, structured results, native exploration to individual visits and an owner-filtered Studio sidecar. No implicit telemetry, model request or external read. |
| P/T/E | Recompute the observed schedule under an explicit hypothetical change. Bound live experimentation to the owned fixture. Restore the original state even on failure. Keep results separate from the user's workload. |
| Q | Reproduce positive, negative, incomplete and ambiguous cases, plus collector-independent local checks. No automatic remediation, host-wide causal inference or production activation. |

Inputs: [OzmaSpan DAG](ozmaspan-dag.md), [process evidence](../results/ozmaspan-workload.md), [Linux PSI](https://docs.kernel.org/accounting/psi.html), [USE method](https://www.brendangregg.com/usemethod.html) and [causal monitoring research](2026-12-25_ozmaspan_research.md). A subsequent investigation can explicitly adopt a verified trial as new history. It cannot mutate the history used by this inquiry.

All gates above were exercised locally. [Execution evidence, assumptions and reproduction](../results/performance-inquiry.md). The Delta host adapter reads two exact historical points only with the caller's authority. The CLI accepts supplied references as declarations. The scenario estimate and the reversible lock experiment are separate: only the fixture's own lock can be changed.
