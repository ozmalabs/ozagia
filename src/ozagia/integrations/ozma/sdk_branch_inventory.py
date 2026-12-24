"""Compare retained storage branch and PR checks with a pinned SDK delivery."""

import re

from ozagia.core.sdk_tracking_ci import WORKFLOWS
from ozagia.integrations.github_ci import _digest
from .local_authority import require

STEPS = {
    'buf': 'eb00f55a90ca2ee0246464190ffb53fe749f2b18cf670b460f1910c227253d37',
    'application-bindings': '6ddb8170eda82627807b2040bcfb0e85826617c2a18363b6e546333f1feb9d70',
    'ozagia-repository-context': '5cd48495ed50a65e328a49ee27b177c09cdb6a86e105225e092e1e6ff678a277',
    'ozagia-instruction-map': 'e6060f00908f5b688e027ee2b2cbbc8e42b039c1e701422e4eeeda9ffd05963b',
    'semantic-vectors': 'acc2f80eb758b9f87d0decb6cdbb60ce9061ef04c81cc2beef6ad9d017573c95',
    'python-minimum': 'cbe92a8568dc100ee891fb7801b2103961d6d8dac7ac2cdd551e492b8e8d6ad5',
}


def passed(row):
    require(row['status'] == 'completed' and row['conclusion'] == 'success')


def inventory(rows, revision, branch):
    require(re.fullmatch('[a-f0-9]{40}', revision) and re.fullmatch('dev/[a-zA-Z0-9_.-]+', branch))
    pending = {(event, name) for event in ('push', 'pull_request')
               for name in ('Core draft conformance', 'Protocol compatibility')}
    require(type(rows) is list and len(rows) == len(pending))
    runs, jobs = set(), set()
    total = 0
    for row in rows:
        passed(row)
        pair = row['event'], row['name']
        require(pair in pending)
        pending.remove(pair)
        workflow, _, expected = WORKFLOWS[row['name']]
        number = row['databaseId']
        require(type(number) is int and number > 0 and number not in runs)
        runs.add(number)
        url = f'https://github.com/ozmalabs/ozma-sdk/actions/runs/{number}'
        require(row['headSha'] == revision and row['headBranch'] == branch and row['url'] == url)
        require(type(row['attempt']) is int and row['attempt'] == 1
                and type(row['workflowDatabaseId']) is int and row['workflowDatabaseId'] == workflow)
        require(len(row['jobs']) == len(expected) and {j['name'] for j in row['jobs']} == set(expected))
        for job in row['jobs']:
            passed(job)
            key = job['databaseId']
            require(type(key) is int and key > 0 and key not in jobs and job['url'] == f'{url}/job/{key}')
            jobs.add(key)
            steps = job['steps']
            require(len(steps) == expected[job['name']])
            require(_digest([[s['number'], s['name']] for s in steps]) == STEPS[job['name']])
            for step in steps:
                passed(step)
            total += len(steps)
    require(not pending and total == 122)
    return dict(branch=branch, revision=revision, runs=sorted(runs), jobs=len(jobs), steps=total)
