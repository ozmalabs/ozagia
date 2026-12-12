from pathlib import Path

import pytest

from ozagia.eval.process_effects import from_graph, parse_answer, replay, score


def test_only_one_supported_effect_or_open_assumption_can_be_returned():
    assert parse_answer('{"value":42}') == {'value': 42}
    assert parse_answer('{"value":true}') is None
    assert parse_answer('{"value":NaN}') is None
    assert parse_answer('{"open":"target","value":42}') is None
    assert score({'open': 'target'}, {'open': 'target'}) == 'correct_held_open'
    assert score({'open': 'target'}, {'value': 42}) == 'unsupported_commitment'


def test_effect_replay_counts_model_work_only_when_the_arm_uses_it():
    cases = [{'id': 'return', 'value': 42}, {'id': 'exit', 'open': 'evidence'}]

    def graph(case):
        return {'value': 42} if case['id'] == 'return' else None

    def model(case):
        answer = {'value': 42} if case['id'] == 'return' else {'open': 'evidence'}
        return answer, {'input_tokens': 10, 'output_tokens': 2}

    result = replay(cases, graph, model)['summary']
    assert result['model']['outcomes'] == result['ocelot']['outcomes']
    assert result['model']['consultations'] == 2
    assert result['ocelot']['consultations'] == 1
    assert result['ocelot']['input_tokens'] == 10


def test_observed_exit_is_not_a_function_effect():
    case = {'language': 'bash', 'source': "python -c 'def f(): return 42'",
            'question': 'What exit status did this process report?'}
    assert from_graph(case, {}, None, route_from_prose=True) == {'open': 'evidence'}


def test_prose_binding_preserves_case_and_does_not_guess_target():
    pytest.importorskip('substrate_rs._native')
    adapter = pytest.importorskip('domains.ast_to_term')
    root = Path(adapter.__file__).resolve().parents[1]
    reference = {'version': '1', 'facts': [], 'interpretations': {}}
    case = {'language': 'python', 'source': 'def Total():\n    return 42'}
    assert from_graph(dict(case, question='What does `Total()` return?'), reference, root,
                      route_from_prose=True) == {'value': 42}
    assert from_graph(dict(case, question='What does total() return?'), reference, root,
                      route_from_prose=True) == {'open': 'target'}
    assert from_graph(dict(case, question='What does it return?'), reference, root,
                      route_from_prose=True) is None
    assert from_graph(dict(case, question='What does `Total() return?'), reference, root,
                      route_from_prose=True) is None
