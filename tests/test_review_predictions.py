import json

import pytest

from scripts.review_predictions import compare_prediction


LINES = {12: "The observed state is complete, based on source data."}


def prediction(**changes):
    value = {"outcome": "complete", "line": 12,
             "quote": "observed state is complete", "explanation": "literal source evidence"}
    value.update(changes)
    return json.dumps(value)


def test_exact_outcome_and_literal_citation_matches_are_separate():
    result = compare_prediction(prediction(), "complete", LINES)
    assert result["prediction_status"] == "present"
    assert result["outcome_status"] == "match"
    assert result["citation_status"] == "match"
    assert result["semantic_verdict"] is None
    assert result["approval"] is None


def test_missing_prediction_and_observation_are_distinguished():
    assert compare_prediction("", "complete", LINES)["prediction_status"] == "missing"
    missing = compare_prediction(prediction(), None, LINES)
    assert missing["outcome_status"] == "missing_observation"
    assert missing["observed_outcome_status"] == "missing"
    assert missing["citation_status"] == "unchecked"


def test_mismatch_and_nonliteral_citation_are_reported_independently():
    result = compare_prediction(prediction(quote="state is missing"), "partial", LINES)
    assert result["outcome_status"] == "mismatch"
    assert result["citation_status"] == "mismatch"


@pytest.mark.parametrize("raw", [
    "```json\\n{}\\n```",
    '{"outcome":"a","outcome":"b","line":12,"quote":"q","explanation":"e"}',
    '{"outcome":"complete","line":12,"quote":"q","explanation":"e"} trailing',
    "not json",
])
def test_fences_duplicate_keys_and_malformed_json_are_rejected(raw):
    assert compare_prediction(raw, "complete", LINES)["prediction_status"] == "malformed"


@pytest.mark.parametrize('raw', ['[' + prediction() + ']', '\u00a0' + prediction(), '[' * 5000])
def test_requires_a_single_json_object_and_handles_excessive_nesting(raw):
    assert compare_prediction(raw, 'complete', LINES)['prediction_status'] == 'malformed'


def test_multiple_and_contradictory_objects_are_not_resolved_by_order():
    first = prediction()
    assert compare_prediction(first + " " + first, "complete", LINES)["prediction_status"] == "multiple"
    second = prediction(outcome="partial")
    result = compare_prediction(first + " " + second, "complete", LINES)
    assert result["prediction_status"] == "contradictory"
    assert result["prediction"] is None
    assert compare_prediction(f"[{first},{first}]", "complete", LINES)["prediction_status"] == "multiple"


@pytest.mark.parametrize("changes", [
    {"outcome": " "}, {"line": True}, {"line": 0}, {"quote": ""}, {"explanation": "\t"},
])
def test_required_prediction_fields_are_validated(changes):
    assert compare_prediction(prediction(**changes), "complete", LINES)["prediction_status"] == "malformed"


def test_literal_citation_checks_the_specified_numbered_line():
    assert compare_prediction(prediction(line=11), "complete", LINES)["citation_status"] == "mismatch"


def test_numbered_line_input_rejects_bool_keys():
    with pytest.raises(ValueError):
        compare_prediction(prediction(), "complete", {True: "text"})
