"""Exercise synthetic OzmaSpan data with the independent SDK and a local Docker Collector."""
import argparse
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import time

from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceResponse
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceResponse
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from ozagia import ozmaspan_otel as otel
from ozagia.core.ozmaspan import Traversal, identity, validate
from ozagia.core.ozmaspan_journal import Journal
from ozagia.core.ozmaspan_resource import resource
from ozagia.native_ozmaspan import project
from ozmaspan_example import events, example

IMAGE = 'otel/opentelemetry-collector@sha256:1c7c8745b2f64fe1c4e4cd47afa77178e8efa22ecb756e788d7e0b74a316d88c'
CONFIG = '''
receivers:
  otlp:
    protocols:
      http: {endpoint: "0.0.0.0:4318"}
exporters:
  file/logs: {path: /work/logs.json}
  file/traces: {path: /work/traces.json}
service:
  pipelines:
    logs: {receivers: [otlp], exporters: [file/logs]}
    traces: {receivers: [otlp], exporters: [file/traces]}
'''


def encode(*, omit=None, hardware=None):
    lp, tp = LoggerProvider(), TracerProvider()
    logs, spans = InMemoryLogRecordExporter(), InMemorySpanExporter()
    lp.add_log_record_processor(SimpleLogRecordProcessor(logs))
    tp.add_span_processor(SimpleSpanProcessor(spans))
    try:
        logger = lp.get_logger('ozmaspan.demo')
        rows = hardware or events()
        first = rows[0]['observation'] if hardware else rows[0]
        with tp.get_tracer('ozmaspan.demo').start_as_current_span(
                'hardware.read' if hardware else 'publish', start_time=int(first['time_ns'])) as span:
            expected = [otel.emit(logger, e) for e in rows if hardware or e['id'] != omit]
            span.set_attribute('org.ozma.profile.version', rows[0]['schema'])
        return expected, {'logs': otel.logs_request(logs.get_finished_logs()),
                          'traces': otel.traces_request(spans.get_finished_spans())}
    finally:
        lp.shutdown()
        tp.shutdown()


def docker(*args):
    return subprocess.check_output(['docker', *args], text=True, timeout=30).strip()


