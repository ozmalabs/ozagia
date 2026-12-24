"""Exercise the SDK and inspect wire messages independently of the Ozma reader."""

import base64
import json
from contextlib import nullcontext

import pytest

from ozagia import ozmaspan_otel as transport

logs = pytest.importorskip("opentelemetry.sdk.logs")
export = pytest.importorskip("opentelemetry.sdk.logs.export")
trace = pytest.importorskip("opentelemetry.trace")
sdk = pytest.importorskip("opentelemetry.sdk.trace")
span_export = pytest.importorskip("opentelemetry.sdk.trace.export")
memory = pytest.importorskip("opentelemetry.sdk.trace.export.in_memory_span_exporter")
log_pb = pytest.importorskip("opentelemetry.proto.collector.logs.v1.logs_service_pb2")
trace_pb = pytest.importorskip("opentelemetry.proto.collector.trace.v1.trace_service_pb2")
json_format = pytest.importorskip("google.protobuf.json_format")
pytest.importorskip("opentelemetry.exporter.otlp.proto.common.log_encoder")
pytest.importorskip("opentelemetry.exporter.otlp.proto.common.trace_encoder")

EVENT = dict(
    schema="org.ozma.span/1",
    source="svc",
    epoch="boot1",
    id="e1",
    occurrence="occ1",
    attempt="a1",
    graph=dict(owner="atlas", id="validate", revision="r1"),
    edge="valid",
    direction="forward",
    purpose="execution",
    phase="completed",
    basis="observed",
    actor="service",
    time_ns="1798148778644205049",
    observed_ns="1798148778644205050",
    predecessors=[],
    coverage="complete",
)


@pytest.fixture
def pipeline(request):
    limits = getattr(request, "param", {})
    lp = logs.LoggerProvider(log_record_limits=logs.LogRecordLimits(**limits))
    records = export.InMemoryLogRecordExporter()
    lp.add_log_record_processor(export.SimpleLogRecordProcessor(records))
    tp = sdk.TracerProvider()
    spans = memory.InMemorySpanExporter()
    tp.add_span_processor(span_export.SimpleSpanProcessor(spans))
    try:
        yield lp.get_logger("ozmaspan"), tp.get_tracer("operations"), records, spans
    finally:
        lp.shutdown()
        tp.shutdown()


def _parse_json(payload, message):
    # Generic protobuf JSON expects bytes as base64; OTLP uses hex only for IDs.
    def restore(value):
        if isinstance(value, list):
            return [restore(v) for v in value]
        if isinstance(value, dict):
            return {
                k: base64.b64encode(bytes.fromhex(v)).decode()
                if k in ("traceId", "spanId", "parentSpanId")
                else restore(v)
                for k, v in value.items()
            }
        return value

    return json_format.ParseDict(restore(json.loads(json.dumps(payload))), message)


@pytest.mark.parametrize('capacity', [None, '1000000000'])
def test_hardware(pipeline, capacity):
    logger, tracer, records, _ = pipeline
    row = dict(schema='org.ozma.span.hardware/1', observation=dict(EVENT, purpose='transport'),
               device='gpu', port='dma0', pool='pcie', layer='payload', flow='receive', clock='device',
               counter_epoch='boot', monotonic_ns='100', uncertainty_ns='3', bytes=str(2**64 - 1),
               capacity_bps=capacity)
    with tracer.start_as_current_span('read'):
        expected = transport.emit(logger, row)
    request = transport.logs_request(records.get_finished_logs())
    assert transport.decode_protobuf(request.SerializeToString()) == [expected]
    payload = transport.otlp_json(request)
    assert transport.decode_logs(payload) == [expected]
    attrs = payload['resourceLogs'][0]['scopeLogs'][0]['logRecords'][0]['attributes']
    next(a for a in attrs if a['key'] == 'org.ozma.hardware.bytes')['value']['stringValue'] = '1'
    with pytest.raises(ValueError, match='changed'):
        transport.decode_logs(payload)


def test_gauge_roundtrip(pipeline):
    logger, tracer, records, _ = pipeline
    row = dict(schema='org.ozma.span.resource/1', observation=dict(EVENT, purpose='observation'),
               device='gpu0', metric='power.draw', value='9.58', unit='W', window_ns=None)
    with tracer.start_as_current_span('sensors'):
        expected = transport.emit(logger, row)
    request = transport.logs_request(records.get_finished_logs())
    assert transport.decode_protobuf(request.SerializeToString()) == [expected]
    assert transport.decode_logs(transport.otlp_json(request)) == [expected]


