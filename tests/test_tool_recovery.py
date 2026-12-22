import json

import pytest

from ozagia.harness import coordinator, reasoning, tool_recovery as recovery


CALL = '''Inspecting the module.
<atem:function_calls>
<atem:invoke name="read.read">
<atem:parameter name="path">example.py</atem:parameter>
<atem:parameter name="limit">1</atem:parameter>
</atem:invoke>
</atem:function_calls>'''


@pytest.mark.parametrize('text', [CALL + CALL, CALL + ' extra', '```' + CALL, CALL[:-2],
                                  CALL.replace('read.read', 'shell'), CALL.replace('limit', 'path'),
                                  CALL.replace('limit', 'command'), CALL.replace('>1<', '>0<')])
def test_ambiguous_calls_refused(text):
    assert recovery.parse_read(text) is None


def test_scoped_read(tmp_path):
    args = recovery.parse_read(CALL)
    assert args == {'path': 'example.py', 'limit': 1}
    path = tmp_path / 'example.py'
    path.write_text('first\nsecond\n')
    assert recovery.local_read(tmp_path, (), args) is None
    args['path'] = str(path)
    result = json.loads(recovery.local_read(tmp_path, ['example.py'], args))
    assert result['lines'] == ['1: first'] and result['truncated']
    (tmp_path / 'indirect').symlink_to(path)
    for name in ('.env', 'indirect', '../example.py', 'private.key', '.git/config'):
        assert recovery.local_read(tmp_path, [name], {'path': name}) is None


def test_scoped_batch_refuses_duplicates_mixed_calls_and_partial_access(tmp_path):
    paths = ['example.py', 'other.py']
    for name in paths:
        (tmp_path / name).write_text('one\ntwo\n')
    second = CALL.split('\n', 1)[1].replace('example.py', 'other.py')
    batch = CALL + '\n' + second
    assert len(recovery.scoped_reads(tmp_path, paths, batch)) == 2
    assert not recovery.scoped_reads(tmp_path, paths[:1], batch)
    assert not recovery.scoped_reads(tmp_path, paths, batch + second)
    assert not recovery.scoped_reads(tmp_path, paths, batch.replace('read.read', 'edit', 1))
    assert not recovery.scoped_reads(tmp_path, paths, batch + batch)


@pytest.mark.parametrize('name,raw', [('edit', '{"filePath":"a"}'), ('shell', '{"path":"a"}'),
                                     ('read.read', '{"path":"a","path":"b"}'),
                                     ('read', '{"file_path":"a","path":"b"}'),
                                     ('read', '{"filePath":"a","command":"oops"}')])
def test_no_ambiguous_normalization(name, raw):
    assert recovery.structured_read(name, raw) is None


@pytest.mark.parametrize('mode', ['success', 'repeat', 'budget', 'failed', 'other', 'real_tool', 'length'])
def test_worker_continues_with_read_result(tmp_path, monkeypatch, mode):
    (tmp_path / 'example.py').write_text('SOURCE_SENTINEL\nsecret second line')
    prompts = []

    def turn(state, exe, options, prompt, emit, **kwargs):
        prompts.append(prompt)
        if len(prompts) == 1:
            state.session = 'ses_first'
            if mode == 'real_tool':
                emit('Tool', dict(name='read', status='completed', title='read'))
            emit('Ozagia', CALL)
            emit('Step', {'reason': 'length' if mode == 'length' else 'stop'})
            return int(mode == 'failed')
        assert state.session == 'ses_first' and 'SOURCE_SENTINEL' in prompt
        assert 'secret second line' not in prompt and not kwargs.get('fork')
        if mode == 'success':
            emit('Tool', dict(name='edit', status='completed', title='example.py'))
            emit('Ozagia', 'Done.')
        else:
            emit('Ozagia', CALL)
        emit('Step', {'reason': 'stop'})
        return 0

    monkeypatch.setattr(coordinator, 'run_turn', turn)
    model = 'other/model' if mode == 'other' else reasoning.GLIMMER
    worker = coordinator.Coordinator('stub', ['--model', model], lambda *_: None,
                                     coordinator.WorkerCancellation(), tmp_path)
    assignment = coordinator.Assignment('edit', 'edit example', 1 if mode == 'budget' else 4)
    _, status, _, key = worker.run(assignment, '', 'implementation', None, bounded=True,
                                   edit_paths=('example.py',), cwd=tmp_path)
    record = (tmp_path / (key + '.json')).read_text()
    assert 'SOURCE_SENTINEL' not in record
    assert len(prompts) == (2 if mode in {'success', 'repeat'} else 1)
    assert status == ('Reported' if mode == 'success' else 'Needs review')
    assert len(json.loads(record).get('recovered_reads', [])) == len(prompts) - 1
    incident = json.loads(record).get('incident')
    if mode == 'repeat':
        from ozagia.integrations.ozma._delta.delta_ledger import Ledger
        event, = Ledger(tmp_path / 'incidents.sqlite3').feed()
        assert incident == {'point': event['point'], 'reason': 'repeated-malformed-call'}
        assert json.loads(event['ref'])['satisfied'] is False
        assert 'SOURCE_SENTINEL' not in event['ref']
    else:
        assert incident is None
