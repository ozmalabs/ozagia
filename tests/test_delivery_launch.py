import json
import subprocess
import pytest
from ozagia.integrations.ozma import delivery_launch as launch


@pytest.mark.parametrize('fault',['none','partial','failed','pause','lost','conflict','replaced','held'])
def test_launch_once_then_offline_only(tmp_path, monkeypatch, fault):
    controls, objects, incoming, journal, output = [tmp_path/n for n in ('controls','objects','incoming','journal','output')]
    for d in (controls,objects,incoming,journal,output):
        d.mkdir(mode=0o700)
    sdk, source, base = ['a'*40,'b'*40,'c'*40]
    key = launch.delivery_selection.identity(sdk,source)
    folder = journal/key
    scope = folder/'work/delivery'
    lock = tmp_path/'capacity'
    lock.touch()
    template = tmp_path/'template.json'
    request = dict(controls=str(controls),lock=str(lock))
    template.write_text(json.dumps(request))
    (incoming/'proposed.json').write_text(json.dumps(dict(plan=dict(revision=sdk))))
    args = template,launch.digest(request),objects,incoming,'d'*40,journal,source,base,'dev/work',output
    calls = []
    monkeypatch.setenv('GH_TOKEN','test-only')
    first = dict(status='review_required',review_pin='pin',admission='admitted')
    proof = dict(key=key,review='pin',admission='admitted',submission=launch.digest({}),tests=17,records='records')

    def run(cmd, *, env, timeout, **kwargs):
        reader = cmd[3].endswith('delivery_follow')
        replay = '--replay-only' in cmd
        initial = not reader and not replay
        calls.append('reader' if reader else 'replay' if replay else 'initial')
        assert ('GH_TOKEN' in env)==initial and timeout>0
        if initial:
            assert not folder.exists()
            with pytest.raises(launch.sdk_events.ScopeBusy):
                launch.launch(*args)
            scope.mkdir(parents=True)
            if fault=='failed':
                return subprocess.CompletedProcess(cmd,1,b'')
            if fault=='held':
                (scope/'held.json').touch()
            for p in (folder/'start.json',folder/'submission.json',scope/'cycle.json',scope/'first.json',
                      scope/'restart.json',scope/'owner-return.json'):
                p.write_text('{}')
            (folder/'result.json').write_text(json.dumps(first))
        if reader:
            if fault=='pause':
                (controls/'PAUSE').touch()
            if fault=='conflict':
                proof['review']='different'
            if not (output/'comparison.json').exists():
                (output/'comparison.json').write_text(json.dumps(proof))
        if replay and fault=='replaced':
            (scope/'restart.json').write_text('{}')
        return subprocess.CompletedProcess(cmd,0,json.dumps(proof if reader else first).encode())

    monkeypatch.setattr(launch.subprocess,'run',run)
    if fault=='partial':
        folder.mkdir()
    if fault in ('none','lost'):
        result = launch.launch(*args)
        assert calls==['initial','reader','replay'] and not result['publication_authorized']
        if fault=='lost':
            (output/'comparison.json').unlink()
            with pytest.raises(PermissionError):
                launch.launch(*args)
            assert calls==['initial','reader','replay']
        else:
            before={p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
            assert launch.launch(*args)==result and calls==['initial','reader','replay','reader','replay']
            assert before=={p:p.stat().st_ctime_ns for p in tmp_path.rglob('*')}
    else:
        with pytest.raises(RuntimeError if fault=='failed' else PermissionError):
            launch.launch(*args)
        assert not (output/'launch.json').exists() and calls.count('initial')<=1
