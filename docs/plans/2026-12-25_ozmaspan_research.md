# OzmaSpan: recording traversal of a revisioned graph

**Original design input.** For implemented prototype slices see the [implementation DAG](ozmaspan-dag.md), [interoperability](../results/ozmaspan-interop.md) and [qualification limits](../results/ozmaspan-qualification.md). Use the corresponding pinned SDK format for interchange. The examples in this memo predate those choices.

**Research memo and candidate requirements, 25 December 2026.** No approved schema, SDK registration, dependency change, collector, runtime instrumentation or production claim. Field spellings below are examples for review. The comparison is based on local source, specifications, vendor documentation and published research, not installed-product benchmarks.

## Recommendation

Use **OzmaSpan** for the relationship between a timed operation and the parts of one or more Ozma graphs it actually visited. Preserve the ordinary OpenTelemetry (OTel) span. Describe point-in-time traversal observations with named, correlated OTel log records. Allow a domain owner to preserve exact observations independently of the diagnostic export. Generate the Studio view from those records and the authorized, historical graph. Keep the graph definition with its owner.

The most important query is: **For this occurrence, on this revision, what was observed, what was expected, and what remains unknown?** The inverse is equally important: **For this graph edge, which operations, versions, outcomes and incidents have evidence of crossing it?**

An incident can start at a crash frame, a late cue, a rejected inference or a journey objective. The user can be a service, device, person, agent or a combination. The core should work without a user journey, without a global graph database and without a single always-open root span.

## Three different structures

| Structure | Identity and time | Valid interpretation |
|---|---|---|
| Domain graph | Owner, scope, graph/profile ID, immutable revision, node and edge IDs | What a definition permits, declares or describes. May contain cycles, parallel edges and distinct types of relationships. |
| Traversal occurrences | Logical occurrence, attempt, individual observation IDs and explicit predecessor relations | What particular visits, transitions or decisions happened. Repeated visits are distinct. Causal precedence is a partial order and cannot cycle. |
| Telemetry | Resource, instrumentation scope, trace/span context, links, logs and metrics | Which timed operations and observations were captured. Sampling, outages, redaction and version mismatch can remove information. |

There is a many-to-many mapping. An HTTP span can cover three state transitions. One transition can involve a producer, a queue and two consumers in different traces. A batch can serve many journeys. A long-running occurrence can cross process restarts. A Studio investigation is itself a traversal of a graph; label it as inspection, never as production execution of the path inspected.

**Example:** An agent submits work twice after a timeout. The service applied the first request once. The second request retrieved the receipt. A device then confirmed the effect. Two client spans, one applied effect, one receipt lookup and one confirmation may belong to a single logical occurrence. Counting HTTP successes, counting attempts and counting achieved outcomes yield different answers. The timeout remains observed even when the journey succeeds. Without the device observation, fulfillment might remain unknown.

## Standards and format choices

### What OTel already solves

