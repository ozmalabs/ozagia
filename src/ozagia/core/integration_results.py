"""Reconcile exact SDK deliveries using local captures and existing Git objects only."""
from hashlib import sha256
from pathlib import Path

from ozagia.core import consumer_intake, delivery_ci, migration_delivery, schedule_delivery as schedule
from ozagia.core.connected_fixture import TRACKING_SNAPSHOTS, V78 as V78, V79 as V79, V80 as V80
from ozagia.core.work_generation import digest

KIND = 'sdk-integration-results-v1'
FIX = '81e564b7c65a864119c959df5287f373893785b8'
BROKEN = 'f151bd7c6a7e2abbf73805e75dd666edf12085b4'
CAPTURE = '73498cabbba7cbcc48ecf587d3adf66cd53c62ad106a1477c2506090f579a973'
WIDGET = 'Widget and app authoring'
VALIDATION = 'Run python tools/validate-authoring.py examples/authoring/*.json'
SKIP = (50796038292, 'generate, build and test', 3, 'Check snapshot version')
OLD = 'examples/authoring/delivery-records.json'
NEW = 'examples/delivery/delivery-records.json'
READERS = ['conformance/suites/python/test_delivery.py', 'spec/prose/delivery-host.md', 'tools/check_delivery_browser.py']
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


def widget_runs(rows):
    require = delivery_ci.require
    runs = {name: (workflow, number, jobs) for (name, (workflow, _, jobs)), number in
            zip(delivery_ci.RUNS.items(), (50796033689, 50796033677, 50796033614), strict=True)}
    runs[WIDGET] = (440446549, 50796033758, {'validate-examples': 9})
    runs['TypeScript SDK'] = (438942443, SKIP[0], {SKIP[1]: 13})
    previous = [row for row in rows if row['headSha'] == BROKEN]
    current = [row for row in rows if row['headSha'] == FIX]
    require(len(previous) == 1 and len(rows) == 6)
    before = delivery_ci.inspect_commit(previous, BROKEN, {WIDGET: (440446549, 50794843358, {'validate-examples': 9})})
    after = delivery_ci.inspect_commit(current, FIX, runs, expected_skips=[SKIP])
    bad = previous[0]
    job, = bad['jobs']
    good, = [row for row in current if row['name'] == WIDGET]
    steps = job['steps']
    require(after['verified'] and not before['verified'] and bad['status'] == job['status'] == 'completed'
            and bad['conclusion'] == job['conclusion'] == 'failure'
            and all(step['status'] == 'completed' for step in steps)
            and [s['conclusion'] for s in steps] == ['success'] * 4 + ['failure', 'skipped', 'skipped'] + ['success'] * 2
            and steps[4]['name'] == VALIDATION
            and [(s['number'], s['name']) for s in steps] == [(s['number'], s['name']) for s in good['jobs'][0]['steps']])
    return dict(after, skipped=[list(SKIP)], successful_steps=after['steps'] - 1,
                regression=dict(parent=BROKEN, failed=50794843358, fixed=50796033758, step=VALIDATION))


def widget_delivery(repo, folder):
    raw = consumer_intake.load(folder / (FIX + '.json'))
    delivery_ci.require(raw is not None and sha256(raw).hexdigest() == CAPTURE)
    report = widget_runs(consumer_intake.parse(raw))

    def git(*args):
        return migration_delivery.original(repo, *args)

    paths = sorted([OLD, NEW, *READERS])
    delivery_ci.require(git('show', '-s', '--format=%P', FIX).decode().strip() == BROKEN
                        and git('diff', '--no-renames', '--name-only', BROKEN, FIX).decode().splitlines() == paths
                        and git('show', BROKEN + ':' + OLD) == git('show', FIX + ':' + NEW))
    for path in READERS:
        source = git('show', BROKEN + ':' + path)
        delivery_ci.require(source.count(OLD.encode()) == 1
                            and source.replace(OLD.encode(), NEW.encode()) == git('show', FIX + ':' + path))
    return dict(report, files=paths, parent=BROKEN, capture=CAPTURE)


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
    results[FIX] = widget_delivery(repo, folder)
    return dict(deliveries=results, scope='published SDK commits only', approval=None, acceptance=None,
                live_handover=False, dispatch_authorized=False)


def scope():
    return [DELIVERIES, digest(Path(__file__).read_text()), digest(Path(delivery_ci.__file__).read_text())]


def register(work, stages, member):
    if work.snapshot not in TRACKING_SNAPSHOTS:
        return
    folder = work.state / 'sdk-integration-results'
    if not folder.is_dir() or folder.resolve() != folder:
        return
    key = work.add('ozma-sdk', KIND, scope(), lambda: reconcile(Path(member['root']), folder))
    if key in work.results:
        result = dict(record=key, **work.results[key])
        if (folder / (schedule.FIX + '.json')).exists():
            repo = Path(member['root'])
            check = work.add('ozma-sdk', schedule.KIND, schedule.scope(),
                             lambda: schedule.replay(repo, work.state), heavy=True)
            if check not in work.results:
                return
            delivery_ci.require(digest(work.results[check]) == digest(schedule.expected()))
            proof = work.add('ozma-sdk', schedule.CI, schedule.scope(),
                             lambda: schedule.capture(repo, folder), parents=[check, key])
            if proof not in work.results:
                return
            result['schedule'] = dict(record=proof, check=check, revision=schedule.FIX, **work.results[proof])
        stages['integration_results'] = result


def audit(state, graph, stages, queue, read):
    folder = state / 'sdk-integration-results'
    snapshot = graph['snapshot_digest']
    if snapshot not in TRACKING_SNAPSHOTS or not folder.is_dir():
        if 'integration_results' in stages or 'integration_results' in queue:
            raise ValueError('unsupported integration evidence')
        return
    if folder.resolve() != folder:
        raise ValueError('indirect integration evidence')
    member, = [m for m in graph['members'] if m['id'] == 'ozma-sdk']
    result = reconcile(Path(member['root']), folder)
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=snapshot, inputs=digest(scope()), parents={}))
    if snapshot == V80 and stages.get('integration_results', {}).get('record') == '6b8022028097da3c2cabf16d567c30eb4bf48fc41da8e39852aaa03cd76b01e0':
        prior = scope()
        prior[1] = '5d96159464df6707c1e0b7a53462302fed3d832620565e38fd3a36d524dc9c99'
        key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=snapshot, inputs=digest(prior), parents={}))
    row = read(key, KIND)
    expected = dict(record=key, **result)
    if (folder / (schedule.FIX + '.json')).exists():
        expected['schedule'] = schedule.audit(Path(member['root']), folder, snapshot, key, digest(result), read)
    if (digest(row['scope']) != key or digest(row['result']) != row['digest'] or row['digest'] != digest(result)
            or any(digest(source['integration_results']) != digest(expected)
                   for source in (stages, queue))):
        raise ValueError('changed SDK integration result')
