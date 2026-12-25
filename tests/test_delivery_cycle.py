import pytest
import json
from hashlib import sha256
from ozagia.integrations.ozma import delivery_cycle as cycle

@pytest.mark.parametrize('code,body', [(1, 'private'), (0, ''), (2, ''), (2, '{"status":"held"}')])
def test_child_exit_precedes_json_decoding(code, body):
    import sys
    cmd = [sys.executable, '-IB', '-c', f'print({body!r});raise SystemExit({code})']
    if code == 2 and body:
        assert cycle.execute(cmd, False)[1:] == (2, body.encode()+b'\n')
    else:
        with pytest.raises(RuntimeError, match=f'exited {code} without a usable result') as error:
            cycle.execute(cmd, False)
        assert 'private' not in str(error.value)


@pytest.mark.parametrize('fault', ['none', 'binding', 'changed', 'replaced', 'approval', 'missing', 'held'])
def test_completed_readback_is_bound_to_original_cycle(tmp_path, fault):
    for name in ('operation', 'sdk/.ozagia', 'paired', 'captures'):
        (tmp_path / name).mkdir(parents=True)
    for name in ('owner-start', 'owner-transfer', 'owner-return', 'handoff-brief', 'publication'):
        (tmp_path / (name + '.json')).write_text('{}')
    packet = dict(head='head', base='base', source='source', sdk='sdk', tests=12, ownership_return={})
    first = dict(status='review_required', reused=False, stage={}, private_merge={}, suite={},
                 review_packet=packet, review_pin=cycle.digest(packet))
    second = dict(first, reused=True, **{k: {'reused': True} for k in ('stage', 'private_merge', 'suite')})
    raw, replay = (json.dumps(r).encode() for r in (first, second))
    (tmp_path / 'first.json').write_bytes(raw)
    (tmp_path / 'restart.json').write_bytes(replay)
    files = cycle.snapshot(tmp_path)
    summary = dict(packet, binding='request', status='review_required', files=len(files), inventory=cycle.digest(files),
                   first=sha256(raw).hexdigest(), second=sha256(replay).hexdigest(), review_pin=cycle.digest(packet),
                   approval=True if fault=='approval' else None, acceptance=None, publication_authorized=False,
                   dispatch_authorized=False, live_handover=False)
    (tmp_path / 'cycle.json').write_text(json.dumps(summary))
    if fault == 'changed':
        (tmp_path / 'operation/new').touch()
    if fault == 'replaced':
        replacement = tmp_path / 'replacement'
        replacement.write_text('{}')
        replacement.replace(tmp_path / 'owner-start.json')
    if fault == 'missing':
        (tmp_path / 'captures').rmdir()
    if fault == 'held':
        (tmp_path / 'held.json').write_text('{}')
    if fault == 'none':
        assert cycle.completed(tmp_path, 'request', lambda: None) == summary
    else:
        with pytest.raises((PermissionError, FileNotFoundError)):
            cycle.completed(tmp_path, 'other' if fault=='binding' else 'request', lambda: None)


@pytest.mark.parametrize('fault', ['none', 'extra', 'claim', 'suite', 'initial', 'dropped'])
def test_replay_changes_only_reuse_markers(fault):
    first = dict(status='review_required', reused=False, stage={}, private_merge={'reused': False},
                 suite={'passed': 5}, claim=12)
    second = dict(first, reused=True, stage={'reused': True}, private_merge={'reused': True},
                  suite={'passed': 5, 'reused': True})
    if fault == 'none':
        cycle.replayed(first, second)
        return
    if fault == 'initial':
        first['reused'] = True
    elif fault == 'dropped':
        del second['stage']
    else:
        second[fault] = 'changed'
    with pytest.raises(PermissionError):
        cycle.replayed(first, second)


def test_snapshot_does_not_follow_tracked_links(tmp_path):
    for name in ('operation/maintenance/stage/ozagia/docs/results', 'sdk/.ozagia', 'paired', 'captures'):
        (tmp_path / name).mkdir(parents=True)
    for name in ('owner-start', 'owner-transfer', 'owner-return', 'handoff-brief', 'publication', 'first'):
        (tmp_path / (name + '.json')).write_text('{}')
    link = tmp_path / 'operation/maintenance/stage/ozagia/docs/results/python'
    link.symlink_to(tmp_path / 'missing')
    before = cycle.snapshot(tmp_path)
    (tmp_path / 'missing').write_text('outside')
    assert cycle.snapshot(tmp_path) == before
    (tmp_path / 'captures/alias').symlink_to(link)
    with pytest.raises(PermissionError):
        cycle.snapshot(tmp_path)


def test_private_request_rebinds_output_and_source(tmp_path):
    values = {key: '/input/' + key for key in ('candidate', 'controller', 'controls', 'lock', 'packages',
                                              'route', 'gateway_packet', 'system')}
    values.update(private_merge='True', history_pin='x', evidence_pin='y', source='old', folder='old')
    for key in ('interaction', 'web_subject', 'extend_history', 'decoded_snapshot'):
        values[key] = ['/candidate', '/old', 'a', 'b', 'c']
    argv = cycle.arguments(values, tmp_path, tmp_path / 'src', 'a'*40, 'b'*40)
    assert argv[argv.index('--decoded-snapshot')+2] == str(tmp_path / 'captures')
    assert argv[argv.index('--folder')+1] == str(tmp_path / 'operation')
    assert argv[argv.index('--source')+1] == str(tmp_path / 'src')
    values['web_subject'][1] = '--source'
    with pytest.raises(PermissionError):
        cycle.arguments(values, tmp_path, tmp_path / 'src', 'a'*40, 'b'*40)
