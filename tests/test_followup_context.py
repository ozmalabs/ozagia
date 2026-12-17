from ozagia.eval.followup_context import bind_summary, claim_fields, project, replay


def test_complete_summary_can_rule_out_a_conflicting_receipt():
    case = {'followup': '12 passed, 3 deselected', 'intervening': [
        {'kind': 'tool_result', 'line': 1, 'payload': {'content': '1 failed, 12 passed in 1.0s'}},
        {'kind': 'tool_result', 'line': 2, 'payload': {'content': '12 passed, 3 deselected'}},
    ]}
    claim, evidence = project(case, 12)
    assert bind_summary(claim, evidence) == 2

    case['intervening'][0]['payload']['content'] = '12 passed'
    claim, evidence = project(case, 12)
    assert bind_summary(claim, evidence) is None


def test_does_not_attach_shared_line_fields_to_a_specific_count():
    case = {'followup': 'Suite A: 12 passed; suite B: 16 passed, 3 deselected.', 'intervening': []}
    claim, evidence = project(case, 12)
    assert claim['accompanying'] == {}
    assert bind_summary(claim, evidence) is None


def test_explicit_parentheses_and_each_with_scope_companion_fields():
    text = 'Main passes (45 passed, 16 deselected). Task B has 48 passed.'
    assert claim_fields(text, 45) == {'deselected': 16}
    assert claim_fields(text, 48) == {}

    text = 'Task A has 48 passed and task B has 63 passed, each with 16 deselected. Task C has 45 passed.'
    assert claim_fields(text, 48) == {'deselected': 16}
    assert claim_fields(text, 63) == {'deselected': 16}
    assert claim_fields(text, 45) == {}
    assert claim_fields(text.replace('each with', 'with'), 48) == {}

    text = 'Main (45 passed, 16 deselected); Branch (45 passed, 3 deselected); Other 48 passed.'
    assert claim_fields(text, 45) == {}


def test_progress_event_does_not_bind_a_pass_count():
    case = {'followup': '12 passed so far', 'intervening': [
        {'kind': 'tool_result', 'line': 1, 'payload': {'content': '  ✓  12 [firefox] › example.spec.ts'}},
    ]}
    claim, evidence = project(case, 12)
    assert evidence[1]['progress_marker']
    assert bind_summary(claim, evidence) is None


def test_rule_first_calls_model_only_for_open_bindings():
    case = {'id': 'case', 'followup': '12 passed, 3 deselected\n10 passed', 'intervening': [
        {'kind': 'tool_result', 'line': 1, 'payload': {'content': '12 passed, 3 deselected'}},
        {'kind': 'tool_result', 'line': 2, 'payload': {'content': '10 passed'}},
    ]}
    baseline = {'rows': [dict(case='case', passed=count, expected_line=line, delegated=True)
                         for count, line in [(12, 1), (10, 2)]]}
    requests = []

    def consult(claim, evidence):
        requests.append(claim['passed'])
        return '1', {'total_tokens': 20}

    rows = replay({'candidates': [case]}, baseline, consult, rule_first=True)
    assert requests == [10]
    assert [row['used_model'] for row in rows] == [False, True]
    assert all(row['correct'] for row in rows)
