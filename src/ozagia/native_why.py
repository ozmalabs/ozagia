"""Explain an authorized performance capture, or sample local host pressure explicitly."""
import argparse
import json
from pathlib import Path

from .core.journeys import Journey
from .core.ozmaspan import SCHEMA, Traversal, identity
from .core.performance_inquiry import QUESTION, SCHEMA as INQUIRY, inquire, pressure, summarize
from .native_navigation import Workspace
from .native_ozmaspan import Inspector, project, unique
from .native_workspace import run_native, run_terminal


def demo():
    graph = Journey(dict(type='user_journey.v1', id='open', title='Open document', entry='start',
        actors=[dict(id='desktop', kind='service', role='Document service')],
        nodes=[dict(id=k, label=k, outcome='success' if k == 'visible' else 'step')
               for k in ('start', 'ready', 'loaded', 'visible')],
        edges=[dict(id=k, source=a, target=b, actor='desktop', action=k, expected=b)
               for k, a, b in [('acquire', 'start', 'ready'), ('read', 'ready', 'loaded'),
                                ('present', 'loaded', 'visible')]]))

    def window(i, wait):
        events, intervals, start = [], [], 0
        for edge, kind, ms in [('acquire', 'lock', wait), ('read', 'io', 40), ('present', 'presentation', 20)]:
            end = start + ms * 1000000
            now = str(i * 10**9 + end)
            event = dict(schema=SCHEMA, source='fixture', epoch=f'run{i}', id=edge, attempt='first',
                         occurrence=f'open{i}', graph=dict(owner='example', id=graph.id, revision=graph.revision),
                         edge=edge, direction='forward', purpose='execution', phase='completed', basis='observed',
                         actor='desktop', time_ns=now, observed_ns=now, coverage='complete',
                         predecessors=[identity(events[-1])] if events else [])
            intervals.append(dict(key=identity(event), kind=kind, start_ns=start, end_ns=end))
            events.append(event)
            start = end
        return dict(workload='document-small', environment='fixture', actor='desktop', at_ns=i * 10**9,
                    pins=dict(editor='r2' if i == 4 else 'r1'), finalized=True, events=events, intervals=intervals)

    return dict(schema=INQUIRY, question=QUESTION, owner='example', journey=graph.document(),
                current=window(4, 440), history=[window(1, 38), window(2, 40), window(3, 42)],
                changes=[dict(component='editor', before='r1', after='r2', delta='example-change')],
                pressure=[], target_ns=200000000, tolerance_pct=20)


def with_delta(request, changes, actor):
    """Host API: compare authorized immutable resource points in one scoped Delta ledger."""
    answer = inquire(request)
    for change in answer['changes']:
        change['refs'] = []
        if change['before'] is None or change['after'] is None:
            change['basis'] = 'unresolved'
            continue
        key = change['component']
        before, after = (changes.read(actor, key, point=change[k]) for k in ('before', 'after'))
        if before['id'] != key or after['id'] != key or before['kind'] != after['kind']:
            raise ValueError('Invalid Delta comparison')
        change.update(basis='observed-revisions', refs=[before['point'], after['point']],
                      versions=[before['version'], after['version']])
    return answer


def ms(n):
    return f'{n / 1e6:,.3f} ms'


def explain(answer):
    rows = []
    def add(label, detail, key=None):
        rows.append(dict(id=key or f'info:{len(rows)}', label=label, detail=detail))
    now = answer.get('current')
    add('Finding', summarize(answer))
    if now:
        add(f"{answer['workload']} · {ms(now['elapsed_ns'])}",
            f"Critical path {ms(now['accounted_ns'])} · unaccounted {ms(now['gap_ns'])}", 'walk')
    if 'baseline_ns' in answer:
        add(f"Earlier lower median {ms(answer['baseline_ns'])} · {answer['status']}",
            f"{answer['history_count']} comparable runs · change {ms(answer['delta_ns'])} · tolerance {answer['tolerance_pct']}%")
    if 'target_status' in answer:
        add('Latency target ' + answer['target_status'], ms(answer['target_ns']))
    for candidate in answer.get('candidates', []):
        add(f"{candidate['kind']} increased by {ms(candidate['increase_ns'])}",
            'Observed on the critical path. Inspect the operation and its dependencies.', 'path:' + candidate['kind'])
    for change in answer.get('changes', []):
        add(f"{change['component']} · {change['before']} → {change['after']}",
            'Candidate change only · ' + (', '.join(change['refs']) or 'no linked Delta'))
    for gap in answer['gaps']:
        add('Evidence gap', gap)
    for name, ppm in answer['pressure_ppm'].items():
        add(f'Host pressure · {name} · {ppm / 10000:.2f}%', 'System-wide stall time; cause and affected workload unknown')
    if answer.get('estimate'):
        estimate = answer['estimate']
        add(f"If {estimate['kind']} duration halved: {ms(estimate['predicted_ns'])}",
            'Model only · assumes the same work, dependencies and gaps')
    if 'trial' in answer:
        trial = answer['trial']
        add('Separate synthetic lock trial', 'Before / suspended / restored: ' + ' / '.join(
            ms(trial[k]) for k in ('before_ns', 'after_ns', 'restored_ns')))
    return dict(title=answer['question'] + ' · ' + answer['origin'], rows=rows, show_details=True)


