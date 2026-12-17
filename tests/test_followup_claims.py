import pytest

from ozagia.eval.followup_claims import compare_reviews, count_coverage, passed_counts, replay, replay_agreements, review_form


@pytest.mark.parametrize(('followup', 'count', 'outputs', 'expected'), [
    ('12 passed', 12, ['12 passed', '12 tests passed'], None),
    ('12 tests passed', 12, ['11 passed', '13 tests passed'], None),
    ('12 passed', 12, ['12 tests passed'], 1),
    ('12 tests passed', 12, ['12 passed'], 1),
    ('12 passed', 12, ['3 of 12 tests passed'], None),
    ('1,234 passed', 1234, ['\x1b[32m1234 passed\x1b[0m', '10 passed'], 1),
])
def test_exact_count_binding_boundaries(followup, count, outputs, expected):
    pytest.importorskip('substrate_rs._native')
    case = {'id': 'probe', 'followup': followup, 'intervening': [
        {'line': index, 'kind': 'tool_result', 'payload': {'content': content}}
        for index, content in enumerate(outputs, 1)
    ]}
    packet = {'candidates': [case]}
    review = {'claims': [{'case': 'probe', 'passed': count, 'result_line': expected}]}
    assert replay(packet, review)['rows'][0]['selected_line'] == expected


@pytest.mark.parametrize(('text', 'expected'), [
    ('1 test passed; 3 out of 12 tests passed in another suite', {1, 3}),
    ('12 tests did not pass; 13 tests failed', set()),
    ('1.2 passed; 1,23 passed; -12 passed', set()),
    ('12\npassed', set()),
])
def test_passed_count_wording(text, expected):
    assert passed_counts(text) == expected


def test_review_form_exports_no_previous_labels_or_prose():
    packet = {'candidates': [{'id': 'case', 'label': 'unique', 'followup': 'private prose'}]}
    assert review_form(packet)['candidates'] == [{'case': 'case', 'disposition': None, 'claims': []}]


def test_review_form_rejects_duplicate_candidate_ids():
    with pytest.raises(ValueError, match='duplicate follow-up IDs'):
        review_form({'candidates': [{'id': 'window'}, {'id': 'window'}]})


def test_count_coverage_includes_anchors_without_exporting_claims():
    packet = {'candidates': [dict(
        followup='Suite backend: 12 passed\n9 passed, 8 passed, 9 passed',
        receipts=[dict(result_line=1, payload={'content': 'Suite backend: 12 passed'})],
        intervening=[dict(kind='tool_result', line=2, payload={'content': '12 passed, 9 passed'})],
    )]}
    assert count_coverage(packet) == dict(
        followups=1, followups_with_detected_counts=1, distinct_count_mentions_per_followup=3,
        no_matches=1, one_match=1, multiple_matches=1,
        mentions_with_explicit_suite=1, mentions_with_suite_evidence=1,
    )


def test_replay_distinguishes_wrong_bindings_from_needless_open():
    pytest.importorskip('substrate_rs._native')
    cases = []
    claims = []
    for name, outputs, expected in [
        ('wrong-suite', ['Lint: 12 passed', 'Backend: 11 passed'], None),
        ('duplicate', ['Backend: 12 passed', 'Frontend: 12 passed'], 1),
        ('available', ['Backend: 12 passed', 'Frontend: 11 passed'], 1),
        ('absent', ['Backend: 11 passed'], None),
    ]:
        cases.append(dict(id=name, followup='Backend: 12 passed', intervening=[
            dict(kind='tool_result', line=index, payload={'content': text}) for index, text in enumerate(outputs, 1)
        ]))
        claims.append(dict(case=name, passed=12, result_line=expected))

    result = replay({'candidates': cases}, {'claims': claims})
    assert result['graph_outcomes'] == dict(correct_bindings=1, correct_open=1, wrong_bindings=1, needless_open=1)
    assert [row['matching_lines'] for row in result['rows']] == [[1], [1, 2], [1], []]


