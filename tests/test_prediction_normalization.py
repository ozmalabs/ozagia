import json

import pytest

from scripts.review_predictions import normalize_prediction, prediction_profile, score_prediction

RAW = json.dumps(dict(outcome='returns', line=1, quote='return x', explanation='literal'))
FENCED = '```json\n' + RAW + '\n```'
FIELDS = 'outcome: returns\nline: 1\nquote: "return x"\nexplanation: literal'


@pytest.mark.parametrize('text', [FENCED, FENCED.replace('\n', '\r\n'), FIELDS])
def test_recovery_preserves_content_and_evidence(text):
    assert json.loads(normalize_prediction(text)[1]) == json.loads(RAW)
    row = score_prediction(text, 'raises', {1: 'return x'})
    assert row['prediction_status'] == 'malformed'
    assert row['effective_outcome_status'] == 'mismatch'
    assert row['effective_citation_status'] == 'match'
    assert score_prediction(text, 'returns', {})['effective_citation_status'] == 'mismatch'
    assert score_prediction(text, None, {})['effective_outcome_status'] == 'missing_observation'


def test_only_explicit_assignment_is_stripped():
    text = 'Assignment: Q/1\n' + RAW
    assert normalize_prediction(text, 'First line exactly: Assignment: Q/1\n...')[0] == 'assignment'
    assert normalize_prediction(text, 'First line exactly: Assignment: Q/2') is None
    assert score_prediction(RAW, 'returns', {})['normalization'] is None


@pytest.mark.parametrize('text', [FENCED + '\nextra', 'intro\n' + FENCED, FENCED + '\n' + FENCED,
                                  FENCED.replace(RAW, RAW + RAW), FENCED.replace('1', 'true'),
                                  FENCED.replace('{', '{"line":2,'), FIELDS + '\nline: 3',
                                  FIELDS.replace('1', '01'), FIELDS.replace('1', '1.0'),
                                  FIELDS.replace('x"', 'x'), FIELDS + 'x' * 16384])
def test_refuse_ambiguous_or_invalid_inputs(text):
    assert normalize_prediction(text) is None


def test_boolean_label_requires_explicit_domain():
    raw = RAW.replace('"returns"', 'true')
    assert normalize_prediction(raw) is None
    prompt = 'outcome (string true, false or undefined)'
    assert score_prediction(raw, 'true', {1: 'return x'}, prompt)['effective_outcome_status'] == 'match'
    assert normalize_prediction(raw.replace('true', '1'), prompt) is None


@pytest.mark.parametrize('sep', ['\n', '\n\n'])
def test_markdown_fields_preserve_literal_quote_and_wrong_answer(sep):
    text = sep.join(['**Outcome:** raises', '**Line:** 4', '**Quote:** `"name"`',
                     '**Explanation:** A `ValueError` occurs.'])
    row = score_prediction(text, 'returns', {4: 'key = "name"'})
    assert row['normalization'] == 'markdown_fields'
    assert row['effective_outcome_status'] == 'mismatch'
    assert json.loads(normalize_prediction(text)[1])['quote'] == '"name"'
    assert normalize_prediction(text + '\n**Outcome:** returns') is None
    assert normalize_prediction(text.replace('`"name"`', '"name"')) is None


def test_profile_charges_failures_without_counting_missing_evidence():
    rows = [dict(score_prediction(raw, outcome, {1: 'return x'}), latency_s=1)
            for raw, outcome in [(RAW, 'returns'), (FENCED, 'returns'), (FIELDS, 'raises'), (FENCED, None)]]
    profile = prediction_profile(rows)
    assert profile['observed'] == 3 and profile['recovered'] == 3
    assert profile['strict_joint'] == 1 and profile['effective_joint'] == 2
    assert profile['recovered_joint'] == 1 and profile['request_seconds'] == 4
    assert prediction_profile([])['effective_seconds_per_joint'] is None
