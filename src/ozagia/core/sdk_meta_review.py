"""Compare the reviewed meta-change revision with all six private proposals."""
from pathlib import Path

from ozagia.core import sdk_interaction_tests, sdk_receipt_tests, sdk_stack as prior
from ozagia.core.sdk_provider_matrix import require
from ozagia.core.work_generation import digest

REV = '262a4fddc88d844e71da146b62c91e39bc86261b'
KIND = 'sdk-meta-comparison-v1'
RESULT = 'ad5334c6869bef52af04a82e8b608ea6691b4d3fa1e440c7c295764f75bee60b'
PARENTS = dict(sdk_stack=(prior.KIND, prior.RESULT), sdk_range=(prior.sdk_range.KIND, prior.sdk_range.RESULT),
               sdk_interaction_tests=(sdk_interaction_tests.KIND, sdk_interaction_tests.RESULT),
               sdk_receipt_tests=(sdk_receipt_tests.KIND, sdk_receipt_tests.RESULT))
TREES = ['2dd31c51d2b4f58e97289653187564b2fa46ebf0', 'b46b8145988c1b4ef0227d975956d94ffaf4c002',
         'e1c7d5c47912878684ec671519233e0221165430', 'd01f6d9b903ef51fcb522b22d5bd47d44bd0005f',
         '0ea31a46e49a1ca7712503a626fa2852eceb65c9', 'c91a481490653846da800c1852835eb56099290e',
         'c1e53bc0ba69e961adf617c8ba34f29ad433fc92']
PATCHES = dict(prior.PATCHES, sdk_interaction_tests=sdk_interaction_tests.PATCH,
               sdk_receipt_tests=sdk_receipt_tests.PATCH)
ADDED = [prior.SUPPLEMENT, sdk_interaction_tests.TEST, sdk_receipt_tests.TEST]
EXTRA = ['conformance/suites/python/test_delta_' + name + '.py'
         for name in 'archive index meta observer office_sync typed'.split()]


def compare(repo, state, queue, packages, original):
    selected = prior.selection(original) + EXTRA
    require(len(set(selected + ADDED)) == 88 and not any(p.endswith('_live.py') for p in selected))
    return prior.run_comparison(repo, state, queue, packages, REV, prior.REV, TREES, PATCHES, selected, ADDED)


def validate(result, previous):
    require(result['revision'] == REV and result['trees'] == TREES and result['restored'] == result['baseline'])
    for name in ('baseline', 'candidate'):
        old, new = previous[name], result[name]
        require(new['errors'] == old['errors'] and new['skipped'] == old['skipped']
                and set(old['passed']) < set(new['passed']) and len(set(new['passed'])) == len(new['passed']))
    require(set(result['baseline']['passed'] + result['baseline']['errors']) < set(result['candidate']['passed']))


def summary(key, result, previous):
    validate(result, previous)
    require(digest(result) == RESULT and digest(previous) == prior.RESULT)
    return dict(record=key, revision=REV, patches=PATCHES, combined=TREES[-1], restored=TREES[0],
                passed={k: len(result[k]['passed']) for k in ('baseline', 'candidate', 'restored')},
                original_errors=result['baseline']['errors'], skipped=result['candidate']['skipped'],
                scope='private SDK comparison; excludes live etcd', candidate_ci=None,
                status='awaiting_independent_review', **prior.matrix.sdk_expiry.LIMITS)


def scope():
    return [REV, TREES, PATCHES, RESULT, digest(Path(__file__).read_text()), prior.scope()]


def register(work, graph, stages):
    if work.snapshot != prior.storage_review.V76 or not PARENTS.keys() <= stages.keys():
        return
    parents = {name: stages[name]['record'] for name in PARENTS}
    if not all(key in work.results for key in parents.values()):
        return
    for name, key in parents.items():
        require(digest(work.results[key]) == PARENTS[name][1])
    member, = [m for m in graph['members'] if m['id'] == 'ozma-sdk']
    packages = work.state.parents[2] / '.sdk-delivery-build/conformance-ci/lib/python3.12/site-packages'
    previous = work.results[parents['sdk_stack']]

    def run():
        original = work.results[parents['sdk_range']]['selected']
        result = compare(Path(member['root']), work.state, stages, packages, original)
        summary(key, result, previous)
        return result

    key = work.add('ozma-sdk', KIND, scope(), run, parents=list(parents.values()), heavy=True)
    if key in work.results:
        stages['sdk_meta_review'] = summary(key, work.results[key], previous)


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != prior.storage_review.V76:
        return
    parents = {}
    results = {}
    for name, (kind, pin) in PARENTS.items():
        address = queue[name]['record']
        row = read(address, kind)
        require(row['digest'] == digest(row['result']) == pin and address == stages[name]['record'])
        parents[address] = pin
        results[name] = row['result']
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=prior.storage_review.V76,
                      inputs=digest(scope()), parents=parents))
    row = read(key, KIND)
    require(digest(row['scope']) == key and row['digest'] == RESULT
            and digest(summary(key, row['result'], results['sdk_stack']))
            == digest(stages['sdk_meta_review']) == digest(queue['sdk_meta_review']))
