import json

import pytest

from ozagia.integrations.ozma import delivery_readback as reader


@pytest.mark.parametrize('fault', ['none', 'tree', 'capture', 'held', 'pause', 'return', 'decision', 'before', 'follow'])
def test_coordinator_readback(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma.sdk_premerge import capacity_slot
    monkeypatch.setattr(reader, 'capacity_slot', lambda path, folder, controls, wait:
                        capacity_slot(path, folder, controls, False))

    def already_written(path, directories, guard, timeout):
        guard()
        assert path.is_file() and timeout == 3600

    monkeypatch.setattr(reader, 'wait_capture', already_written)
    scope, controls, folder = (tmp_path / k for k in ('scope', 'controls', 'folder'))
    comparison = folder / 'comparison'
    for path in (scope, controls, folder, scope/'operation', folder/'output', comparison):
        path.mkdir(mode=0o700)
    plan = tmp_path/'plan.json'
    lock = tmp_path/'heavy.lock'
    lock.touch()
    claim = dict(prior=100, successor=101, scope='work', overlap_denied=True, stale_denied=True)
    receipt = dict(returned_to=100, released_by=101, scope='work', successor_excluded=True)
    packet = dict(head='h', base='b', tree='t', claim=claim, ownership_return=receipt, status='review_required',
                  request_pin='r', result_pin='p', suite_pin='s', products_pin='d', publication_authorized=False,
                  live_handover=False, dispatch_authorized=False, acceptance=None, approval=None)
    metadata = dict(revision='h', base_revision='b')
    pin = reader.digest(metadata)
    plan.write_text(json.dumps(metadata))
    (scope/'first.json').write_text(json.dumps(dict(review_packet=packet, review_pin=reader.digest(packet))))
    (scope/'owner-return.json').write_text(json.dumps(receipt))
    checked = dict(plan_digest=pin, revision='h', capture_digest='c', ready_for_review=True, passed=True,
                   approval=None, acceptance=None, dispatch_authorized=False)
    (comparison/'comparison.json').write_text(json.dumps(checked))
    (folder/'output/capture.json').write_text(json.dumps(dict(checked, run_file='c-run.json', jobs_file='c-jobs.json')))

    def hosted(path, plan_pin, *, checkpoint, merged=None):
        checkpoint()
        if merged is None:
            return checked
        if fault == 'pause':
            (folder/'PAUSE').touch()
        return dict(checked, integration='matched', merge='a'*40, tree='other' if fault=='tree' else 't',
                    capture_digest='other' if fault=='capture' else 'c')

    monkeypatch.setattr(reader.supervised_ci, 'hosted', hosted)
    monkeypatch.setattr(reader.merge_response, 'hosted', hosted)
    monkeypatch.setattr(reader.merge_response, 'retained', lambda *a: 'pair')
    args = scope, controls, lock, folder, plan, pin, reader.digest(packet)
    response = comparison/'response.json'
    target = tmp_path/(pin+'-merge.json')
    if fault not in ('before', 'follow'):
        assert reader.readback(*args)['publication_authorized'] is False
    response.write_text(json.dumps(dict(merged=True, sha='a'*40)))
    if fault == 'held':
        (folder/'ci-hold.json').touch()
    if fault == 'return':
        (scope/'owner-return.json').write_text('{}')
    if fault == 'decision':
        (comparison/'review.json').write_text('{}')
    if fault in ('none', 'follow'):
        result = reader.readback(*args, follow=True) if fault == 'follow' else reader.readback(*args, response=response)
        before = reader.stamp(target), target.read_bytes()
        assert reader.readback(*args, follow=True) == result
        assert (reader.stamp(target), target.read_bytes()) == before
        assert result['integration']['tree'] == 't'
    else:
        with pytest.raises((PermissionError, FileNotFoundError)):
            reader.readback(*args, response=response)
        assert not target.exists() and not (comparison/'readback.json').exists()
