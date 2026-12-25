"""Deterministic comparisons over owner-supplied, single-clock execution windows."""
from statistics import median_low

from .journeys import Journey
from .ozmaspan import Traversal, identifier, identity
from .ozmaspan_path import analyze


QUESTION = 'Why is my computer slow?'
SCHEMA = 'ozagia.performance.inquiry/1'


def fields(data, names):
    if type(data) is not dict or set(data) != set(names.split()):
        raise ValueError('Unexpected inquiry fields')


def duration(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError('Expected positive duration')
    return value


def pressure(rows):
    if type(rows) is not list or len(rows) > 6:
        raise ValueError('Invalid pressure window')
    result = {}
    for row in rows:
        fields(row, 'resource kind stall_us elapsed_us')
        name = f"{row['resource']}.{row['kind']}"
        stall, elapsed = row['stall_us'], duration(row['elapsed_us'])
        if (row['resource'] not in ('cpu', 'memory', 'io') or row['kind'] not in ('some', 'full')
                or type(stall) is not int or not 0 <= stall <= elapsed or name in result):
            raise ValueError('Invalid pressure sample')
        result[name] = stall * 1000000 // elapsed
    return result


def _window(raw, owner, graph):
    fields(raw, 'workload environment actor at_ns pins finalized events intervals')
    for key in ('workload', 'environment', 'actor'):
        identifier(raw[key])
    duration(raw['at_ns'])
    if type(raw['pins']) is not dict or not 1 <= len(raw['pins']) <= 32:
        raise ValueError('Invalid version pins')
    for k, v in raw['pins'].items():
        identifier(k)
        identifier(v)
    if type(raw['events']) is not list or type(raw['intervals']) is not list or len(raw['intervals']) > 4096:
        raise ValueError('Invalid window')
    walk = Traversal(raw['events'], finalized=raw['finalized'])
    walk.bind(owner, graph)
    if raw['actor'] not in graph.actors or not any(e['actor'] == raw['actor'] for e in walk.events):
        raise ValueError('Unresolved actor')
    if not walk.complete:
        return walk, None
    if any(e['purpose'] != 'execution' or e['direction'] != 'forward' or e['phase'] != 'completed'
           or e['basis'] != 'observed' for e in walk.events):
        raise ValueError('Expected observed execution')
    if not walk.concurrent:
        walk.route(owner, graph)
    result = analyze(walk, raw['intervals'])
    duration(result['elapsed_ns'])
    return walk, result


def _estimate(walk, intervals, kind, reduction):
    # Keep every non-work gap and dependency. A different branch may become limiting.
    times = {r['key']: r for r in intervals}
    origin = min(r['start_ns'] for r in intervals)
    ends = {}
    for event in walk.events:
        key = identity(event)
        row = times[key]
        parents = event['predecessors']
        old_ready = max((times[p]['end_ns'] for p in parents), default=origin)
        new_ready = max((ends[p] for p in parents), default=origin)
        cost = row['end_ns'] - row['start_ns']
        if row['kind'] == kind:
            cost -= cost * reduction // 100
        ends[key] = new_ready + row['start_ns'] - old_ready + cost
    return max(ends.values()) - origin


def inquire(request):
    fields(request, 'schema question owner journey current history changes pressure target_ns tolerance_pct')
    question = request['question']
    if (request['schema'] != SCHEMA or type(question) is not str or len(question) > 128
            or question.strip().casefold().rstrip('?') not in ('why is my computer slow', 'why is this operation slow')):
        raise ValueError('Unsupported inquiry')
    owner, graph = identifier(request['owner']), Journey(request['journey'])
    current, history = request['current'], request['history']
    if type(history) is not list or len(history) > 64:
        raise ValueError('Expected at most 64 baseline windows')
    tolerance, target = request['tolerance_pct'], request['target_ns']
    if type(tolerance) is not int or not 0 <= tolerance <= 1000:
        raise ValueError('Invalid tolerance')
    if target is not None:
        duration(target)
    walk, now = _window(current, owner, graph)
    windows, seen = [], {walk.occurrence}
    keys = {identity(e) for e in walk.events}
    for old in history:
        prior, result = _window(old, owner, graph)
        prior_keys = {identity(e) for e in prior.events}
        if prior.occurrence in seen or keys & prior_keys:
            raise ValueError('Reused history')
        seen.add(prior.occurrence)
        keys.update(prior_keys)
        if (result and old['at_ns'] + result['elapsed_ns'] <= current['at_ns'] and
                all(old[k] == current[k] for k in ('workload', 'environment', 'actor'))):
            windows.append((old, result))
    changes = request['changes']
    if type(changes) is not list or len(changes) > 64:
        raise ValueError('Expected bounded change references')
    for change in changes:
        fields(change, 'component before after delta')
        for value in change.values():
            identifier(value)
    answer = dict(schema='ozagia.performance.answer/1', question=question, journey=graph.id, title=graph.title, revision=graph.revision,
                  occurrence=walk.occurrence, workload=current['workload'], actor=current['actor'],
                  status='unknown', history_count=len(windows), excluded=len(history) - len(windows),
                  current=now, target_ns=target, pressure_ppm=pressure(request['pressure']),
                  candidates=[], changes=[], estimate=None, gaps=[])
    if not now:
        answer['gaps'].append('Incomplete current traversal')
    if len(windows) < 3:
        answer['gaps'].append('Need three comparable earlier occurrences')
    if not now:
        return answer
    elapsed = now['elapsed_ns']
    if target is not None:
        answer['target_status'] = 'met' if elapsed <= target else 'missed'
    if len(windows) < 3:
        return answer
    # Use a real lower median run so category deltas reconcile with the reported elapsed delta.
    baseline = median_low([p['elapsed_ns'] for _, p in windows])
    prior, then = max((w for w in windows if w[1]['elapsed_ns'] == baseline),
                      key=lambda w: (w[0]['at_ns'], w[0]['events'][0]['occurrence']))
    slow = elapsed * 100 > baseline * (100 + tolerance)
    answer.update(status='regressed' if slow else 'within-tolerance', baseline_ns=baseline,
                  baseline_occurrence=prior['events'][0]['occurrence'], baseline_by_kind=then['by_kind'],
                  delta_ns=elapsed - baseline,
                  tolerance_pct=tolerance, gap_delta_ns=now['gap_ns'] - then['gap_ns'])
    for component in sorted(current['pins'].keys() | prior['pins'].keys()):
        before, after = prior['pins'].get(component), current['pins'].get(component)
        if before != after:
            refs = sorted({c['delta'] for c in changes if (c['component'], c['before'], c['after']) ==
                           (component, before, after)})
            answer['changes'].append(dict(component=component, before=before, after=after, refs=refs, basis='declared'))
    if now['ambiguous'] or then['ambiguous']:
        answer['gaps'].append('Tied critical paths; attribution is ambiguous')
    elif slow and not now['gap_ns'] and not then['gap_ns']:
        for kind, value in now['by_kind'].items():
            delta = value - then['by_kind'].get(kind, 0)
            if delta > 0:
                answer['candidates'].append(dict(kind=kind, increase_ns=delta))
        answer['candidates'].sort(key=lambda c: (-c['increase_ns'], c['kind']))
        if answer['candidates']:
            kind = answer['candidates'][0]['kind']
            predicted = _estimate(walk, current['intervals'], kind, 50)
            answer['estimate'] = dict(kind=kind, reduction_pct=50, predicted_ns=predicted)
    if now['gap_ns'] or then['gap_ns']:
        answer['gaps'].append('Some elapsed time is outside the measured critical path')
    return answer


def summarize(answer):
    if answer['status'] == 'unknown':
        return 'The available evidence cannot establish a slowdown. ' + ' '.join(answer['gaps'])
    timing = (f"{answer['title']} took {answer['current']['elapsed_ns'] / 1e6:.4g} ms, "
              f"compared with a baseline of {answer['baseline_ns'] / 1e6:.4g} ms.")
    if answer['status'] == 'within-tolerance':
        return timing + ' No regression beyond the selected tolerance.'
    if not answer['candidates']:
        return timing + ' The delay cannot be attributed reliably.'
    top = answer['candidates'][0]
    label = {'lock': 'Waiting for a lock', 'io': 'I/O', 'scheduler': 'Waiting to run',
             'network': 'Network work', 'other': 'Other work'}.get(top['kind'], top['kind'].capitalize())
    return timing + (f" {label} took {top['increase_ns'] / 1e6:.4g} ms longer on the critical path."
                     ' The cause is unverified.')
