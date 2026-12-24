import json
import pytest
from ozagia.integrations.ozma import merge_notice as notice


def payload():
    return dict(action='closed', number=170, pull_request=dict(merged=True),
                repository=dict(full_name='ozmalabs/ozagia'))


def test_notice_is_scoped(tmp_path):
    path = tmp_path / 'event'
    plan = dict(pull_request=170)
    assert not notice.notified(path, plan)
    for row in [None, [], {}, dict(payload(), action='opened'), dict(payload(), number=171),
                dict(payload(), repository=None), dict(payload(), pull_request=dict(merged=1)),
                dict(payload(), repository=dict(full_name='ozmalabs/ozma-sdk'))]:
        path.write_text(json.dumps(row))
        assert not notice.notified(path, plan)
    path.write_text(json.dumps(payload()))
    assert notice.notified(path, plan)


@pytest.mark.parametrize('fault', ['none', 'parents', 'tree', 'remote', 'moved', 'changed', 'failed', 'response', 'wrong_sha'])
def test_verified_import(tmp_path, monkeypatch, fault):
    path = tmp_path / 'notice'
    path.write_text(json.dumps(payload()))
    plan = dict(pull_request=170, base_branch=notice.BRANCH, base_revision='base', revision='head')
    current = 'base'
    writes = []
    response = fault in ('response', 'wrong_sha')
    revision = 'a'*40 if response else 'merge'
    if response:
        path.write_text(json.dumps(dict(merged=True,sha='b'*40 if fault=='wrong_sha' else revision)))
        assert not notice.notified(path, plan)

    def hosted(*args, merged, checkpoint):
        checkpoint()
        assert merged == 'capture'
        return dict(integration='matched', passed=fault != 'failed', merge=revision, tree='tree')

    def git(cmd, **kwargs):
        nonlocal current
        args = cmd[5:]
        if '--get-url' in args:
            return notice.URL.encode()
        if args[0] == 'ls-remote':
            return (('other' if fault == 'remote' else revision) + '\trefs/heads/' + notice.BRANCH).encode()
        if args[0] == 'fetch':
            assert args[-2:] == [notice.URL, revision] and '--no-write-fetch-head' in args
            if fault == 'moved':
                current = 'new'
            if fault == 'changed':
                path.unlink()
            return b''
        if args[0] == 'show':
            return b'merge head base tree' if fault == 'parents' else revision.encode()+b' base head tree'
        if args[0] == 'rev-parse':
            return b'other' if fault == 'tree' else b'tree'
        assert args == ['update-ref', '--no-deref', notice.REF, revision, 'base']
        writes.append(args)
        current = revision
        return b''

    monkeypatch.setattr(notice, 'hosted', hosted)
    monkeypatch.setattr(notice.subprocess, 'check_output', git)
    args = (tmp_path, None, 'pin', plan, 'capture', path, lambda: current)
    if fault in ('none','response'):
        notice.import_merge(*args, response=response)
        assert len(writes) == 1
    else:
        with pytest.raises(PermissionError):
            notice.import_merge(*args, response=response)
        assert not writes
