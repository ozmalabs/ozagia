"""Reconcile exact SDK deliveries using local captures and existing Git objects only."""
from hashlib import sha256
from pathlib import Path

from ozagia.core import consumer_intake, delivery_ci, migration_delivery
from ozagia.core.connected_fixture import V78
from ozagia.core.work_generation import digest

KIND = 'sdk-integration-results-v1'
DELIVERIES = {
    'b2777c84418bc6ab086a0d6a7d38ec5245a03153': (
        'da8cbaaf1759a17d14671a5160adaf14777b2728', 'a1818d598880ef24ce3944267bdf90d97db32b38692aee4ef6d4b307915f1be7',
        (50788691323, 50788691302, 50788691482),
        ['conformance/suites/python/test_delta_events.py', 'python/ozma_sdk/delta_events.py', 'python/ozma_sdk/ozma_delta.py']),
    '2a624c1922822b717f3c297b2961594eb4fa8197': (
        'b2777c84418bc6ab086a0d6a7d38ec5245a03153', '86b0615ee9f056161e03a592c84540a828b7ae73a9e8d160e2d9ccb1d14d7c85',
        (50789290558, 50789290570, 50789290751), ['conformance/suites/core/test_service_dispatch.py']),
    'e0c3c40b8d8bf3afb9e6bccedc2cd2d266c33dcb': (
        '4bbe4f860f3a6836f7df46f897ce26ca3c5db122', 'f6f76a4725a89b5af4c76c4315c4f3103e441dfcdab6746ca209733b9803becf',
        (50791256008, 50791256176, 50791256191),
        ['conformance/suites/core/test_interaction_contracts.py', 'conformance/suites/core/test_receipt_recovery.py']),
}


def reconcile(repo, folder):
    results = {}
    for revision, (parent, pin, numbers, paths) in DELIVERIES.items():
        raw = consumer_intake.load(folder / (revision + '.json'))
        if raw is None or sha256(raw).hexdigest() != pin:
            raise ValueError('missing or changed SDK integration capture')
        runs = {name: (workflow, number, jobs) for (name, (workflow, _, jobs)), number in
                zip(delivery_ci.RUNS.items(), numbers, strict=True)}
        row = delivery_ci.inspect_commit(consumer_intake.parse(raw), revision, runs)
        parents = migration_delivery.original(repo, 'show', '-s', '--format=%P', revision).decode().strip()
        changed = migration_delivery.original(repo, 'diff', '--name-only', parent, revision).decode().splitlines()
        if parents != parent or paths != changed or not row['verified']:
            raise ValueError('unverified SDK delivery')
        results[revision] = dict(row, parent=parent, files=paths, capture=pin)
    return dict(deliveries=results, scope='published SDK commits only', approval=None, acceptance=None,
                live_handover=False, dispatch_authorized=False)


def scope():
    return [DELIVERIES, digest(Path(__file__).read_text()), digest(Path(delivery_ci.__file__).read_text())]


def register(work, stages, member):
    if work.snapshot != V78:
        return
    folder = work.state / 'sdk-integration-results'
    if not folder.is_dir() or folder.resolve() != folder:
        return
    key = work.add('ozma-sdk', KIND, scope(), lambda: reconcile(Path(member['root']), folder))
    if key in work.results:
        stages['integration_results'] = dict(record=key, **work.results[key])


def audit(state, graph, stages, queue, read):
    folder = state / 'sdk-integration-results'
    if graph['snapshot_digest'] != V78 or not folder.is_dir():
        if 'integration_results' in stages or 'integration_results' in queue:
            raise ValueError('unsupported integration evidence')
        return
    if folder.resolve() != folder:
        raise ValueError('indirect integration evidence')
    member, = [m for m in graph['members'] if m['id'] == 'ozma-sdk']
    result = reconcile(Path(member['root']), folder)
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=V78, inputs=digest(scope()), parents={}))
    row = read(key, KIND)
    if (digest(row['scope']) != key or digest(row['result']) != row['digest'] or row['digest'] != digest(result)
            or any(digest(source['integration_results']) != digest(dict(record=key, **result))
                   for source in (stages, queue))):
        raise ValueError('changed SDK integration result')
