"""Review local failure events. Only explicit host policy can restore a known fix."""
import json
import os
from pathlib import Path
import re
import sqlite3

from ozagia.config import state_dir
from ozagia.core import incident_review as audit
from ozagia.edit import txn

PINS = {
    'ozma-sdk': ('3d32a3c6837f883d850032243a7c568ffca05f344888de0fd346b0822fb3a0f7',
                 'c4faac222e084e78e94c49bc8c1ceeb969abb98a75e9b951a53175c5d86a2cad'),
    'ozagia': ('a771244e4b91ad6f723a9ddc0806e454bd5ad33aeb428d16da63964c10bee8cf',
               '56e46891cd23111c8800d5da2ecf88a621acb8f87f992f576dc9e011e4d038d6'),
}
SIGNALS = {'ozma-sdk': 'test_delta_evolution.Evolution.test_delegation:missing-cryptography',
           'ozagia': 'sdk_range:deferred-import-failed'}


def unittest_event(project, head, run_id, result):
    """Translate a trusted local unittest result. Do not retain logs or traceback text."""
    if (type(result) is not dict or set(result) != {'count', 'passed', 'skips', 'errors', 'failures'}
            or any(type(result[k]) is not int or result[k] < 0 for k in ('count', 'failures'))
            or any(type(result[k]) is not list for k in ('skips', 'errors', 'passed'))
            or result['count'] != result['failures'] + sum(len(result[k]) for k in ('skips', 'errors', 'passed'))):
        raise ValueError('invalid local test result')
    if not result['errors'] and not result['failures']:
        return None
    prefix = 'test_delta_evolution.Evolution.test_'
    known = (project == 'ozma-sdk' and result['errors'] == [
        [prefix + 'delegation', "ModuleNotFoundError: No module named 'cryptography'"]]
        and result['passed'] == [prefix + 'history_and_replanning'] and result['count'] == 2)
    return dict(project=project, head=head, id=run_id, exit=1,
                signal=SIGNALS[project] if known else 'unclassified')


def blocked_reviews(summary):
    """Classify durable scheduler failures without invoking the failed callback."""
    reviews = {}
    for key, job in summary['jobs'].items():
        if job['status'] != 'blocked':
            continue
        site = job.get('diagnostic', {}).get('site') or {}
        reason = 'unclassified'
        if (job['project'], job['kind'], job.get('error'), site.get('module'), site.get('line'),
                site.get('sha256')) == ('ozma-media', 'media-combined-tests-v1', 'ValueError',
                                        'media_delivery.py', 180,
                                        '37fb7f69e5ef9fa998110fc718a6dfd53b891ac3cd9f9218a9bc2c199a9aa104'):
            reason = 'review_tree_mismatch: compare generated constructor order after JSON reload'
        reviews[key] = dict(reason=reason, evidence=audit.digest(job), outcome='hold', score=0,
                            retry=False, approval=None, dispatch_authorized=False)
    return dict(snapshot=summary['snapshot'], reviews=reviews, worklist=audit.digest(summary))


def _guard(root, state):
    if any(os.path.lexists(folder / name) for folder in (root, state) for name in ('STOP', 'PAUSE')):
        raise ValueError('local review paused or stopped')


def _source(root, path):
    target = root / path
    if target.resolve() != target or target.stat().st_nlink != 1:
        raise ValueError('indirect target')
    return txn.read_source(root, path, suffixes=('.py',), max_bytes=1_000_000, error_cls=ValueError)


