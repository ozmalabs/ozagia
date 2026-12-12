from ozagia.eval.search_fulfillment import facts
from ozagia.harness.search_fulfillment import evidence_lines, source_evidence, transaction_edit
from ozagia.harness.tools import tool_grep


def test_unique_search_supplies_exact_source_and_refuses_stale_lines(tmp_path):
    root = tmp_path.resolve()
    target = root / 'parcel.py'
    target.write_text('def parcel_label(weight):\n    return "amber"\n')
    search = tool_grep(root, {'pattern': 'def parcel_label'})
    evidence = source_evidence(root, search)
    assert 'parcel.py, complete file' in evidence
    assert '2:     return "amber"' in evidence
    target.write_text('def other_label(weight):\n    return "silver"\n')
    assert source_evidence(root, search) is None


def test_multiple_files_and_symlinks_are_not_used_for_fulfillment(tmp_path):
    root = tmp_path.resolve()
    a, b = root / 'a.py', root / 'b.py'
    a.write_text('def f():\n    return 1\n')
    b.write_text('def f():\n    return 2\n')
    assert source_evidence(root, tool_grep(root, {'pattern': 'def f'})) is None
    link = root / 'alias.py'
    link.symlink_to(a)
    assert source_evidence(root, f'Found 1 matches\n{link}:\n  Line 1: def f():') is None


def test_definition_excerpt_keeps_decorators_and_original_line_numbers(tmp_path):
    root = tmp_path.resolve()
    source = root / 'large.py'
    source.write_text('# unrelated\n' * 50 + '@decorator\ndef wanted():\n    return 9\n')
    result = tool_grep(root, {'pattern': 'def wanted'})
    assert source_evidence(root, result) is None
    evidence = source_evidence(root, result, definition_excerpt=True)
    assert 'lines 51–53; surrounding file omitted' in evidence
    assert '51: @decorator' in evidence
    assert '53:     return 9' in evidence
    assert '# unrelated' not in evidence


def test_facts_and_output_format_can_be_scored_separately():
    assert facts('Found it.\n```json\n[42, null]\n```', [42, None])
    assert not facts('```json\n[42]\n```\n```json\n[43]\n```', [42])
    assert not facts('[true]', [1])


def test_invalid_transaction_returns_no_applied_receipt(tmp_path):
    target = tmp_path / 'source.py'
    target.write_text('def f():\n    return 1\n')
    result = transaction_edit(tmp_path, {'path': 'source.py', 'oldString': 'return 1', 'newString': 'return ('})
    assert result['is_error']
    assert 'edit_receipt' not in result
    assert target.read_text() == 'def f():\n    return 1\n'


def test_focused_context_can_provide_a_match_inside_a_long_function(tmp_path):
    root = tmp_path.resolve()
    source = root / 'large.py'
    source.write_text('def f():\n' + '    pass\n' * 45 + '    return 123\n' + '    pass\n' * 45)
    result = tool_grep(root, {'pattern': 'return 123'})
    assert source_evidence(root, result, definition_excerpt=True) is None
    evidence = source_evidence(root, result, definition_excerpt=True, focused_context=True)
    assert 'match context, lines 42–54' in evidence
    assert evidence_lines(evidence)[0] == 'large.py'
    path, delivered = evidence_lines(f'Read file {source}, lines 47-47 of 92\n47:     return 123')
    assert path == str(source)
    assert delivered < evidence_lines(evidence)[1]