def test_fan_in(pipeline):
    logger, tracer, records, spans = pipeline
    parents = []
    expected = []
    for index in (1, 2):
        with tracer.start_as_current_span("produce") as producer:
            parents.append(producer.get_span_context())
            expected.append(transport.emit(logger, dict(EVENT, id=f"e{index}")))
    with tracer.start_as_current_span("receive"):
        with tracer.start_as_current_span(
            "join",
            kind=trace.SpanKind.CONSUMER,
            links=[trace.Link(p, {"relation": "input"}) for p in parents],
        ) as join:
            ctx = join.get_span_context()
            event = dict(
                EVENT,
                id="e3",
                predecessors=["svc/boot1/e1", "svc/boot1/e2"],
                trace_id=f"{ctx.trace_id:032x}",
                span_id=f"{ctx.span_id:016x}",
            )
            assert transport.emit(logger, event) == event
            expected.append(event)
    assert "trace_id" not in EVENT
    logs_request = transport.logs_request(records.get_finished_logs())
    binary = logs_request.SerializeToString()
    parsed = log_pb.ExportLogsServiceRequest.FromString(binary)
    wire = parsed.resource_logs[0].scope_logs[0].log_records[-1]
    assert wire.event_name == "org.ozma.graph.transition"
    assert wire.time_unix_nano == int(EVENT["time_ns"])
    assert wire.observed_time_unix_nano == int(EVENT["observed_ns"])
    assert wire.flags & 1
    assert wire.trace_id.hex() == event["trace_id"] and wire.span_id.hex() == event["span_id"]
    attrs = {a.key: a.value for a in wire.attributes}
    assert attrs["org.ozma.graph.revision"].string_value == "r1"
    assert attrs["org.ozma.observation.id"].string_value == "e3"
    array = attrs["org.ozma.observation.predecessors"].array_value
    assert [v.string_value for v in array.values] == event["predecessors"]
    payload = transport.otlp_json(logs_request)
    assert _parse_json(payload, log_pb.ExportLogsServiceRequest()) == parsed
    assert transport.decode_logs(json.loads(json.dumps(payload))) == expected
    assert transport.decode_protobuf(binary) == expected

    request = transport.traces_request(spans.get_finished_spans())
    traces = trace_pb.ExportTraceServiceRequest.FromString(request.SerializeToString())
    join, receive = traces.resource_spans[0].scope_spans[0].spans[-2:]
    assert join.name == "join" and not join.events and join.parent_span_id == receive.span_id
    assert (join.trace_id, join.span_id) == (wire.trace_id, wire.span_id)
    assert [(link.trace_id.hex(), link.span_id.hex()) for link in join.links] == [
        (e["trace_id"], e["span_id"]) for e in expected[:2]
    ]
    assert all(link.attributes[0].value.string_value == "input" for link in join.links)
    payload = transport.otlp_json(request)
    assert payload["resourceSpans"][0]["scopeSpans"][0]["spans"][-2]["kind"] == 5
    assert _parse_json(payload, trace_pb.ExportTraceServiceRequest()) == traces


def test_identity(pipeline):
    logger, tracer, records, _ = pipeline
    with pytest.raises(ValueError, match="active span"):
        transport.emit(logger, EVENT)
    with tracer.start_as_current_span("op"):
        for changes in (
            {"trace_id": "a" * 32, "span_id": "b" * 16},
            {"trace_id": "a" * 32},
            {"extra": "no"},
        ):
            with pytest.raises(ValueError):
                transport.emit(logger, EVENT | changes)
    assert not records.get_finished_logs()


@pytest.mark.parametrize(
    "pipeline", [{"max_attributes": 3}, {"max_attribute_length": 64}], indirect=True
)
def test_sdk_limits(pipeline, request):
    logger, tracer, records, _ = pipeline
    limits = request.node.callspec.params["pipeline"]
    warning = (
        pytest.warns(logs.LogRecordDroppedAttributesWarning)
        if "max_attributes" in limits
        else nullcontext()
    )
    with tracer.start_as_current_span("limited"), warning:
        transport.emit(logger, dict(EVENT, source="s" * 80))
    request = transport.logs_request(records.get_finished_logs())
    with pytest.raises(ValueError, match="dropped|truncated"):
        transport.decode_protobuf(request.SerializeToString())


def test_link_limit(pipeline):
    _, tracer, _, spans = pipeline
    with tracer.start_as_current_span("parent") as parent:
        links = [trace.Link(parent.get_span_context()) for _ in range(129)]
        with tracer.start_as_current_span("batch", links=links):
            pass
    with pytest.raises(ValueError, match="dropped"):
        transport.traces_request(spans.get_finished_spans())


def test_corruption(pipeline):
    logger, tracer, records, _ = pipeline
    with tracer.start_as_current_span("submit"):
        for i in range(256):
            transport.emit(logger, dict(EVENT, id=f"e{i}"))
    payload = transport.otlp_json(transport.logs_request(records.get_finished_logs()))
    assert len(transport.decode_logs(payload)) == 256
    batch = payload["resourceLogs"][0]["scopeLogs"][0]["logRecords"]
    record = batch[1]
    attrs = record["attributes"]
    for changes in [
        dict(eventName="other"),
        dict(traceId="a" * 32),
        dict(spanId="0" * 16),
        dict(timeUnixNano=123),
        dict(observedTimeUnixNano="123"),
        dict(droppedAttributesCount=1),
        dict(flags=True),
        dict(attributes=attrs[:-1]),
        dict(attributes=attrs + attrs[:1]),
        dict(attributes=[None]),
        dict(attributes=[dict(attrs[0], value={"intValue": "1"}), *attrs[1:]]),
    ]:
        batch[1] = record | changes
        with pytest.raises(ValueError):
            transport.decode_logs(payload)
