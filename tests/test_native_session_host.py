"""Run this file as a separate application interpreter for each fixture lifetime."""

import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from ozagia.native_session_process import _ProcessServer, _RemoteService
from ozagia.native_sessions import _controller
from ozagia.native_sessions_fixture import connect


class _ReplacementServer(_ProcessServer):
    def __init__(self, root):
        # The dead host left its socket behind. Never seed over surviving inputs.
        (root / 'agent.sock').unlink()
        self.service = _RemoteService(root, self)
        self._start(None)


def _key(page, prefix):
    key, = [r['id'] for r in page['rows'] if r['id'].startswith(prefix + ':')]
    return key


def _application(root, phase):
    server = _ProcessServer(root) if phase == 'start' else _ReplacementServer(root)
    try:
        ui = _controller(connect(server))
        report = dict(host=os.getpid(), worker=server.process.pid)
        if phase == 'start':
            ui.open('start')
            running = ui.open(_key(ui.submit('Total ledger'), 'confirm'))
            ui.open(_key(running, 'checkpoint'))
        else:
            sid, = [r['id'] for r in ui.view()['rows'] if r['detail'].startswith('interrupted ·')]
            page = ui.open(sid)
            report['resume'] = any(r['id'] == 'resume' for r in page['rows'])
            if phase == 'restore':
                saved = json.loads((root / f'{sid}.json').read_text())['checkpoint']
                review = ui.open('resume')
                assert 'fresh read consent' in str(review)
                running = ui.open(_key(review, 'confirm'))
                allow = _key(running, 'allow')
                report['fresh'] = allow.split(':')[1]
                assert ui.open('allow:' + saved['turn']) == running
                with pytest.raises(ValueError, match='Consent expired'):
                    server.service.decide(sid, saved['turn'], True)
                assert server.call('events') == []
                ui.open(allow)
            else:
                ui.open('resume')  # replay the old row even though it should be hidden
                assert server.call('snapshot') is None
        report.update(session=ui.session, events=server.call('events'))
        print(json.dumps(report), flush=True)
        if phase == 'start':
            # No controller teardown or worker join. The worker sees control-pipe EOF.
            os.kill(os.getpid(), signal.SIGKILL)
    finally:
        server.close()


def _run(root, phase):
    result = subprocess.run([sys.executable, __file__, str(root), phase],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == (-signal.SIGKILL if phase == 'start' else 0), result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize('phase', ['restore', 'changed'])
def test_replace_application_after_checkpoint(phase):
    with TemporaryDirectory(prefix='sessions-') as directory:
        root = Path(directory).resolve()
        first = _run(root, 'start')
        path = root / (first['session'] + '.json')
        before = path.read_bytes()
        saved = json.loads(before)['checkpoint']
        turn = saved['turn']
        assert first['events'] == [['read', turn, 'ledger'], ['advance', turn, 'ledger', 0, 3, 0]]
        assert saved['cursor'] == 3 and saved['balance'] == 100
        source = root / 'ledger.txt'
        if phase == 'changed':
            source.write_text('1\n2\n')

        second = _run(root, phase)
        assert second['host'] != first['host'] and second['worker'] != first['worker']
        assert second['session'] == first['session']
        if phase == 'changed':
            assert not second['resume'] and second['events'] == []
            assert path.read_bytes() == before and source.read_text() == '1\n2\n'
        else:
            fresh = second['fresh']
            assert second['resume'] and fresh != turn
            assert second['events'] == [['read', fresh, 'ledger'], ['advance', fresh, 'ledger', 3, 6, 100]]
            result = json.loads(path.read_bytes())
            assert result['ledger_result'] == dict(source=turn, cursor=6, balance=155)
            assert result['turn_count'] == 2 and 'checkpoint' not in result
    assert not root.exists()


if __name__ == '__main__':
    _application(Path(sys.argv[1]), sys.argv[2])