def verify_sdk(root, source, guard):
    """Run the exact restored test against a pinned archive, never the local Python tree."""
    import io
    import tarfile
    import tempfile
    from ozagia.core import delta_order, migration_delivery

    rule = audit.RULES['ozma-sdk']
    raw = migration_delivery.original(root, 'archive', rule['good'], '--', 'python/ozma_sdk', rule['path'])
    if txn.sha256_bytes(raw) != '482617ff3d961b8c637473dee3a17a4ce6da5173435b7aa35883d00c3cdc72b8':
        raise ValueError('unexpected SDK verifier archive')
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if not all(m.isfile() or m.isdir() for m in archive):
                raise ValueError('indirect SDK archive member')
            archive.extractall(tmp, filter='data')
        path = Path(tmp) / rule['path']
        if path.read_bytes() != source.raw:
            raise ValueError('changed SDK test bytes')
        guard()
        minimum = delta_order.run_tests(Path(tmp), path, True)
        guard()
        enabled = delta_order.run_tests(Path(tmp), path, False)
    prefix = 'test_delta_evolution.Evolution.test_'
    delegate, history = prefix + 'delegation', prefix + 'history_and_replanning'
    expected = dict(count=2, passed=[history], skips=[[delegate, 'optional cryptography']], errors=[], failures=0)
    if (audit.digest(minimum) != audit.digest(expected)
            or audit.digest(enabled) != audit.digest(dict(expected, passed=[delegate, history], skips=[]))):
        raise ValueError('restoration regression failed')
    return dict(minimum=minimum, enabled=enabled, archive=txn.sha256_bytes(raw))