@pytest.mark.parametrize(('outputs', 'expected', 'unknown'), [
    (['Suite lint: 12 passed', 'Suite backend: 11 passed'], None, []),
    (['Suite Backend: 12 passed', 'Suite frontend: 12 passed'], 1, []),
    (['Suite Backend: 12 passed', '12 passed'], None, [2]),
    (['12 passed'], None, [1]),
    (['Suite Backend: 12 passed', 'Suite backend: 12 passed'], None, []),
])
def test_explicit_suite_scope_with_competing_receipts(outputs, expected, unknown):
    pytest.importorskip('substrate_rs._native')
    text = 'Suite backend: 12 passed'
    packet = {'candidates': [dict(id='case', followup=text, intervening=[
        dict(kind='tool_result', line=index, payload={'content': output})
        for index, output in enumerate(outputs, 1)
    ])]}
    review = {'claims': [dict(case='case', text=text, passed=12, result_line=expected)]}
    row, = replay(packet, review, scope_suites=True)['rows']
    assert row['correct']
    assert row['unknown_scope_lines'] == unknown


def test_replay_agreements_scores_only_supported_shared_labels():
    pytest.importorskip('substrate_rs._native')
    packet = {'candidates': [{
        'id': 'case', 'followup': '12 passed; 9 passed; 3 of 8 passed; checks succeeded.',
        'intervening': [{'kind': 'tool_result', 'line': 1, 'payload': {'content': '12 passed'}},
                        {'kind': 'tool_result', 'line': 2, 'payload': {'content': 'Other output'}}],
    }]}

    def form(line):
        return {'candidates': [dict(case='case', disposition='reviewed', claims=[
            dict(text=text, binding=binding, result_lines=lines, notes='review rationale')
            for text, binding, lines in [('12 passed', 'unique', [1]), ('9 passed', 'unique', [line]),
                                         ('8 passed', 'unresolved', []), ('checks succeeded', 'unrelated', [])]
        ])]}

    result = replay_agreements(packet, form(1), form(2))
    assert result['comparison']['agreed_claims'] == 3
    assert result['comparison']['shared_claims'] == 4
    assert [row['text'] for row in result['skipped']] == ['8 passed', 'checks succeeded']
    assert result['replay']['correct'] == result['replay']['total'] == 1
    assert result['replay']['latest_correct'] == 0


def test_model_comparison_projects_only_counts_and_charges_fallbacks():
    pytest.importorskip('substrate_rs._native')
    packet = {'candidates': [{
        'id': 'private-case', 'followup': '12 passed; 9 passed; 2 passed',
        'intervening': [{'kind': 'tool_result', 'line': 21, 'payload': {'content': 'private text: 12 passed'}},
                        {'kind': 'tool_result', 'line': 25, 'payload': {'content': 'private path: 2 passed'}},
                        {'kind': 'tool_result', 'line': 31, 'payload': {'content': '2 passed'}}],
    }]}
    requests = []

    def consult(count, evidence):
        requests.append((count, evidence))
        return {12: '1', 9: None, 2: 'invalid'}[count], {'prompt_tokens': 10, 'completion_tokens': 2}

    review = {'claims': [dict(case='private-case', passed=count, result_line=line)
                         for count, line in [(12, 21), (9, None), (2, None)]]}
    report = replay(packet, review, consult=consult)
    assert requests == [(count, {'1': [12], '2': [2], '3': [2]}) for count in (12, 9, 2)]
    assert report['model_comparison'] == {
        'qwen': dict(correct=2, consultations=3, prompt_tokens=30, completion_tokens=6),
        'graph_then_qwen': dict(correct=2, consultations=2, prompt_tokens=20, completion_tokens=4),
    }


def test_independent_reviews_keep_span_and_binding_disagreements_separate():
    packet = {'candidates': [{'id': 'case', 'followup': '12 passed. The other suite passed.', 'intervening': [
        {'kind': 'tool_result', 'line': 1}, {'kind': 'tool_result', 'line': 2},
    ]}]}

    def form(lines, extra=False):
        claims = [dict(text='12 passed', binding='unique', result_lines=lines, evidence='Test summary')]
        if extra:
            claims.append(dict(text='The other suite passed', binding='unresolved', result_lines=[],
                               notes='No named suite in the results'))
        return {'candidates': [dict(case='case', disposition='reviewed', claims=claims)]}

    result = compare_reviews(packet, form([1]), form([2], extra=True))
    assert result['shared_claims'] == 1
    assert result['agreed_claims'] == 0
    assert result['rows'][0]['only_second'] == ['The other suite passed']
    assert list(result['rows'][0]['disagreements']) == ['12 passed']
    with pytest.raises(ValueError, match='invalid result lines'):
        compare_reviews(packet, form([1]), form([3]))
    with pytest.raises(ValueError, match='incomplete'):
        compare_reviews(packet, form([1]), review_form(packet))
