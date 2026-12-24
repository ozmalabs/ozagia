import pytest
from ozagia.integrations.ozma import delivery_cycle as cycle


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
