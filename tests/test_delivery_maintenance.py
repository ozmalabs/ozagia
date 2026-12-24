import pytest

from ozagia.integrations.ozma import catalog_cursor as cursor, delivery_maintenance as maintenance
from ozagia.integrations.ozma.local_sdk_workers import SCOPE, ROLES, digest


@pytest.mark.parametrize('fault', ['none', 'approved', 'active', 'merge', 'branch', 'ci', 'held', 'steps'])
def test_delivery_binding(fault):
    row = dict(status='matched', vacant=fault != 'active', transitions=6, provider='local-mock',
               verified_tests=27, approval=True if fault == 'approved' else None, acceptance=None,
               dispatch_authorized=False, live_handover=False, head='head', tree='tree', merged='merge',
               main_steps=69, branch_steps=122)
    delivery = dict(head='head', tree='tree', ci=dict(revision='merge', verified=True, steps=69),
                    branch_checks=dict(revision='head', steps=122))
    if fault == 'merge':
        delivery['ci']['revision'] = 'other'
    if fault == 'branch':
        delivery['branch_checks']['revision'] = 'other'
    if fault == 'ci':
        delivery['ci']['verified'] = False
    if fault == 'held':
        row['status'] = 'held'
    if fault == 'steps':
        row['main_steps'] = 68
    if fault == 'none':
        maintenance.validate(row, delivery)
    else:
        with pytest.raises(PermissionError):
            maintenance.validate(row, delivery)


@pytest.mark.parametrize('fault', ['none', 'wrong_release', 'missing', 'generation', 'overlap', 'owner', 'receipt'])
def test_local_role_audit(fault):
    proofs, rows = [], []
    current = [('review', 1, None), ('writer', 2, None)]
    for role, generation in [('writer', 1), ('review', 1), ('writer', 2)]:
        agent = 'mock.' + role
        claim = dict(role=role, generation=generation, holder=dict(agent=agent), scope=SCOPE,
                     operations=[ROLES[role]], id=str(len(rows)), epoch=1, revision=1)
        proofs.append(dict(agent=agent, receipt=digest(claim), provider='local-mock', generation=generation,
                           dispatch_authorized=False, acceptance=None))
        rows.append(dict(agent=agent, role=role, action='acquire', result=claim))
        rows.append(dict(agent=agent, role=role, action='release',
                         result=dict(action='release', id=claim['id'], revision=1)))
    if fault == 'none':
        cursor.check_transitions(rows, current, proofs)
        return
    if fault == 'wrong_release':
        rows[1]['result']['id'] = '4'
    if fault == 'missing':
        rows.pop()
    if fault == 'generation':
        proofs[-1]['generation'] = 1
    if fault == 'overlap':
        rows[1], rows[2] = rows[2], rows[1]
    if fault == 'owner':
        current[-1] = ('writer', 2, 'busy')
    if fault == 'receipt':
        proofs[1]['receipt'] = proofs[0]['receipt']
    with pytest.raises(PermissionError):
        cursor.check_transitions(rows, current, proofs)


@pytest.mark.parametrize('fault', ['none', 'tree', 'parent', 'drift', 'empty', 'other', 'restore', 'receipts', 'control'])
def test_merged_catalog_rollback(tmp_path, monkeypatch, fault):
    revision = 'c' * 40
    tests = [cursor.TEST] + [str(i) for i in range(25)]
    storage = dict(status='passed', revision=revision, tests=[*cursor.RECEIPTS, *tests],
                   controls={'32': [] if fault == 'control' else cursor.RECEIPTS})
    if fault == 'receipts':
        storage['tests'][0] = 'other'
    calls = []

    def original(root, cmd, *args):
        if cmd == 'show' and args[0] == '-s':
            parent = 'd' * 40 if fault == 'parent' else cursor.REVISION
            tree = 'a' * 40 if fault == 'tree' else '950e79acc57d979088fa4bf911345a8444faf472'
            return f'{parent} {tree}'.encode()
        return b'prior' if args[0].startswith(cursor.REVISION) else b'clean'

    def run(mounts, modules, excluded, scratch, *, overlay):
        calls.append(overlay)
        assert modules == [cursor.MODULE] and not excluded
        assert (scratch / cursor.MODEL).read_bytes() == b'clean'
        failed = [cursor.TEST] if overlay or fault == 'restore' else []
        if fault == 'empty':
            failed = []
        if fault == 'other':
            failed = ['other']
        return dict(tests=tests, failed_tests=failed, failures=len(failed), count=26, excluded=[], errors=0)

    monkeypatch.setattr(cursor, 'original', original)
    monkeypatch.setattr(cursor.diagnostic_suite, 'run_suite', run)

    def current():
        return 'changed' if fault == 'drift' and calls else revision

    if fault == 'none':
        result = cursor.rollback(tmp_path, revision, current, storage)
        assert result['status'] == 'matched' and calls == [(cursor.MODEL, b'prior'), None]
    else:
        with pytest.raises(PermissionError):
            cursor.rollback(tmp_path, revision, current, storage)
