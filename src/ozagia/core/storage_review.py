"""Expose the independently checked SDK storage patch without releasing it."""
from hashlib import sha256

from ozagia.core import bundle_regression, owner_repair, storage_bundle, storage_owner
from ozagia.core.cursor_boundary import LIMITS, V76
from ozagia.core.media_handoff import verify_patch
from ozagia.core.work_generation import digest

REGRESSION = '36e29a50288f00cdcbd141125f48b84378b45ac65c8664cd17dad04613e6243e'
REVIEW_PIN = 'e5732ec5e330a3454afc61a67c48432473d7fe2e439e32b14467646d7a73f5d7'
PARENTS = {**storage_bundle.PARENTS, storage_bundle.KIND: bundle_regression.BUNDLE,
           bundle_regression.KIND: REGRESSION}


def current(state, queue):
    """Check an optional published pointer before deferral, even with a new queue digest."""
    if 'storage_review' not in queue:
        return True
    link = queue['storage_review']
    if queue.get('snapshot') != V76 or digest(link) != REVIEW_PIN:
        return False
    from ozagia.core.renewal_review import _read
    try:
        patch = _read(state, link['file'])
        verify_patch(state / link['file'], patch)
        return sha256(patch).hexdigest() == storage_bundle.PIN
    except (ValueError, OSError):
        return False


def summary(results):
    bundle = results[bundle_regression.BUNDLE]
    regression = results[REGRESSION]
    repaired = results[PARENTS[owner_repair.CHECK]]
    original = results[owner_repair.PARENT]
    evidence = {kind: dict(record=k, sha256=digest(results[k])) for kind, k in PARENTS.items()}
    comparisons = {}
    for rev in storage_owner.REVISIONS:
        suite = regression['comparisons'][rev]
        before = original['comparisons'][rev]['controls']
        after = repaired['comparisons'][rev]['controls']
        comparisons[rev] = dict(
            baseline=len(suite['baseline']['tests']), expanded=len(suite['expanded']['tests']),
            excluded_tests=suite['expanded']['excluded'], storage_tests=len(bundle['observations'][rev]['tests']),
            controls=sorted(map(int, after)), original_errors=sum(len(v['errors']) for v in before.values()),
            repaired_errors=sum(len(v['errors']) for v in after.values()),
            assertion_failures=sum(v['failures'] for v in after.values()))
    return dict(record=bundle_regression.BUNDLE, file='storage-bundle-' + bundle_regression.BUNDLE + '.patch',
                patch=bundle['patch'], files=bundle['files'], evidence=evidence, comparisons=comparisons,
                excluded_controls=bundle['excluded'], status='awaiting_independent_review',
                scope='SDK storage tests only', coverage_credit=False, publication_authorized=False, **LIMITS)


def checked(state, graph, results):
    _, patch, files, check = storage_bundle.prepare(state, graph, results)
    bundle = results[bundle_regression.BUNDLE]
    storage_bundle.validate(files, check, bundle)
    bundle_regression.validate(results[REGRESSION])
    link = summary(results)
    if digest(link) != REVIEW_PIN:
        raise ValueError('unreviewed storage summary')
    verify_patch(state / link['file'], patch)
    return link


def register(work, graph, stages):
    stages.pop('storage_review', None)
    if work.snapshot == V76 and all(k in work.results for k in PARENTS.values()):
        stages['storage_review'] = checked(work.state, graph, work.results)


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != V76:
        if 'storage_review' in stages or 'storage_review' in queue:
            raise ValueError('unreviewed storage snapshot')
        return
    expected = summary({key: read(key, kind)['result'] for kind, key in PARENTS.items()})
    if any(digest(report.get('storage_review')) != digest(expected) for report in (stages, queue)):
        raise ValueError('changed storage review')
