# OzmaSpan OTLP transport experiment

The local test used `opentelemetry-api`, `opentelemetry-sdk`, `opentelemetry-proto`
and `opentelemetry-exporter-otlp-proto-common` 1.46.2 with protobuf 7.37.1.
Run `.venv/bin/python -m pytest -q tests/test_ozmaspan_otel.py`. The tests skip
when the optional packages are absent. The adapter imports OTel lazily and
does not configure global providers or add core dependencies.

## API

Use a dedicated SDK logger and the application's tracer. Supply actual upstream
`SpanContext` values for fan-in. The caller owns operation boundaries and links.

```python
from opentelemetry.trace import Link
from ozagia.ozmaspan_otel import emit

with tracer.start_as_current_span("join", links=[Link(c) for c in inputs]):
    correlated = emit(logger, event)
```

`emit` validates the observation, requires valid current context and rejects a
supplied trace/span pair that disagrees. It returns a validated copy with the
pair attached. Keep source, epoch and observation ID stable across retries;
retransmit the original record if the active span has changed. Graph predecessor
references remain explicit even when no corresponding link exists.

* `logs_request(records)` and `traces_request(spans)` take SDK readable records
  and finished spans respectively, returning official OTLP export requests.
  Use `.SerializeToString()` for binary or `otlp_json(request)` for a JSON dict.
  The trace helper rejects reported span attribute, link, event and link-attribute drops.
* `decode_logs(payload)` takes a dedicated OTLP JSON logs request dict;
  `decode_protobuf(data)` takes binary logs request bytes. Both return validated
  event dicts in wire order, preserving retransmissions for core reconciliation.
  An empty batch, over 4096 observations, unrelated log, malformed observation,
  reported attribute loss or checksum mismatch fails the batch. Separate mixed
  streams before decoding. Bound request bytes and authorize sources upstream.

## Wire checks and limits

Each `org.ozma.graph.transition` LogRecord carries native timestamps, flags and
trace/span IDs. OTLP JSON uses decimal nanosecond strings, lowercase hex IDs and
numeric enums. Graph pins and observation fields are `org.ozma.*` string
attributes, with `org.ozma.observation.predecessors` a string array. The draft
`org.ozma.observation.sha256` attribute covers the validated correlated dict
serialized with Python `json.dumps(sort_keys=True, separators=(",", ":"),
ensure_ascii=True)` and UTF-8 encoding. This catches silent SDK value truncation
even when the shortened identifier still validates. It provides no authentication.

Six local tests passed. Independent protobuf parsing verified two producer links
across traces, the join's ordinary parent, matching log context, exact times,
graph revision and predecessor identities. Converting only JSON IDs back to
protobuf base64 and parsing with `ParseDict` reproduced both binary messages.
One span carried 256 separate log observations. The tests also rejected a
129-link batch under the SDK default limit, attribute count and length loss,
context substitution and malformed records.

The run used in-memory exporters. A successful `emit` cannot establish delivery:
disabled logging, missing whole records, sampling and collector partial success
require independent reconciliation. No collector, network or backend was tested.