class InquiryView:
    def __init__(self, answer, request):
        self.answer, self.request = answer, request
        self.child = self.focus = None

    def view(self):
        return self.child.view() if self.child else explain(self.answer)

    def open(self, key):
        if self.child:
            if key == 'return' and self.child.history:
                return self.back()
            return self.child.open(key)
        if key not in {row['id'] for row in self.view()['rows']}:
            raise ValueError('Unknown inquiry action')
        if key == 'walk' or key.startswith('path:'):
            data = self.request['current']
            self.child = Inspector(Traversal(data['events'], finalized=data['finalized']))
            self.focus = key
            if key.startswith('path:'):
                keys = {r['key'] for r in data['intervals'] if r['kind'] == key[5:]}
                selected = next(k for k in self.answer['current']['path'] if k in keys)
                self.child.open(f'visit:{self.child.positions[selected]}')
        return self.view()

    def back(self):
        if self.child:
            # Direct inspection skips the trace list, even after visiting predecessors.
            entry_depth = 0 if self.focus == 'walk' else 1
            if len(self.child.history) > entry_depth:
                return self.child.back()
            self.child = None
            return dict(self.view(), focus=self.focus)


def demo_controller() -> InquiryView:
    request = demo()
    return InquiryView(dict(inquire(request), origin='synthetic example'), request)


def presentation(controller) -> dict | None:
    if not isinstance(controller, InquiryView) or controller.answer.get('origin') != 'synthetic example':
        return None
    if controller.child and (controller.focus != 'path:lock' or len(controller.child.history) != 1):
        return None
    answer = controller.answer
    now, baseline = answer['current']['by_kind'], answer['baseline_by_kind']
    increase = answer['candidates'][0]['increase_ns']
    finding = f'Waiting for a lock took {increase / 1e6:.4g} ms longer on the critical path.'
    uncertainty = 'The cause is unverified.'
    if controller.child:
        return dict(kind='observation', title='Acquire lock', current_ns=now['lock'],
                    baseline_ns=baseline['lock'], finding=finding, uncertainty=uncertainty)
    change = answer['changes'][0]
    return dict(kind='investigation', title='Opening a document', current_ns=answer['current']['elapsed_ns'],
                baseline_ns=answer['baseline_ns'], target_ns=answer['target_ns'],
                phases=[dict(kind=k, current_ns=now[k], baseline_ns=baseline[k])
                        for k in ('lock', 'io', 'presentation')],
                finding=finding, uncertainty=uncertainty, estimate_ns=answer['estimate']['predicted_ns'],
                change=f"{change['component']} {change['before']} → {change['after']}",
                inspect='path:lock', trace='walk')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('question', nargs='?', default=QUESTION)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument('--demo', action='store_true')
    sources.add_argument('--capture', type=Path)
    sources.add_argument('--host', action='store_true')
    sources.add_argument('--measure-text', type=Path, help='read and index one selected UTF-8 file up to 4 MiB')
    parser.add_argument('--environment', help='comparable host and workload context label')
    parser.add_argument('--previous', type=Path, help='previous authorized measurement capture')
    parser.add_argument('--save', type=Path, help='new private measurement capture')
    parser.add_argument('--trial', action='store_true', help='opt in to the isolated synthetic lock trial')
    parser.add_argument('--studio', type=Path, help='new directory for an explicitly authorized graph export')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--json', action='store_true')
    modes.add_argument('--terminal', action='store_true')
    args = parser.parse_args(argv)
    if not args.measure_text and (args.environment or args.previous or args.save):
        parser.error('Measurement options require --measure-text')
    request = None
    try:
        if args.host:
            if args.studio or args.question.strip().casefold().rstrip('?') != 'why is my computer slow':
                raise ValueError('Host mode requires the computer inquiry and no graph export')
            from .native_pressure import capture
            answer = dict(schema='ozagia.performance.answer/1', question=QUESTION, origin='local host',
                          status='unknown', pressure_ppm=pressure(capture()),
                          gaps=['Select a slow operation and capture its timing and comparable history.'])
        else:
            if args.demo:
                request = demo()
            elif args.measure_text:
                from .native_open_probe import capture, save
                if not args.environment or (args.previous and not args.previous.is_file()):
                    parser.error('Supply --environment and an existing history if --previous is used')
                request = capture(args.measure_text, args.environment, args.previous)
            else:
                if not args.capture.is_file():
                    raise ValueError('Expected a regular file')
                with args.capture.open('rb') as stream:
                    data = stream.read(8 * 1024**2 + 1)
                if len(data) > 8 * 1024**2:
                    raise ValueError('Capture too large')
                request = json.loads(data.decode(), object_pairs_hook=unique)
            request['question'] = args.question
            answer = inquire(request)
            answer['origin'] = 'synthetic example' if args.demo else 'local capture'
            if args.measure_text:
                answer['origin'] = 'local text probe'
                if args.save:
                    save(request, args.save)
            if args.studio:
                from uuid import uuid4
                current = request['current']
                walk = Traversal(current['events'], finalized=current['finalized'])
                snapshot, overlay = project(walk, request['owner'], Journey(request['journey']),
                    source='inquiry', aperture=uuid4().hex, scope='local', generation=1, revision=1, version=2)
                args.studio.mkdir(mode=0o700)
                for name, value in [('snapshot', snapshot), ('overlay', overlay)]:
                    with (args.studio / (name + '.json')).open('x') as out:
                        json.dump(value, out)
        if args.trial:
            from .native_performance_trial import run
            answer['trial'] = run(authorized=True)
    except (OSError, ValueError, KeyError, TypeError, IndexError, RecursionError, OverflowError):
        parser.error('Unable to verify inquiry inputs, host samples or export destination')
    answer['explanation'] = summarize(answer)
    if args.json:
        print(json.dumps(answer, indent=2))
        return
    ws = Workspace({}, 'Performance', factories={'code': lambda: InquiryView(answer, request)})
    ws.browse('code')
    (run_terminal if args.terminal else run_native)(ws)


if __name__ == '__main__':
    main()
