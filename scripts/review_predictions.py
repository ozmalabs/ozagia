"""Pure comparison of structured review predictions with supplied observations."""

import json
import re
import time
from collections import Counter

from ozagia.eval.instruction_ir import extract_json


class _DuplicateKey(ValueError):
    pass


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKey(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def _decode_predictions(raw):
    if not isinstance(raw, str) or not raw.strip():
        return "missing", None
    decoder = json.JSONDecoder(object_pairs_hook=_unique_object)
    objects = []
    offset = 0
    try:
        while offset < len(raw):
            while offset < len(raw) and raw[offset] in " \t\r\n":
                offset += 1
            if offset == len(raw):
                break
            value, end = decoder.raw_decode(raw, offset)
            if isinstance(value, dict):
                objects.append(value)
            elif isinstance(value, list) and len(value) > 1 and all(isinstance(item, dict) for item in value):
                objects.extend(value)
            else:
                return "malformed", None
            offset = end
    except _DuplicateKey:
        return "malformed", None
    except (RecursionError, TypeError, ValueError):
        return "malformed", None
    if not objects:
        return "missing", None
    if len(objects) > 1:
        outcomes = [obj.get("outcome") for obj in objects]
        status = "contradictory" if len(set(map(repr, outcomes))) > 1 else "multiple"
        return status, None
    prediction = objects[0]
    if (set(prediction) != {"outcome", "line", "quote", "explanation"}
            or not _nonblank(prediction["outcome"])
            or type(prediction["line"]) is not int or prediction["line"] <= 0
            or not _nonblank(prediction["quote"])
            or not _nonblank(prediction["explanation"])):
        return "malformed", None
    return "present", prediction


def compare_prediction(raw_prediction, observed_outcome, numbered_lines):
    """Compare one raw JSON prediction with independent evidence.

    ``numbered_lines`` maps positive exact integer source line numbers to their
    literal text. Returned statuses report structure, outcome equality, and
    literal citation equality separately. No semantic judgment is attempted.
    """
    if not isinstance(numbered_lines, dict) or any(
        type(number) is not int or number <= 0 or not isinstance(text, str)
        for number, text in numbered_lines.items()
    ):
        raise ValueError("numbered_lines must map positive line numbers to strings")

    prediction_status, prediction = _decode_predictions(raw_prediction)
    observation_missing = not _nonblank(observed_outcome)
    if prediction_status != "present":
        outcome_status = prediction_status
        citation_status = prediction_status
    elif observation_missing:
        outcome_status = "missing_observation"
        citation_status = "unchecked"
    else:
        outcome_status = "match" if prediction["outcome"] == observed_outcome else "mismatch"
        source_line = numbered_lines.get(prediction["line"])
        citation_status = ("match" if source_line is not None
                           and prediction["quote"] in source_line
                           else "mismatch")

    return {
        "prediction_status": prediction_status,
        "outcome_status": outcome_status,
        "citation_status": citation_status,
        "observed_outcome_status": "missing" if observation_missing else "present",
        "prediction": prediction,
        "semantic_verdict": None,
        "approval": None,
    }


def normalize_prediction(raw, prompt=''):
    """Unwrap one known envelope without access to observations or source lines."""
    if not isinstance(raw, str) or len(raw) > 16384:
        return None
    text = raw.strip(' \r\n\t').replace('\r\n', '\n')
    header, _, body = text.partition('\n')
    if header in ('```json', '```') and body.endswith('\n```'):
        kind, candidate = 'fence', body[:-4]
    elif (re.fullmatch(r'Assignment: [A-Za-z0-9_./-]+', header)
          and prompt.partition('\n')[0] == 'First line exactly: ' + header):
        kind, candidate = 'assignment', body
    elif text.startswith('{') and 'outcome (string true, false or undefined)' in prompt.split('\n', 1)[0]:
        # Only this explicitly declared answer domain permits boolean spelling.
        try:
            obj = json.loads(text, object_pairs_hook=_unique_object)
        except (ValueError, RecursionError):
            return None
        if type(obj.get('outcome')) is not bool:
            return None
        obj['outcome'] = json.dumps(obj['outcome'])
        kind, candidate = 'boolean_label', json.dumps(obj)
    else:
        # Fixed single-line fields, not a general YAML parser. No type inference.
        fields = re.fullmatch(r'outcome: ([A-Za-z_][A-Za-z0-9_-]*)\nline: ([1-9][0-9]{0,8})'
                              r'\nquote: ([^\r\n]+)\nexplanation: ([^\r\n]+)', text)
        kind = 'fields'
        if not fields:
            fields = re.fullmatch(
                r'\*\*Outcome:\*\* ([A-Za-z_][A-Za-z0-9_-]*)\n\n?\*\*Line:\*\* ([1-9][0-9]{0,8})'
                r'\n\n?\*\*Quote:\*\* `([^`\r\n]+)`\n\n?\*\*Explanation:\*\* ([^\r\n]+)', text)
            if not fields:
                return None
            kind = 'markdown_fields'
        outcome, line, quote, explanation = fields.groups()
        if kind == 'fields' and quote.startswith('"'):
            try:
                quote = json.loads(quote)
            except ValueError:
                return None
        candidate = json.dumps(dict(outcome=outcome, line=int(line), quote=quote, explanation=explanation))
    # Ozagia extracts the first object. Review packets also require that the
    # entire payload is exactly one object, with no duplicate keys or suffix.
    status, checked = _decode_predictions(candidate)
    if status != 'present':
        return None
    prediction = extract_json(text if kind in ('assignment', 'fence') else candidate)
    if prediction != checked:
        return None
    return kind, json.dumps(prediction, sort_keys=True, allow_nan=False)


def score_prediction(raw, observed, lines, prompt=''):
    """Retain raw compliance; compare normalized JSON through the same checks."""
    strict = compare_prediction(raw, observed, lines)
    start = time.perf_counter_ns()
    repair = normalize_prediction(raw, prompt) if strict['prediction_status'] == 'malformed' else None
    effective = compare_prediction(repair[1], observed, lines) if repair else strict
    cost = time.perf_counter_ns() - start if strict['prediction_status'] == 'malformed' else 0
    return dict(normalization=repair[0] if repair else None, correction_ns=cost,
                **{k: v for k, v in strict.items() if k.endswith('_status')},
                **{'effective_' + k: v for k, v in effective.items() if k.endswith('_status')})


def prediction_profile(rows):
    """Summarize one route and workload. Missing observations never earn credit."""
    def joint(row, prefix=''):
        return row[prefix + 'outcome_status'] == row[prefix + 'citation_status'] == 'match'

    observed = [r for r in rows if r['observed_outcome_status'] == 'present']
    attempts = [r for r in rows if r['prediction_status'] == 'malformed']
    recovered = [r for r in rows if r['normalization']]
    seconds = sum(r['latency_s'] for r in rows)
    overhead = sum(r['correction_ns'] for r in attempts) / 1e9
    raw = sum(map(joint, observed))
    effective = sum(joint(r, 'effective_') for r in observed)
    return dict(total=len(rows), observed=len(observed), correction_attempts=len(attempts),
                recovered=len(recovered), recovered_joint=sum(joint(r, 'effective_') for r in recovered),
                by_method=Counter(r['normalization'] for r in recovered),
                strict_joint=raw, effective_joint=effective, correction_seconds=overhead,
                request_seconds=seconds, strict_seconds_per_joint=seconds / raw if raw else None,
                effective_seconds_per_joint=(seconds + overhead) / effective if effective else None)
