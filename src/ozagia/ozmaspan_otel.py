"""Optional OzmaSpan projection onto ordinary OTel logs and traces."""

import base64
import hashlib
import json
from typing import Any

from .core.ozmaspan import validate
from .core.ozmaspan_hardware import FIELDS as HARDWARE_FIELDS, SCHEMA as HARDWARE_SCHEMA, sample
from .core.ozmaspan_resource import FIELDS as RESOURCE_FIELDS, SCHEMA as RESOURCE_SCHEMA, resource as gauge

HARDWARE_NAME = 'org.ozma.hardware.counter'
_HW = {k: 'org.ozma.hardware.' + k for k in HARDWARE_FIELDS - {'observation'}}
RESOURCE_NAME = 'org.ozma.resource.reading'
_GAUGE = {k: 'org.ozma.resource.' + k for k in RESOURCE_FIELDS - {'observation'}}

EVENT_NAME = "org.ozma.graph.transition"
_CHECK = "org.ozma.observation.sha256"
_PREDS = "org.ozma.observation.predecessors"
_FIELDS = {
    "schema": "org.ozma.profile.version",
    "source": "org.ozma.observation.source",
    "epoch": "org.ozma.observation.epoch",
    "id": "org.ozma.observation.id",
    "occurrence": "org.ozma.occurrence.id",
    "attempt": "org.ozma.attempt.id",
    "edge": "org.ozma.graph.edge.id",
    "direction": "org.ozma.transition.direction",
    "purpose": "org.ozma.transition.purpose",
    "phase": "org.ozma.transition.phase",
    "basis": "org.ozma.binding.basis",
    "actor": "org.ozma.actor.ref",
    "coverage": "org.ozma.observation.coverage",
}
_GRAPH = {key: f"org.ozma.graph.{key}" for key in ("owner", "id", "revision")}


def _checksum(event: dict) -> str:
    # SDK value truncation need not increment droppedAttributesCount.
    data = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(data.encode()).hexdigest()


def emit(logger: Any, event: dict) -> dict:
    """Submit one observation and return its correlated copy (no delivery guarantee)."""
    from opentelemetry import trace

    name, envelope, fields = EVENT_NAME, None, {}
    if isinstance(event, dict) and event.get('schema') == HARDWARE_SCHEMA:
        name, envelope, fields = HARDWARE_NAME, sample(event), _HW
    elif isinstance(event, dict) and event.get('schema') == RESOURCE_SCHEMA:
        name, envelope, fields = RESOURCE_NAME, gauge(event), _GAUGE
    event = envelope['observation'] if envelope else validate(event)
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        raise ValueError("OzmaSpan requires an active span context")
    ids = {
        "trace_id": trace.format_trace_id(ctx.trace_id),
        "span_id": trace.format_span_id(ctx.span_id),
    }
    if any(event.get(key, value) != value for key, value in ids.items()):
        raise ValueError("observation correlation conflicts with active span")
    correlated = validate(event | ids)
    attrs: dict[str, Any] = {name: correlated[key] for key, name in _FIELDS.items()}
    attrs.update({name: correlated["graph"][key] for key, name in _GRAPH.items()})
    attrs[_PREDS] = tuple(correlated["predecessors"])
    if envelope:
        attrs.update({field: envelope[k] for k, field in fields.items() if envelope[k] is not None})
        correlated = dict(envelope, observation=correlated)
    attrs[_CHECK] = _checksum(correlated)
    logger.emit(
        event_name=name,
        timestamp=int(event["time_ns"]),
        observed_timestamp=int(event["observed_ns"]),
        attributes=attrs,
    )
    return correlated


def logs_request(records):
    """Encode SDK ReadableLogRecords as an ExportLogsServiceRequest."""
    from opentelemetry.exporter.otlp.proto.common.log_encoder import encode_logs

    return encode_logs(records)


def traces_request(spans):
    """Encode SDK ReadableSpans as an ExportTraceServiceRequest."""
    from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans

    request = encode_spans(spans)
    for resource in request.resource_spans:
        for scope in resource.scope_spans:
            for span in scope.spans:
                if (
                    span.dropped_links_count
                    or span.dropped_events_count
                    or span.dropped_attributes_count
                    or any(link.dropped_attributes_count for link in span.links)
                ):
                    raise ValueError("dropped span data")
    return request


