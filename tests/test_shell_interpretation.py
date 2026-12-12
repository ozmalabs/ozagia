import json

from ozagia.eval.shell_corpus import codex_literal, transcript
from ozagia.eval.shell_interpretation import observation, replay, score


def test_codex_only_decodes_one_literal_call():
    assert codex_literal(r'const r = await tools.exec_command({cmd:"printf \"hello\"",workdir:"/tmp"}); text(r.output)') == {
        'cmd': 'printf "hello"', 'workdir': '/tmp',
    }
    assert not codex_literal('await tools.exec_command({cmd: buildCommand()})')
    assert not codex_literal('await tools.exec_command({cmd:"first"}); await tools.exec_command({cmd:"second"})')
    assert not codex_literal('await tools.exec_command({cmd:"first",cmd:"second"})')


def test_claude_corpus_joins_result_and_keeps_issue_order(tmp_path):
    from collections import Counter

    history = tmp_path / 'session.jsonl'
    history.write_text('\n'.join(map(json.dumps, [
        {'type': 'assistant', 'cwd': '/work', 'timestamp': 'start', 'message': {'content': [
            {'type': 'tool_use', 'name': 'Bash', 'id': 'a', 'input': {'command': 'git status'}},
            {'type': 'tool_use', 'name': 'Bash', 'id': 'b', 'input': {'command': 'pytest'}},
        ]}},
        {'type': 'user', 'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': 'b', 'content': 'passed'},
            {'type': 'tool_result', 'tool_use_id': 'a', 'content': 'clean'},
        ]}},
    ])))
    a, b = transcript(history, 'claude', Counter())
    assert (a['command'], a['cwd'], a['timestamp'], a['result']['output']) == ('git status', '/work', 'start', 'clean')
    assert (b['command'], b['result']['output']) == ('pytest', 'passed')


def test_shell_projection_distinguishes_quoting_and_composition():
    assert observation('shell', "rg 'left && right' src") == (['shell:rg'], ['quoted-words', 'rg'])
    assert observation('shell', 'cd web && npm test 2>&1 | tail -50') == (
        ['shell:cd', 'shell:npm.test', 'shell:tail'],
        ['and-list', 'cd', 'merge-stderr', 'npm.test', 'pipeline', 'tail'],
    )
    assert observation('shell', 'cat "$(command)"') == ([], [])


def test_held_open_is_a_correct_outcome():
    assert score('open-target', 'open-target') == 'correct_held_open'
    assert score('verify', 'open-target') == 'needless_abstention'
    assert score('open-target', 'open-evidence') == 'wrong_open_assumption'
    assert score('open-target', 'verify') == 'unsupported_commitment'
    assert score('open-target', None) == 'unresolved'


def test_replay_separates_a_consultation_from_new_evidence(monkeypatch):
    class EmptyGraph:
        def __init__(self, reference, teaching=None):
            pass

        def propose(self, kind, text):
            return None, []

    class Model:
        def consult(self, kind, text):
            has_evidence = 'Clarification:' in text or text.startswith('Earlier context:')
            return ('verify' if has_evidence else 'open-target'), {'input_tokens': 42}

    monkeypatch.setattr('ozagia.eval.shell_interpretation.Graph', EmptyGraph)
    cases = [
        {'id': 'clarified', 'kind': 'prose', 'text': 'Check it.', 'intent': 'open-target',
         'follow_up': {'text': 'Verify legacy export.', 'intent': 'verify'}},
        {'id': 'context', 'kind': 'prose', 'text': 'Test the fix.', 'intent': 'open-target',
         'follow_up': {'earlier_context': 'The export fix is ready.', 'intent': 'verify'}},
    ]
    result = replay({}, {'teaching': [], 'held_out': cases}, Model())
    seed = result['summary']['seed']
    assert seed['initial']['outcomes'] == {'correct_held_open': 2}
    assert seed['new_evidence']['outcomes'] == {'correct_interpretation': 2}
    assert seed['initial']['consultations'] == seed['new_evidence']['consultations'] == 2
