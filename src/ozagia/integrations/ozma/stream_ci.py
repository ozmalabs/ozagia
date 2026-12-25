"""Check the reviewed TypeScript-only SDK workflow set, including the tag-only skip."""
import re

from ozagia.core.work_generation import digest
from ozagia.integrations.github_ci import _digest
from .local_authority import require
from .sdk_branch_inventory import passed, STEPS

HEAD = '5bf6b75c24fb45e7c832536e293e61f0b123bde0'
MERGED = 'fecaed6ca416bc5382bc1889fe1e01d848a14831'
BASE = '1b2a03ff7bb1cbb579761e2cf21c21a42157cf26'
TREE = 'c03ddd2aaef9d761d973554467c81d5b00d1482c'
BRANCH = 'dev/stream-subject-binding'
QUERY_BRANCH = 'dev/stream-query-snapshot'
QUERY_HEAD = '27afd12d8d182251428e4af2f9004c331b6e9124'
QUERY_TREE = '0d486fe189ae7e79414e67027459f6474716dea3'
QUERY_MERGED = '2b97c3575f8ebf10377fc5006d989c2f6bc345b7'
JSON_BRANCH = 'dev/json-response-media-type'
JSON_HEAD = 'dd987b12ccf5ff533f0fadfb3934cd366a1636ee'
JSON_TREE = '7d25cdd3ceed61010704d3659080c8427d770666'
JSON_MERGED = 'e7dc8c0c83f744c512c823c8f3a519941e3bdbb2'
PUBLISHED = {76: MERGED, 77: QUERY_MERGED, 78: JSON_MERGED}
PROTO = 'Protocol compatibility'
TYPESCRIPT = 'TypeScript SDK'
CONTROLLER = 'Controller HTTP snapshot'
JOBS = {
    PROTO: (443561846, 'buf', STEPS['buf']),
    TYPESCRIPT: (438942443, 'generate, build and test', '9288538f1ef58094af0589992f6d4f29069980e81a2595e2ac0d83b350df24fb'),
    CONTROLLER: (445076985, 'validate', 'cf6b6b2e9796fd604bbfc2395381c6f7a8c27b260dba50c8ae373a546b65fef4'),
}


def inventory(rows, revision, branch):
    require(re.fullmatch('[a-f0-9]{40}', revision) and type(rows) is list and len(rows) == 3)
    heads = {BRANCH: HEAD, QUERY_BRANCH: QUERY_HEAD, JSON_BRANCH: JSON_HEAD}
    if branch in heads:
        require(revision == heads[branch])
        pending = {('push', PROTO), ('pull_request', PROTO), ('pull_request', TYPESCRIPT)}
    else:
        require(branch == 'main' and revision in PUBLISHED.values())
        pending = {('push', name) for name in JOBS}
    runs, jobs = set(), set()
    steps = skipped = 0
    for row in rows:
        pair = row['event'], row['name']
        require(pair in pending)
        pending.remove(pair)
        passed(row)
        workflow, job_name, step_pin = JOBS[row['name']]
        number = row['databaseId']
        url = f'https://github.com/ozmalabs/ozma-sdk/actions/runs/{number}'
        require(type(number) is int and number > 0 and number not in runs and row['url'] == url
                and row['headSha'] == revision and row['headBranch'] == branch
                and type(row['attempt']) is int and row['attempt'] == 1
                and type(row['workflowDatabaseId']) is int and row['workflowDatabaseId'] == workflow)
        runs.add(number)
        require(len(row['jobs']) == 1)
        job = row['jobs'][0]
        passed(job)
        key = job['databaseId']
        require(type(key) is int and key > 0 and key not in jobs and job['url'] == f'{url}/job/{key}'
                and job['name'] == job_name and _digest([[s['number'], s['name']] for s in job['steps']]) == step_pin)
        jobs.add(key)
        for step in job['steps']:
            if row['name'] == TYPESCRIPT and step['number'] == 3:
                require(step['name'] == 'Check snapshot version' and step['status'] == 'completed'
                        and step['conclusion'] == 'skipped')
                skipped += 1
            else:
                passed(step)
            steps += 1
    require(not pending and skipped == 1 and steps == (28 if branch == 'main' else 27))
    return dict(branch=branch, revision=revision, runs=sorted(runs), jobs=len(jobs), steps=steps, skipped=skipped)


def inspect(rows, revision, plan, pin):
    checked = inventory(rows, revision, 'main')
    require(digest(plan) == pin and plan == dict(schema='org.ozagia.sdk-ci-review/1', revision=revision,
            capture=digest(rows), runs={r['name']: r['databaseId'] for r in rows}))
    return dict(checked, capture=plan['capture'], verified=True, failures=[], scope='hosted SDK push only',
                approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def validate(proofs, pr, merged, *, query=False, response=False):
    from .sdk_premerge import reviewed_paths
    writer, review, final = (r['value'] for r in proofs)
    require(not response or query)
    number, branch, base, head, tree, expected, passed, oracle = (
        (78, JSON_BRANCH, QUERY_MERGED, JSON_HEAD, JSON_TREE, JSON_MERGED, 9,
         'b4ec3b45e05628206528781bddd25dc11c8d3f9abee46b356919e903b2a87f4a') if response else
        (77, QUERY_BRANCH, MERGED, QUERY_HEAD, QUERY_TREE, QUERY_MERGED, 8,
         '82b6144f44c1e12304e8f7c29a4c486ce0e181906dd33f13b5f8c2f88d7abb66') if query else
        (76, BRANCH, BASE, HEAD, TREE, MERGED, 7,
         'ffb569f769d35797d41b0661bb012ef52519fb6a157eb3df25157e4fcef208ff'))
    require(merged == expected and pr['mergeCommit']['oid'] == merged and pr['state'] == 'MERGED'
            and pr['isCrossRepository'] is False and pr['number'] == number and pr['baseRefName'] == 'main'
            and pr['headRefName'] == branch and pr['headRefOid'] == final == head
            and pr['baseRefOid'] == writer['base'] == base and writer['tree'] == review['tree'] == tree)
    require(writer['pid'] != review['pid'] and review['approval'] is None and review['passed'] == passed
            and review['baseline_passed'] == passed - 1 and review['baseline_failed'] == 1
            and review['cases'] == 12 and review['rejected'] == 6
            and review['oracle'] == oracle)
    paths = reviewed_paths(base, head, tree, 'json-response' if response else 'stream-query' if query else 'stream-subject')
    require(sorted(writer['files']) == paths.decode().split('\0')[:-1])
    return paths
