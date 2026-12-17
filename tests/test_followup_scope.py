import pytest

from ozagia.eval.followup_scope import (
    CapturedCall, CapturedReceipt, bind, bind_native_test_exit, call_kind, claim_provenance, file_output_syntax,
    provenance_coverage, pytest_syntax,
)


@pytest.mark.parametrize(('claim', 'receipts', 'expected'), [
    ('12 passed in 0.50s', {'a': '12 passed in 0.4s', 'b': '12 passed in 0.5s'}, 'b'),
    ('Suite unit: 12 passed', {'a': 'Suite UNIT: 12 passed', 'b': 'Suite browser: 12 passed'}, 'a'),
    ('12 passed in 0.5s', {'a': '12 passed in 0.5s', 'b': 'Archived note: 12 passed in 0.4s'}, None),
    ('12 passed in 0.5s', {'a': '12 passed in 0.5s', 'b': '12 passed'}, None),
    ('Suite unit: 12 passed', {'a': 'Suite unit: 12 passed', 'b': '12 passed'}, None),
    ('12 passed in 0.5s', {'a': '12 passed in 0.5s', 'b': '12 passed in 0.50s'}, None),
    ('12 passed in 0.5s after 8 passed in 0.4s', {'a': '12 passed in 0.5s'}, None),
    ('12 passed; setup took place in 0.5s', {'a': '12 passed in 0.5s'}, None),
])
def test_explicit_context_without_guessing(claim, receipts, expected):
    assert bind(claim, 12, receipts) == expected


def test_metadata_distinguishes_execution_from_identical_document_text():
    output = '12 passed in 0.5s'
    receipts = {'run': CapturedReceipt(output, 'c1'), 'doc': CapturedReceipt(output, 'c2')}
    calls = (CapturedCall('c1', 'test_execution'), CapturedCall('c2', 'document_read'))

    assert bind(output, 12, receipts, calls=calls, provenance='test_execution') == 'run'
    assert bind(output, 12, receipts, calls=calls, provenance='document_read') == 'doc'
    assert bind(output, 12, receipts, calls=calls) is None
    assert bind('11 passed', 12, receipts, calls=calls, provenance='test_execution') is None

    # The text can match even when the tool call is absent or its ID is ambiguous.
    assert bind(output, 12, receipts, calls=calls[:1], provenance='test_execution') is None
    conflicting = (*calls, CapturedCall('c2', 'test_execution'))
    assert bind(output, 12, receipts, calls=conflicting, provenance='test_execution') is None


def test_native_exit_binding_rejects_duplicate_ids_and_timed_out_runs():
    receipt = dict(runner='sandbox_python', suite='developer_unittest', exit_code=1, timed_out=False)
    record = dict(id='a', name='run_tests', input={}, test_run=receipt)
    assert bind_native_test_exit([{'tools': [record]}], exit_code=1) == 'a'
    assert bind_native_test_exit([{'tools': [record, dict(id='a', name='read')]}], exit_code=1) is None
    assert bind_native_test_exit([{'tools': [record, dict(record, id='b')]}], exit_code=1) is None
    timeout = dict(record, test_run=dict(receipt, timed_out=True))
    assert bind_native_test_exit([{'tools': [timeout]}], exit_code=1) is None


def test_provenance_projection_is_narrow_and_does_not_use_command_descriptions():
    assert call_kind('Bash', {'command': 'python3 -m pytest -q tests/test_unit.py'}) == 'test_execution'
    assert call_kind('Read', {'file_path': 'report.md'}) == 'document_read'
    for command in ('cat report.md', 'pytest | tail -5', 'pytest --help', 'pytest\necho finished'):
        assert call_kind('Bash', {'command': command, 'description': 'Run tests'}) is None
    assert claim_provenance('I reran the tests: 12 passed.', 12) == 'test_execution'
    assert claim_provenance('The saved report says 12 tests passed.', 12) == 'document_read'
    assert claim_provenance('The user said I reran the tests: 12 passed.', 12) is None
    assert claim_provenance('I reran the tests: 11 passed; the report says 12 passed.', 12) is None


def test_coverage_requires_one_preceding_call_with_matching_id():
    call = dict(kind='tool_call', line=1, payload=dict(toolCallId='a', toolName='run_tests'))
    result = dict(kind='tool_result', line=2, payload=dict(toolCallId='a', content='12 passed'))
    case = dict(followup='I ran the tests: 12 passed', intervening=[call, result])
    packet = {'candidates': [case]}
    assert provenance_coverage(packet)['mentions_with_both_cues'] == 1
    case['intervening'].append(dict(call, line=3))
    assert provenance_coverage(packet)['ambiguous_call_link'] == 1
    case['intervening'] = []
    case['receipts'] = [dict(result_line=2, payload=result['payload'])]
    assert provenance_coverage(packet)['missing_call_link'] == 1
    case['anchor_calls'] = [call]
    assert provenance_coverage(packet)['mentions_with_both_cues'] == 1
    case['anchor_calls'] = [dict(call, line=3)]
    assert provenance_coverage(packet)['nonpreceding_call_link'] == 1
    case['anchor_calls'] = [dict(call, payload=dict(toolCallId='a', toolName='Bash', args={'command': 'pytest | tail'}))]
    assert provenance_coverage(packet)['unsupported_call_kind'] == 1


@pytest.mark.parametrize(('command', 'expected'), [
    ('cd project && python3 -m pytest -q 2>&1 | tail -5', True),
    ('pytest -q; echo finished', True),
    ('.venv/bin/python -m pytest -q | tail -5', True),
    ('grep pytest report.md | tail -5', False),
    ('python3 -c "print(\'pytest\')"', False),
    ('pytest${suffix}', False),
    ('pytest && (', False),
])
def test_pytest_syntax_screens_literal_commands_only(command, expected):
    pytest.importorskip('tree_sitter_bash')
    assert pytest_syntax(command) is expected


@pytest.mark.parametrize(('command', 'expected'), [
    ('tail -n 12 logs/test.log | grep passed', True),
    ('cat report.txt | tail -5', True),
    ('head report.txt', True),
    ('tail -f report.txt', False),
    ('cat "$REPORT" | tail', False),
    ('pytest -q | tail -5', False),
    ('cat report.txt | grep passed another.txt', False),
    ('cat report.txt; pytest -q | tail -5', False),
])
def test_file_output_requires_one_literal_source(command, expected):
    pytest.importorskip('tree_sitter_bash')
    assert file_output_syntax(command) is expected
