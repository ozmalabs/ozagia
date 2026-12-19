"""Offline projection for supervised review. No target import or execution path."""
from copy import deepcopy
import json


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate field')
    return result


def _time(value):
    if type(value) is not int or not 0 <= value <= 9007199254740991:
        raise ValueError('invalid evaluation time')
    return value


def _id(value):
    return isinstance(value, str) and 0 < len(value) <= 256 and all('!' <= c <= '~' for c in value)


def development_projection(context, now_ms, facts, attempted):
    """Only a trusted caller may supply scoped facts and durable occurrence history."""
    if (not isinstance(context, dict) or set(context) != {
            'actor', 'scope', 'subject', 'incarnation', 'intent_revision', 'occurrence', 'snapshot'}
            or not all(map(_id, context.values()))):
        raise ValueError('expected an exact task and revision context')
    if not isinstance(facts, list) or not isinstance(attempted, list):
        raise ValueError('explicit facts and attempt history required')
    rules = [
        ('inspect.task', 'observe', ['read.allowed'], 'inspected'),
        ('preview.change', 'local', ['inspected'], 'previewed'),
        ('verify.change', 'observe', ['previewed', 'check.allowed'], 'checks.current'),
        ('review.change', 'decide', ['checks.current'], 'review.accepted'),
        ('propose.apply', 'effect', ['checks.current', 'review.accepted', 'claim.current',
                                     'lease.current', 'write.allowed'], 'apply.accepted'),
        ('observe.result', 'observe', ['apply.accepted', 'read.allowed'], 'change.verified'),
    ]
    return dict(format='org.ozma.admissibility/1', context=dict(context), now_ms=_time(now_ms),
                goal='change.verified', attempted=list(attempted), facts=deepcopy(facts),
                rules=[dict(task=t, kind=k, requires=r, proposes=p) for t, k, r, p in rules])


def agent_view(projection, raw, *, now_ms):
    """Consume a trusted SDK result for this exact evaluation, never a model reply.

    Correlation and structural checks do not authenticate the producer. Only
    approved public IDs and reasons are projected; no facts or source text.
    """
    result = json.loads(raw, object_pairs_hook=_unique)
    if (not isinstance(result, dict) or set(result) != {
            'format', 'context', 'goal', 'evaluated_ms', 'satisfied', 'steps', 'residuals', 'dispatch_authorized'}
            or projection['format'] != 'org.ozma.admissibility/1'
            or result['format'] != 'org.ozma.resolution/1' or result['dispatch_authorized'] is not False
            or result['context'] != projection['context'] or result['goal'] != projection['goal']
            or _time(result['evaluated_ms']) != _time(now_ms) or _time(projection['now_ms']) != now_ms
            or type(result['satisfied']) is not bool or not isinstance(result['steps'], list)
            or not isinstance(result['residuals'], dict)):
        raise ValueError('unbound resolution')
    rules = {rule['task']: rule for rule in projection['rules']}
    if len(rules) != len(projection['rules']):
        raise ValueError('ambiguous task')
    visible = {projection['goal']}
    for rule in rules.values():
        visible.update(rule['requires'])
        visible.add(rule['proposes'])
    reasons = ('missing', 'stale', 'unknown', 'denied', 'absent', 'reconcile')
    residuals = result['residuals']
    if (not residuals.keys() <= visible or any(reason not in reasons for reason in residuals.values())
            or result['satisfied'] and (result['steps'] or residuals)
            or not result['satisfied'] and projection['goal'] not in residuals):
        raise ValueError('inconsistent residuals')
    tasks = []
    for step in result['steps']:
        if not isinstance(step, dict) or not _id(step.get('task')) or 'valid_until_ms' not in step:
            raise ValueError('invalid step')
        until = step.pop('valid_until_ms')
        task = step['task']
        if (task in tasks or step != rules.get(task) or step['proposes'] in projection['attempted']
                or step['proposes'] not in residuals or residuals[step['proposes']] in ('denied', 'reconcile')
                or (until is None) != (not step['requires']) or until is not None and _time(until) <= now_ms):
            raise ValueError('unbound step')
        tasks.append(task)
    return dict(context=deepcopy(result['context']), goal=result['goal'], evaluated_ms=now_ms,
                tasks=tasks, residuals=residuals, satisfied=result['satisfied'],
                dispatch_authorized=False, approval=None)