def otlp_json(request) -> dict:
    """Render either export request using OTLP's hex IDs and numeric enums."""
    from google.protobuf.json_format import MessageToDict

    result = MessageToDict(request, use_integers_for_enums=True)

    def convert(item):
        for key in ("traceId", "spanId", "parentSpanId"):
            if key in item:
                item[key] = base64.b64decode(item[key], validate=True).hex()

    for resource in result.get("resourceLogs", []):
        for scope in resource.get("scopeLogs", []):
            for record in scope.get("logRecords", []):
                convert(record)
    for resource in result.get("resourceSpans", []):
        for scope in resource.get("scopeSpans", []):
            for span in scope.get("spans", []):
                convert(span)
                for link in span.get("links", []):
                    convert(link)
    return result


def _items(obj, field):
    if not isinstance(obj, dict) or not isinstance(obj.get(field), list):
        raise ValueError(f"missing or malformed {field}")
    for item in obj[field]:
        if not isinstance(item, dict):
            raise ValueError(f"malformed item in {field}")
        yield item


def _intact(obj):
    if not isinstance(obj, dict):
        raise ValueError("invalid OTLP object")
    dropped = obj.get("droppedAttributesCount", 0)
    if type(dropped) is not int or dropped != 0:
        raise ValueError("dropped or invalid OTLP attributes")


def _string(value):
    if (
        not isinstance(value, dict)
        or set(value) != {"stringValue"}
        or not isinstance(value["stringValue"], str)
    ):
        raise ValueError("expected OTLP StringValue")
    return value["stringValue"]


def _decode(record: dict) -> dict:
    _intact(record)
    flags = record.get("flags", 0)
    if type(flags) is not int or not 0 <= flags <= 255:
        raise ValueError("invalid trace flags")
    if (
        set(record)
        - {
            "timeUnixNano",
            "observedTimeUnixNano",
            "traceId",
            "spanId",
            "flags",
            "attributes",
            "droppedAttributesCount",
            "eventName",
            "body",
        }
        or record.get("body", {}) != {}
    ):
        raise ValueError("unexpected log fields")
    if record.get("eventName") not in (EVENT_NAME, HARDWARE_NAME, RESOURCE_NAME):
        raise ValueError("unexpected OzmaSpan event name")
    attrs = {}
    for attr in _items(record, "attributes"):
        key = attr.get("key")
        if not isinstance(key, str) or key in attrs or set(attr) != {"key", "value"}:
            raise ValueError("invalid or duplicate attribute")
        attrs[key] = attr["value"]
    envelope = {}
    fields = {HARDWARE_NAME: _HW, RESOURCE_NAME: _GAUGE}.get(record['eventName'], {})
    for k, name in fields.items():
        envelope[k] = None if k in ('capacity_bps', 'window_ns') and name not in attrs else _string(attrs.pop(name, None))
    if set(attrs) != {*_FIELDS.values(), *_GRAPH.values(), _PREDS, _CHECK}:
        raise ValueError("unexpected or missing observation attributes")
    preds = attrs[_PREDS]
    if not isinstance(preds, dict) or set(preds) != {"arrayValue"}:
        raise ValueError("expected predecessor array")
    array = preds["arrayValue"]
    if not isinstance(array, dict) or set(array) - {"values"}:
        raise ValueError("invalid predecessor array")
    if isinstance(array.get("values"), list) and len(array["values"]) > 128:
        raise ValueError("too many predecessors")
    event = validate(
        {
            **{key: _string(attrs[name]) for key, name in _FIELDS.items()},
            "graph": {key: _string(attrs[name]) for key, name in _GRAPH.items()},
            "predecessors": [_string(v) for v in _items(array, "values")] if array else [],
            "time_ns": record.get("timeUnixNano"),
            "observed_ns": record.get("observedTimeUnixNano"),
            "trace_id": record.get("traceId"),
            "span_id": record.get("spanId"),
        }
    )
    if envelope:
        reader = sample if record['eventName'] == HARDWARE_NAME else gauge
        event = reader(dict(envelope, observation=event))
    if _string(attrs[_CHECK]) != _checksum(event):
        raise ValueError("observation changed or truncated")
    return event


def decode_logs(payload: dict) -> list[dict]:
    """Decode a dedicated OzmaSpan OTLP JSON batch, preserving wire order and retries."""
    events = []
    for resource in _items(payload, "resourceLogs"):
        _intact(resource.get("resource", {}))
        for scope in _items(resource, "scopeLogs"):
            _intact(scope.get("scope", {}))
            for record in _items(scope, "logRecords"):
                if len(events) >= 4096:
                    raise ValueError("observation limit exceeded")
                events.append(_decode(record))
    if not events:
        raise ValueError("empty OzmaSpan batch")
    return events


def decode_protobuf(data: bytes) -> list[dict]:
    """Decode serialized ExportLogsServiceRequest bytes under the same profile."""
    from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest

    return decode_logs(otlp_json(ExportLogsServiceRequest.FromString(data)))