def signed(root, project, envelope, policy_path, sdk, *, repair=False, verify=False):
    """Consume a signed event under a separately supplied, short-lived local subscription."""
    import time
    from ozagia.core import consumer_intake, inventory_attestation

    root = audit.git._repository_root(root)
    _guard(root, state_dir(root))
    path = Path(policy_path).absolute()
    if path.resolve() != path or path.is_relative_to(root):
        raise ValueError('subscription must be outside the target checkout')
    raw = consumer_intake.load(path)
    if not raw:
        raise ValueError('missing failure subscription')
    policy = consumer_intake.parse(raw)
    if (type(policy) is not dict or set(policy) != {'scope', 'project', 'signer', 'key', 'root', 'valid_from',
                                                  'expires_at', 'points'}
            or policy['root'] != str(root) or policy['project'] != project
            or any(type(policy[k]) is not int for k in ('valid_from', 'expires_at'))
            or any(not isinstance(policy[k], str) or not re.fullmatch('[A-Za-z0-9_.:-]{1,128}', policy[k])
                   for k in ('scope', 'signer'))
            or not isinstance(policy['key'], str) or not re.fullmatch('[0-9a-f]{64}', policy['key'])
            or type(policy['points']) is not list or not policy['points']
            or any(not isinstance(p, str) or not re.fullmatch('[0-9a-f]{64}', p) for p in policy['points'])):
        raise ValueError('invalid failure subscription')
    started = time.time_ns() // 1_000_000_000

    def recheck():
        if (path.resolve() != path or consumer_intake.load(path) != raw
                or not 0 <= policy['valid_from'] <= started <= time.time_ns() // 1_000_000_000 < policy['expires_at']):
            raise ValueError('changed or expired failure subscription')

    recheck()
    event = inventory_attestation.verify(Path(sdk).absolute(), [envelope, policy['scope'], project,
                                         policy['signer'], policy['key']], failure=True)
    if event['id'] not in policy['points']:
        raise ValueError('unlisted failure point')
    recheck()
    return handle(root, project, event, repair=repair, verify=verify, recheck=recheck)


def handle(root, project, event, *, repair=False, verify=False, recheck=None):
    """Consume a local command exit. An event cannot supply a command, path or write flag."""
    if (type(verify) is not bool or (verify and (not repair or project != 'ozma-sdk'))
            or type(repair) is not bool or type(event) is not dict or set(event) != {'id', 'exit', 'head', 'project', 'signal'}
            or not isinstance(event['signal'], str) or not 0 < len(event['signal']) <= 128
            or event['project'] != project or type(event['exit']) is not int or not 1 <= event['exit'] <= 255
            or not isinstance(event['id'], str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', event['id'])
            or not isinstance(event['head'], str) or not re.fullmatch('[0-9a-f]{40}', event['head'])):
        raise ValueError('invalid local failure event')
    root = audit.git._repository_root(root)
    state = state_dir(root)
    if (state != root / '.ozagia' or state.resolve() != state
            or (state / 'edits/backups').resolve() != state / 'edits/backups'):
        raise ValueError('local state required')
    _guard(root, state)
    state.mkdir(mode=0o700, exist_ok=True)
    dbpath = state / 'incident-events.sqlite3'
    if any(os.path.lexists(p) and (p.is_symlink() or p.stat().st_nlink != 1 or not p.is_file())
           for p in [dbpath, *state.glob(dbpath.name + '-*')]):
        raise ValueError('indirect event database')
    rule = audit.RULES[project]
    path = rule['path']
    bad, good = PINS[project]
    head = event['head']
    identity = audit.digest([project, event['id']])
    binding = audit.digest([event, rule, bad, good, repair])
    db = sqlite3.connect(dbpath, timeout=5)
    try:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, binding TEXT, result TEXT)')
        db.execute('BEGIN IMMEDIATE')
        def current():
            _guard(root, state)
            if recheck is not None:
                recheck()
            if audit.git._resolve_commit(root, 'HEAD', 'head') != head:
                raise ValueError('stale failure event')

        def finish(result):
            if result['status'] not in ('restored_pending_tests', 'verified_restoration'):
                return result

            def guard():
                current()
                backup = Path(result['backup'])
                if (backup.parent != Path('edits/backups') or result['product'] != good or result['revision'] != rule['good']
                        or head != rule['bad'] or event['signal'] != SIGNALS[project] or result['event'] != identity
                        or _source(state, backup).sha256 != bad or _source(root, path).sha256 != good
                        or audit.git._git_required(root, ['diff', '--cached', '--name-only', '--no-ext-diff', head, '--', path])):
                    raise ValueError('changed restoration evidence')

            guard()
            if not verify or result['status'] == 'verified_restoration':
                return result
            tests = verify_sdk(root, _source(root, path), guard)
            guard()
            result.update(status='verified_restoration', tests=tests, acceptance=None, live_handover=False)
            db.execute('UPDATE events SET result=? WHERE id=?', (json.dumps(result), identity))
            db.commit()
            return result

        prior = db.execute('SELECT binding,result FROM events WHERE id=?', (identity,)).fetchone()
        if prior:
            current()
            if prior[0] != binding:
                raise ValueError('changed event retry')
            cached = json.loads(prior[1])
            if cached['status'] == 'preview' and (
                    _source(root, path).sha256 != bad or audit.git._git_required(
                        root, ['diff', '--cached', '--name-only', '--no-ext-diff', head, '--', path])):
                raise ValueError('changed preview evidence')
            return finish(cached)
        current()
        packet = audit.review(root, project, head + '..' + head)
        result = dict(event=identity, packet=packet, status='hold', approval=None, dispatch_authorized=False)
        if (event['signal'] == SIGNALS[project] and packet['after']['outcome'] == 'fail'
                and packet['after']['blob'] == bad):
            src = _source(root, path)
            if head == rule['bad'] and src.sha256 == bad and not audit.git._git_required(root, ['diff', '--cached', '--name-only',
                                                                       '--no-ext-diff', head, '--', path]):
                result.update(status='preview', expected=good)
        if repair and result['status'] == 'preview':
            verified = audit.calibrate(root, project)
            raw = audit.git._git_required(root, ['cat-file', 'blob', rule['good'] + ':' + path])
            text = raw.decode('utf-8')
            txn.check_base(src, bad, ValueError)
            if (verified['after']['blob'] != good or txn.sha256_bytes(txn.encode_text(src, text)) != good
                    or verified['before']['blob'] != bad or head != rule['bad']):
                raise ValueError('unbound repair')
            result['status'] = 'reconcile_required'
        db.execute('INSERT INTO events VALUES(?,?,?)', (identity, binding, json.dumps(result)))
        db.commit()
        if result['status'] == 'reconcile_required':
            current()
            backup = txn.write_source(root, src, text, error_cls=ValueError)
            readback = _source(root, path)
            current()
            if readback.sha256 != good or audit.inspect(project, readback.raw)[0] != 'pass':
                raise ValueError('repair requires reconciliation')
            result.update(status='restored_pending_tests', backup=str(Path(backup).relative_to(state)),
                          product=good, revision=rule['good'])
            db.execute('UPDATE events SET result=? WHERE id=?', (json.dumps(result), identity))
            db.commit()
            if verify:
                db.execute('BEGIN IMMEDIATE')
                return finish(json.loads(db.execute('SELECT result FROM events WHERE id=?', (identity,)).fetchone()[0]))
        return result
    finally:
        db.close()
