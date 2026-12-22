"""Read-only reconciliation of trusted GitHub REST captures against a host-pinned CI plan."""

import argparse
import hashlib
import json
from pathlib import Path
import re


def _require(condition, label):
    if not condition:
        raise ValueError('Invalid or stale CI ' + label)


def _integer(value):
    return type(value) is int and value > 0


def _digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _check(plan, run, page):
    repo, sha, branch = plan['repository'], plan['revision'], plan['branch']
    number, attempt = plan['run_id'], plan['attempt']
    fields = {'repository', 'revision', 'branch', 'event', 'workflow_id', 'path', 'run_id', 'attempt', 'jobs'}
    if plan['event'] == 'pull_request':
        fields.update(('base_revision', 'base_branch', 'pull_request'))
    _require(set(plan) == fields and re.fullmatch(r'\.github/workflows/[\w.-]+\.ya?ml', plan['path']), 'plan')
    _require(re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo) and
             re.fullmatch('[a-f0-9]{40}', sha) and isinstance(branch, str) and branch, 'scope')
    url = f'https://github.com/{repo}/actions/runs/{number}'
    for key in ('workflow_id', 'run_id', 'attempt'):
        _require(_integer(plan[key]), key)
    _require(run['repository']['full_name'] == run['head_repository']['full_name'] == repo
             and run['html_url'] == url and run['head_branch'] == branch and run['head_sha'] == sha
             and run['event'] == plan['event'] and run['path'] == plan['path'], 'run scope')
    for key, expected in [('id', number), ('run_attempt', attempt), ('workflow_id', plan['workflow_id'])]:
        _require(_integer(run[key]) and run[key] == expected, key)
    if plan['event'] == 'pull_request':
        pr, = run['pull_requests']
        _require(_integer(plan['pull_request']) and _integer(pr['number']) and pr['number'] == plan['pull_request']
                 and pr['head']['ref'] == branch and pr['head']['sha'] == sha
                 and pr['base']['ref'] == plan['base_branch'] and pr['base']['sha'] == plan['base_revision']
                 and re.fullmatch('[a-f0-9]{40}', plan['base_revision'])
                 and all(pr[k]['repo']['url'] == 'https://api.github.com/repos/' + repo for k in ('base', 'head')),
                 'pull request')
    else:
        _require(plan['event'] == 'push', 'event')
    expected = plan['jobs']
    jobs = page['jobs']
    _require(isinstance(expected, dict) and 0 < len(expected) <= 100 and _integer(page['total_count'])
             and len(expected) == len(jobs) == page['total_count'] and {j['name'] for j in jobs} == set(expected),
             'job inventory')
    seen, failures = set(), []

    def outcome(row, label):
        _require(row['status'] == 'completed' and isinstance(row['conclusion'], str) and row['conclusion'], 'completion')
        if row['conclusion'] != 'success':
            failures.append(label)

    outcome(run, 'workflow')
    for job in jobs:
        key, name = job['id'], job['name']
        _require(_integer(key) and key not in seen and job['html_url'] == f'{url}/job/{key}'
                 and _integer(job['run_id']) and job['run_id'] == number and job['head_sha'] == sha
                 and _integer(job['run_attempt']) and job['run_attempt'] == attempt, 'job identity')
        seen.add(key)
        outcome(job, name)
        steps = job['steps']
        identity = [[s['number'], s['name']] for s in steps]
        _require(steps and all(_integer(n) and isinstance(title, str) and title for n, title in identity)
                 and [s['number'] for s in steps] == sorted({s['number'] for s in steps})
                 and _digest(identity) == expected[name], 'step inventory')
        for step in steps:
            outcome(step, f"{name}:{step['number']}")
    return dict(schema='ozagia.ci.observation.v1', revision=sha, event=plan['event'], run_id=number,
                attempt=attempt, jobs=len(jobs), steps=sum(len(j['steps']) for j in jobs),
                failures=sorted(failures), passed=not failures, plan_digest=_digest(plan),
                capture_digest=_digest([run, page]), approval=None, dispatch_authorized=False)


def reconcile(plan, run, page):
    """Check one complete attempt. The host authenticates inputs and checks current refs."""
    try:
        return _check(plan, run, page)
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError('Malformed CI input') from exc


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), 'duplicate field')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('plan', 'run', 'jobs'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args(argv)
    result = reconcile(*(json.loads(p.read_bytes(), object_pairs_hook=_unique)
                         for p in (args.plan, args.run, args.jobs)))
    print(json.dumps(result, sort_keys=True))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