def collect(directory, messages, binary):
    directory.mkdir()
    (directory / 'config.yaml').write_text(CONFIG)
    cid = docker('run', '--pull=never', '--user', f'{os.getuid()}:{os.getgid()}', '--detach',
                 '--cap-drop=ALL', '--read-only', '-v', f'{directory}:/work', '-p', '127.0.0.1::4318',
                 IMAGE, '--config=/work/config.yaml')
    try:
        port = int(docker('port', cid, '4318/tcp').split(':')[-1])
        for _ in range(50):
            probe = HTTPConnection('127.0.0.1', port, timeout=1)
            try:
                probe.request('GET', '/v1/logs')
                if probe.getresponse().status == 405:
                    break
            except OSError:
                pass
            finally:
                probe.close()
            time.sleep(.1)
        else:
            raise RuntimeError('Collector not ready: ' + docker('logs', cid))
        for kind, message in messages.items():
            client = HTTPConnection('127.0.0.1', port, timeout=5)
            try:
                body = message.SerializeToString() if binary else json.dumps(otel.otlp_json(message)).encode()
                media = 'application/x-protobuf' if binary else 'application/json'
                client.request('POST', '/v1/' + kind, body, {'Content-Type': media})
                response = client.getresponse()
                data = response.read(4096)
                if response.status != 200:
                    raise RuntimeError(f'Collector rejected {kind}: {response.status}')
                if binary:
                    reader = ExportLogsServiceResponse if kind == 'logs' else ExportTraceServiceResponse
                    accepted = not reader.FromString(data).partial_success.ListFields()
                else:
                    accepted = json.loads(data) in ({}, {'partialSuccess': {}})
                if not accepted:
                    raise RuntimeError(f'Collector did not fully accept {kind}: {response.status} {data!r}')
            finally:
                client.close()
        docker('stop', cid)
    finally:
        docker('rm', '-f', cid)
    records = []
    for line in (directory / 'logs.json').read_text().splitlines():
        records.extend(otel.decode_logs(json.loads(line)))
    spans = json.loads((directory / 'traces.json').read_text())['resourceSpans'][0]['scopeSpans'][0]['spans']
    first = records[0].get('observation', records[0])
    if len(spans) != 1 or any(spans[0][k] != first[v] for k, v in [('traceId', 'trace_id'), ('spanId', 'span_id')]):
        raise RuntimeError('Trace correlation lost')
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sdk', type=Path, help='trusted SDK checkout containing the draft')
    parser.add_argument('out', type=Path)
    parser.add_argument('--hardware', type=Path, help='optional authorized local counter pair')
    parser.add_argument('--gauges', type=Path, action='append', default=[], help='authorized local gauge capture')
    args = parser.parse_args()
    check = runpy.run_path(str(args.sdk / 'python/ozma_sdk/span.py'))['validate']
    gold = args.sdk / 'conformance/golden'
    for validator in (check, validate):
        for name in ('positive', 'correlated'):
            validator(json.loads((gold / f'span-v1-{name}.json').read_text()))
        for rejected in json.loads((gold / 'span-v1-negative.json').read_text()):
            try:
                validator(rejected['envelope'])
            except ValueError:
                continue
            raise RuntimeError('Accepted invalid fixture: ' + rejected['case'])
    print('Both validators agree on SDK vectors')
    for path in args.gauges:
        rows = [resource(raw) for raw in json.loads(path.read_text())]
        walk = Traversal(r['observation'] for r in rows)
        expected, requests = encode(hardware=rows)
        for binary in (False, True):
            with TemporaryDirectory() as tmp:
                received = collect(Path(tmp) / 'work', requests, binary)
                database = Path(tmp) / 'capture.db'
                journal = Journal.create(database, {'lab': 'owner'})
                for row in reversed(received):
                    check(row['observation'])
                    journal.append('lab', 'owner', row)
                restored = Journal(database).records('lab', 'owner', walk.occurrence)
                by_id = {identity(r['observation']): r for r in restored}
                if received != expected or any(by_id.get(identity(r['observation'])) != r for r in expected):
                    raise RuntimeError('Gauge changed during export or replay')
        print('Both encodings and journal replay preserved', len(rows), 'gauge observations')
    if args.hardware:
        from ozagia.core.ozmaspan_hardware import measure
        hardware = json.loads(args.hardware.read_text())
        reading = measure(*hardware, max_interval_ns=120_000_000_000)
        hardware_expected, requests = encode(hardware=hardware)
        for binary in (False, True):
            with TemporaryDirectory() as tmp:
                pair = collect(Path(tmp) / 'work', requests, binary)
            if pair != hardware_expected or measure(*pair, max_interval_ns=120_000_000_000) != reading:
                raise RuntimeError('Hardware observations changed in transit')
            for row in pair:
                check(row['observation'])
        print('Hardware rates preserved across both encodings:', reading['status'])
    expected, messages = encode()
    for binary in (False, True):
        with TemporaryDirectory() as tmp:
            rows = collect(Path(tmp) / 'work', messages, binary)
        if rows != expected:
            raise RuntimeError('Observation changed during export')
        for row in rows:
            check(row)
        print('Collector round trip:', 'protobuf' if binary else 'JSON', len(rows), 'visits')
    walk = Traversal(rows, finalized=True)
    walk.route('launch', example())
    snapshot, overlay = project(walk, 'launch', example(), source='demo', aperture='handbook',
                                scope='fixture', generation=1, revision=1)
    args.out.mkdir(mode=0o700)
    reduced, messages = encode(omit='e2')
    with TemporaryDirectory() as tmp:
        received = collect(Path(tmp) / 'work', messages, True)
    partial = Traversal(received, finalized=True)
    if received != reduced or partial.complete or partial.missing != {'demo/run1/e2'}:
        raise RuntimeError('Missing transition was not preserved as a gap')
    partial_snapshot, partial_overlay = project(partial, 'launch', example(), source='demo', aperture='handbook',
                                                scope='fixture', generation=1, revision=2, version=2)
    print('Incomplete capture: 4 visits, 1 unresolved predecessor')
    for name, value in [('snapshot', snapshot), ('overlay', overlay), ('capture', rows),
                        ('partial-snapshot', partial_snapshot), ('partial-overlay', partial_overlay)]:
        (args.out / f'{name}.json').write_text(json.dumps(value, indent=2) + '\n')


if __name__ == '__main__':
    main()