* [Trace API](https://opentelemetry.io/docs/specs/otel/trace/api/), [trace model](https://opentelemetry.io/docs/specs/otel/trace/data-model/) and [messaging conventions](https://opentelemetry.io/docs/specs/semconv/messaging/messaging-spans/): one primary parent, additional typed links to span contexts in the same or other traces. Keep RPC, messaging and internal kinds. Use links for actual batch, handoff and fan-in relationships when contexts exist. An arbitrary graph edge has no span context of its own. Do not manufacture a parent or reinterpret a requirement reference as a causal link.
* [March 2026 OTel deprecation direction](https://opentelemetry.io/blog/2026/deprecating-span-events/) and [OTEP 4430](https://github.com/open-telemetry/opentelemetry-specification/blob/main/oteps/4430-span-event-api-deprecation-plan.md) change the default design: new instrumentation should emit named log events correlated with the active span. Existing span events remain valid data. The API transition is staged. Support old span events at ingestion, identify dual emission by observation ID, and never count two copies twice. Do not assume every backend joins signals automatically.
* [Logs data model](https://opentelemetry.io/docs/specs/otel/logs/data-model/) gives event name, source timestamp, observed timestamp and optional trace context. [Event conventions](https://opentelemetry.io/docs/specs/semconv/general/events/) separate point observations from durations. A transition that is itself a meaningful timed operation can have a span; a visit marker does not need one. Keep ordinary span names low-cardinality.
* [OTLP](https://opentelemetry.io/docs/specs/otlp/) supports traces, logs and metrics over standard transports. Use official exporters and protobuf definitions. OTLP/HTTP JSON is protobuf JSON with OTLP-specific conventions, including hexadecimal trace/span IDs, numeric enums and lower camel case fields. Preserve 64-bit nanoseconds as decimal strings in JSON. Use the [W3C Trace Context Recommendation](https://www.w3.org/TR/trace-context/) for supported transports; [Level 2](https://www.w3.org/TR/trace-context-2/) is a separate draft. Do not repurpose `tracestate` as a route, or [baggage](https://www.w3.org/TR/baggage/) as a portable database of principals, graph paths or grants.
* [SDK limits](https://opentelemetry.io/docs/specs/otel/trace/sdk/) default to 128 span events and 128 links. A single path array or one long-lived span loses information on truncation, sampling or crash. A journey in Ozagia can already contain 256 transitions. The [OTLP partial-success rules](https://opentelemetry.io/docs/specs/otlp/) also prohibit blindly retrying a partially accepted batch. Durable evidence needs an independent owner and reconciliation mechanism.
* [Metrics and exemplars](https://opentelemetry.io/docs/specs/otel/metrics/data-model/) connect aggregate distributions to selected traces. [Profiles](https://opentelemetry.io/docs/specs/otel/profiles/) can help localize hot code but remain an optional, evolving signal. A sample of a function on a stack does not prove an expected application effect.

Status at review: OTLP 1.12.0 labels traces, logs and metrics stable; Trace API stable with exceptions, the separate trace data-model page release candidate, log data model stable, general event conventions development, profiles alpha in their own specification. Pin the exact versions used for each conformance run. Avoid a dependency on experimental span types. Use [reverse-domain naming](https://opentelemetry.io/docs/specs/semconv/general/naming/) and [telemetry schemas](https://opentelemetry.io/docs/specs/otel/schemas/) for a separately versioned Ozma convention. Never overwrite the schema URL of an unrelated instrumentor.

### Alternatives considered

| Design | Advantage | Failure boundary | Recommendation |
|---|---|---|---|
| JSON walk in one span attribute | Simple demo | Opaque to queries, unbounded, incomplete until end; poor privacy and retry semantics | Avoid |
| Child span for every node | Works with trace waterfalls | Distorts real operation boundaries, omits simultaneous membership and inflates cost | Only for meaningful timed operations |
| Parent tree plus span links only | Good cross-service correlation | No representation of a graph definition, parallel edge identity or observation without a span | Use as the causal substrate |
| Span events only | Familiar existing viewers | Bounded by span lifetime, limits and sampling; API direction is changing | Read as a legacy representation |
| Ordinary spans plus correlated events and versioned graph bindings | Standard tooling, incremental observations, historical replay and independent filtering | Requires joining signals and detecting missing data | Preferred candidate |
| New tracing protocol or mandatory global graph store | More control over domain semantics | Duplicates transport, discovery, storage, sampling and identity work | No evidence yet that this is necessary |

### Complementary formats

* [OCEL 2.0](https://www.ocel-standard.org/) supports qualified event-to-object and object-to-object relations. Useful for one operation affecting several orders, devices, artifacts or sessions. Export an object-centric event log for process analysis. Keep correlation and causation separate. A single case ID or flattened event list loses shared operations.
* [W3C PROV-DM](https://www.w3.org/TR/prov-dm/) distinguishes entities, activities, agents and derivation. [OpenLineage](https://openlineage.io/docs/spec/object-model/) separates a job definition, a run and input/output datasets. Apply these distinctions to Pack generations, model inputs, candidate builds and resulting artifacts. Neither replaces a trace timeline.
* [CloudEvents](https://github.com/cloudevents/spec/blob/main/cloudevents/spec.md) provides source plus ID deduplication for events on a bus. Retain those identities across adapters. A CloudEvent ID is different from an operation's idempotency key. Do not require a nested CloudEvent in every log record.
* [OpenSLO](https://openslo.com/) is a possible exchange format for compatible aggregate objectives. The Ozma owner still defines attempt eligibility, expected effects and evidence completeness. Investigate translation loss before adoption.

## What products offer

| Reference | Useful behavior | Requirement for Ozma |
|---|---|---|
| [Grafana Tempo / TraceQL](https://grafana.com/docs/tempo/latest/traceql/construct-traceql-queries/) | Structural predicates on spans and span sets | Keep common filters on spans. Validate which joins require a separate occurrence index. Do not imply TraceQL alone can traverse arbitrary revisions and logs. |
| [Datadog span links](https://docs.datadoghq.com/tracing/trace_collection/span_links) | Forward and reverse navigation across asynchronous traces | Index incoming and outgoing correlations, including edges discovered after the first span ended. |
| [Honeycomb Service Map](https://docs.honeycomb.io/investigate/observe/service-map) | Derives observed calls from parent/child services and simplifies topology | Offer an aggregate view, but preserve repeated same-service visits and gateway detail in the underlying evidence. |
| [Dynatrace Business Flow](https://docs.dynatrace.com/latest/observe/business-flow/set-up-business-flow) and [business event extraction](https://docs.dynatrace.com/docs/observe/business-observability/bo-events-capturing/bo-events-capturing-logs-and-spans) | Steps, loops, bypasses, business exceptions, scoped correlation IDs and events derived from telemetry | Closest direct product analogue. Compare declared versus observed paths by exact revision. Distinguish extracted or inferred events from owner observations. |
| [Temporal history](https://docs.temporal.io/workflow-execution/event) | Durable workflow event history and recovery | Keep an authoritative operation journal where effects require it. Never replay commands from a tracing backend. |
| [Neo4j EXPLAIN / PROFILE](https://neo4j.com/docs/query-api/current/profile-query/) and [Neptune Gremlin](https://docs.aws.amazon.com/neptune/latest/userguide/gremlin-traversal-tuning.html) | Estimated versus executed plans, traverser counts and step costs | Separate graph-engine execution cost from the domain path returned. Count examined, pruned and returned items separately. An optimized engine can find a route without visiting every logical element. |
| [Celonis PQL](https://opus.bibliothek.uni-augsburg.de/opus4/frontdoor/deliver/index/docId/95909/file/95909.pdf) | Compare an event log with a prescriptive model using conformance operators | Provide an explanation of deviation with the mapping, model revision and observed log subset. Do not classify a sampled-out transition as a confirmed process violation. |
| [Perfetto tracks](https://perfetto.dev/docs/instrumentation/track-events) | Cross-thread timelines and flows | Offer synchronized graph and time views with clock-domain and uncertainty markers for device and media workloads. |
| [LangSmith](https://docs.langchain.com/langsmith/observability-concepts), [OpenInference](https://openinf.dev/spec/) and [OTel GenAI conventions](https://github.com/open-telemetry/semantic-conventions-genai/tree/main/docs) | Agent runs, trajectories, tools, workflows and model operations | Keep the agent thread separate from individual traces. Preserve tool handoffs and parallelism. Reuse the installed model conventions, with payload collection off by default. |

These features are documented, not independently measured. Domain graph navigation across intent, implementation, physical transport, effects and revision history is the proposed differentiator. No claim of market uniqueness is warranted.

## Prior work and implications

* [Pivot Tracing](https://dl.acm.org/doi/10.1145/3378933) shows the usefulness of happened-before joins across components. Preserve explicit causal context, and do not equate presence in the same trace with a specific causal dependency.
* [Partial-order process mining survey](https://link.springer.com/article/10.1007/s10115-022-01777-3) and [2025 streaming conformance research](https://doi.org/10.1016/j.is.2025.102566) address concurrency and out-of-order arrival. Evaluate against partial orders. If two valid alignments disagree about a violation, expose uncertainty. Avoid inventing a single route by timestamp sorting.
* [Hindsight, NSDI 2023](https://www.usenix.org/system/files/nsdi23-zhang-lei.pdf) explores retaining local detail and retrieving it after a symptom. Evaluate a bounded, permissioned flight recorder where feasible. Never assume missing data can be recovered after eviction, sampling or device disconnection.
* [Google SRE, Implementing SLOs](https://sre.google/workbook/implementing-slos/) grounds indicators in critical user journeys. Measure useful outcomes at the relevant boundary. Distinguish technical health, business rejection, transport receipt and target-confirmed effect.

## Local contract and implementation audit

Checkouts below are independent snapshots. A draft in one is not automatically available or compatible in another. Paths are relative to the named checkout.

| Area inspected | Existing ownership and reuse | Gap or constraint |
|---|---|---|
| Ozma SDK `fb2e773`, `docs/contract-coherence.md`, `spec/prose/core/{temporal-intent,session-plan,fulfillment-declaration}.md` | Separate occurrence, revision, request, plan, alternative, session, effect and receipt. A route change may keep an occurrence. | Preserve the original occurrence and explicit amendment. A sent frame does not establish target presentation. Never use trace identity as authority. |
| SDK `01739e4`, `docs/sdk-graph.md`, `spec/registry.json`, `spec/schemas/core/graph-workload-v1.schema.json` | Separate definitions, meaning, evidence and work. Graph workload is a restricted counts contract bound to source, aperture, scope, generation and revision. Registry also contains draft code graph, scoped access, media, network evidence, inference and translation contracts. | Workload counts are not a traversal record. No shared OzmaSpan registration found in the inspected registry. Review with SDK maintainers before claiming an ID or defining another reference type. |
| SDK transport and network evidence drafts at `fb2e773` | Directed mappings, observed vs negotiated properties, scope, freshness, coverage and unresolved evidence | A planned network route, control-plane observation and measured delivery are different. A shared link is not evidence of transit. Avoid recording every packet or sample. |
| Studio `c642f45`, `graph/src/{aperture,recording}.ts`, `aperture.md`, `foveation.md` | Owner-filtered snapshot; v1 edges allow only source, target and kind. Recording caps frames at 10,000, pins source/aperture/scope/generation and requires nondecreasing revisions. | Ozagia `trace_projection` currently adds `basis` to edges and lacks the snapshot envelope. **Direct admission would fail.** Keep the existing graph contract intact. Negotiate a separate overlay with edge identity, or develop a versioned successor. A projection with hidden facts must report limitations only where permitted. |
| Ozagia `f6710992`, `src/ozagia/core/{journeys,journey_slo,traceability}.py`, `studio_feed.py` | Revisioned directed journeys with actor on each edge; coverage for bounded contiguous edge lists; scoped typed relation traversal; explicit SLO window evaluator. | Paths are explanations, not proof of traversal. The evaluator expects one start and one finish per logical attempt with trusted, finalized inputs. Parallel joins, incomplete traces, independent assertions and revision migration need adapters. `trace_projection` hashes labels/IDs for a view; those IDs do not replace owner pins. |
| Ozagia `core/profile/ingest.py`, `integrations/ozma/_delta/delta_intent.py`, native delivery | OTLP JSON trace importer, historical Delta relations and exact Pack/test evidence refs | The importer allowlists attributes, converts ns to µs, and does not preserve links or traversal logs in its span projection. Do not make the profiler the lossless interchange path. Do not edit generated Delta bindings locally. |
| Ozma AI `33a39c8`, `backend/ozma/context/telemetry.py`, `research/ozmalib/compress/{spans,otel}.py` | Optional backend OTel/OTLP and separate research instrumentation | The lightweight tracer uses hierarchical string IDs and timestamp-like trace keys. Preserve these as local references; never substitute them for W3C IDs. Review prompt, position and metadata exposure before export. |
| Ozma controller `a982fedeb`, `controller/metrics_export.py`, `docs/routing/monitoring.md` | Monitoring documentation mentions OTLP. Exporter classes include Prometheus, StatsD and other sinks. | A working native OTLP path was not established from this source. Verify end-to-end before relying on it. Treat controller, route and endpoint observations separately. |
| OzmaOS `14be475`, `docs/fs10-workspace-graph-model.md` | Provider/tenant/library/item/revision and link-specific bindings | Preserve opaque provider validators and separate grants. A located item or search match is not permission to read. Offline boots and restarts require producer epoch boundaries. |

## Candidate information model, not a wire commitment

Use a **small set of correlated records**. A first profile should support exact graph crossings as well as partial observations. Mandatory for a *resolved crossing* does not mean mandatory on all spans.

| Record | Minimum information | Optional or separately protected detail |
|---|---|---|
| Operation | Ordinary OTel resource, scope, span context, kind, name, start/end and status. Record the convention revision where supported. | A primary binding and bounded summary for trace search. The same request can have further bindings in events. |
| Observation | Source-scoped immutable event ID, profile/version, occurrence, attempt, phase, event and observation times, provenance and coverage. Trace correlation when available. | Clock domain, monotonic reading, precision/uncertainty, source epoch and sequence, trust/evidence reference, sampling and drop hints. |
| Graph binding | Owner namespace, authorized graph reference and exact revision, element kind, node or directed edge identity, mapping basis and observation reference. | Source/target pins when not resolvable from retained definition; actor role and authorized principal reference; additional object associations. |
| Causal relation | Distinct predecessor and successor observation references, relation type, basis and source. | Message, batch membership, retry, compensation, handoff, wait or join policy. A retry relation alone is not a second effect. |
| Outcome assessment | Subject, evaluator and rule revision, evidence references, verdict, completeness and assessed time. | Expected/actual category, remaining uncertainty, timing threshold and reason. Keep the assessment separate from transport status. |

**Identity rules.** Distinguish observation ID, traversal/occurrence ID, execution attempt, OTel trace/span pair, operation ID, effect identity, graph element, graph revision, viewer aperture generation and observation sequence. Reuse domain identities where present. Never derive one from another unless a reviewed reversible mapping exists. An edge needs a stable identity even when it shares endpoints with another. References to the same graph across incompatible versions stay unresolved until a reviewed migration exists. A change of revision mid-flight should close a segment and reference both pins and the reason for the transition.

**Traversal purpose is required for interpretation.** In a graph query, distinguish a candidate the engine examined, one it pruned with a reason, a logical route it returned, and traversal of an edge in reverse for impact analysis. In control planning, distinguish offered, selected and negotiated paths. In execution, distinguish attempted, applied and externally confirmed effects. In investigation, distinguish replay from live observation. Record the direction relative to the declared edge and the traversal purpose independently of provenance. An observed reverse lookup does not imply a reverse dependency or inverse operation. Do not emit per-element records for unlimited graph expansion: publish bounded summaries with explicit omission and an authorized refinement reference.

**Compatibility levels to test separately.** A generic OTel receiver should show the ordinary operation without an Ozma plugin. A trace-only receiver may expose only a summary and must not claim full reconstruction. A correlated trace/log receiver can support per-visit search if the relevant fields survive. A graph-aware reader additionally needs an authorized revision resolver. An SLO or compliance reader also needs independently assessed completeness and authoritative evidence. Make these separate advertised capabilities. Use OTLP protobuf for normal transport, OTLP JSON for interchange tests and debugging, and an optional versioned offline bundle containing a manifest, existing graph references, observations and loss metadata. Evaluate reference-only and embedded, redacted snapshots separately. No private protobuf fields or new W3C headers are proposed.

**Provenance rules.** Separate the basis of the graph relationship from the basis of the observation-to-graph mapping. A CPU probe can directly observe a symbol while software only infers the associated requirement. A declared route, a planner considering a route, a selected route, an attempted transfer and a confirmed effect are five distinct facts. Preserve rejected choices and compensations under appropriate policy. Evidence can disagree. Retain independent claims and source versions. A missing witness does not establish that a path was skipped.

**Illustrative field mapping** for one crossing, shown as decoded values rather than a custom OTLP payload. Namespace ownership must be confirmed. Use existing semantic conventions first. Avoid adding private identifiers to generic resource attributes.

```text
Span:         POST /imports       kind=SERVER     status=UNSET
LogRecord:    EventName=org.ozma.graph.transition
              Timestamp=<source Unix ns>   ObservedTimestamp=<collector Unix ns>
              TraceId, SpanId, TraceFlags=<active context>
Attributes:   org.ozma.profile.version = "draft-1"
              org.ozma.observation.id = "obs-17"
              org.ozma.observation.source = "import-owner"
              org.ozma.occurrence.id = "occ-7"
              org.ozma.attempt.id = "try-2"
              org.ozma.graph.owner = "atlas"
              org.ozma.graph.id = "validate"
              org.ozma.graph.revision = "<exact pin>"
              org.ozma.graph.edge.id = "invalid"
              org.ozma.transition.phase = "completed"
              org.ozma.binding.basis = "observed"
              org.ozma.actor.kind = "service"
              org.ozma.observation.coverage = "partial"
```

The edge means an invalid identifier was rejected. That may be the correct outcome. The span's technical status alone says nothing about that expectation. One observed edge also says nothing about whether all preceding transitions were recorded. A separate consumer may associate this observation with a code symbol and a deployment by independently sourced bindings. Use multiple small association records when the same observation belongs to several graphs. Preserve the original observation identity, and give each emitted relation its own deduplication identity.

## Reconstruction and reliability requirements

1. **Admit** source and scope before resolving any graph. Bound input sizes, counts, nesting, branch fan-out, join wait, retained history and per-source rate. Validate required capabilities and graph pins. Do not fetch opaque references automatically. Unknown profile data can be retained under policy but cannot satisfy a mandatory check.
2. **Deduplicate** by scoped source, producer epoch where required, and event identity. Identical retransmission is one observation. Conflicting reuse creates an explicit conflict. Distinguish repeated execution, duplicate delivery and multiple independent witnesses to a single effect.
3. **Assemble** an occurrence graph. Preserve local sequence, happens-before links, sends/receives, fork/join membership and independently observed effects. Use retry and compensation links without overwriting the original. Mark orphaned and late associations. Detect causal cycles while allowing repeated visits to a cyclic domain graph. A shared ID, adjacent timestamps, network adjacency or graph reachability alone does not prove causality.
4. **Resolve** the exact graph revision, including directed edge and permitted role. Preserve unmodelled observations, rejected transitions, missing endpoints and ambiguity. Do not silently switch to the current graph. Leave unrelated concurrent events unordered. Separate graph query traversal from actual runtime behavior and synthetic replay from live observations.
5. **Assess** against an explicit policy. Use a declared expected branch, observable assertion and evaluator identity. Separate passed, failed, incomplete, stale, conflicting and inaccessible. For concurrent branches define all/any/quorum joins, deadline and cancellation rules in the owning profile. Do not enumerate all possible paths or flatten parallel execution into a sequential journey. The current Ozagia sequential evaluator must decline unsupported shapes.
6. **Project** within the viewer's aperture. Summaries need their own permission. Scope indexes and caches by project, principal, policy revision and aperture generation. Do not disclose hidden edges through counts, joins or shared correlation IDs. On revocation stop updates and invalidate the view. Distinguish observed zero, missing signal and withheld information only when that distinction is permitted.

Use local monotonic clocks for same-domain elapsed time. Preserve wall time, clock domain, uncertainty and observed time for cross-host analysis. Propagate error bounds. When latency could fall on either side of a threshold, report indeterminate. Do not treat a negative interval as zero. Media profiles additionally need frame/sample ranges, synchronization state and discontinuity references, with bounded aggregation rather than per-sample spans. Keep a history of corrections after late arrival and distinguish event time from the time knowledge changed.

### Two collection policies

**Diagnostics:** bounded and sampled, with optional incident-triggered retention. Record sampling, drop, overflow, unsupported signals and export failures. Apply redaction before export. Keep credentials, prompts, free-form logs, raw principal identifiers and private topology out by default. Opaque IDs can still enable tracking. Restrict correlation across tenants and external collectors. Allow independent retention and erasure policies.

**Objectives and receipts:** acquire an independent eligible-start count, terminal outcomes and completeness from a trusted source before trace sampling. Track missing completions, late events, duplicate reports and exclusions. One logical attempt containing internal retries contributes once. Decide explicitly which failure outcomes count as good, including expected denial. Aggregate bounded labels such as service, environment and controlled journey class. Do not label time series with occurrence, trace, principal, full revision or unbounded edge IDs. Use exemplars for diagnostic drill-down. Monitor the telemetry pipeline itself. Owner-confirmed effects must survive the loss of the diagnostic backend; trace metadata never grants authority or replaces a receipt.

## Other support required

| Owner | Decision/support needed before a compatibility claim |
|---|---|
| SDK and domain owners | Identity and edge-reference reuse, stewardship, version negotiation, profile registry, migration semantics, preservation of unknown optional fields and explicit refusal of unknown required features. |
| Instrumentation | Language capabilities for Python, Rust, TypeScript, C++ and Kotlin; clock and context propagation across tasks, worker pools, RPC, message batches, disconnected devices and restarts. Start with a capability matrix. No mandatory SDK import in Ozagia core. |
| Collector and platform | Validate traces and logs independently, bound joins and storage, document retry/drop behavior and redaction, preserve raw precision, route by tenancy, support offline spool and recovery. Verify with [Collector transforms](https://opentelemetry.io/docs/collector/transforming-telemetry/) and a pinned [Weaver](https://github.com/open-telemetry/weaver) registry where supported. |
| Graph and evidence stores | Revision retention or tombstones, occurrence and reverse indexes, explicit late corrections, separate restricted references, Pack artifact mapping and Delta source receipts. No new graph database until evaluated against existing stores. |
| Studio, Ozagia and operations | Synchronized waterfall, graph, ordered accessible list, branch counts, unresolved gaps, stale revision overlay, baseline comparison, SLO drill-down and links from crashes and reviews. Preserve selected occurrence across views. Never infer impact certainty from a graph line. |
| Governance and QA | Contract tests by language and receiver; deployment budgets for CPU, allocations, bytes, data residency, retention and operator access. Identify who may declare completeness, attest an effect, or remap a graph revision. |

## Validation before standardization

Run the same fixtures through an ordinary OTLP viewer, a trace-plus-log backend and the proposed Studio overlay. Record tool versions, missing fields, bytes, processing latency, peak memory, drop rate, query time and correctness. Compare against plain OTel and a disabled baseline. No performance budget is measured yet.

* **Atlas:** one service submits a valid and an invalid identifier. A test observes only the positive edge. Ensure no negative assertion is inferred. Distinguish a code observation from a declared behavior link.
* **Async work:** fan-out, join, batch belonging to two journeys, repeated transition, timeout after effect, receipt lookup, compensation, parallel edges and late duplicate. Reconstruct the same causal membership under different delivery orders. Count effects once without removing actual retries.
* **Physical path:** approved camera route, acknowledged setup, missing decoder proof, loss of clock lock and reroute under a new plan. Verify that the director sees only an authorized readiness result while an engineer can inspect the permitted route.
* **Version changes:** deploy a new generation mid-journey; repeat with renamed graph nodes, historical revision absent, ambiguous mapping, source restart, incompatible schemas and legacy span-event plus log-event duplication.
* **Faults:** 256 transitions, more than 128 links, truncation, sampled-out parents, logs disabled, OTLP partial success, stale grants, clock skew, offline buffering, partial outage and collector restart. Preserve incompleteness; never report a complete traversal or healthy SLO from insufficient data.
* **Interchange:** compare binary OTLP and OTLP JSON, independently decode them, confirm native trace IDs and links survive, verify that unmodified OTel tools retain useful spans. Compare OCEL export for shared objects and declared-versus-observed alignment. Distinguish unsupported backend behavior from unsupported wire semantics.

Recommendation for review: keep graph traversal semantics shared at the SDK level, with journey, transport and inference mappings maintained by their domain owners. Test an isolated two-signal projection against these fixtures before ratifying names, a storage format or any new execution dependency. Neither this memo nor the proposed profile changes production collection.
