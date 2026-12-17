"""Replay open receipt bindings with projected test-result context."""
import argparse
import json
import os
from pathlib import Path
import re

from ozagia.eval.followup_claims import _ANSI, _COUNT, captured_results, passed_counts
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN
from ozagia.harness.native import http_json, read_api_key
from ozagia.harness.structured_output import loads_model_json


_FIELDS = re.compile(rf'(?<![\w.,+-])({_COUNT})[ \t]+(deselected|skipped|failed|errors?)\b', re.I)
_PROGRESS = re.compile(r'^\s*✓\s+([1-9][0-9]*)\s+\[[^\]\n]+\]\s+›', re.M)
_PYTEST_SUMMARY = re.compile(
    rf'[= \t]*{_COUNT} (?:passed|failed|skipped|deselected|errors?|warnings?)'
    rf'(?:, {_COUNT} (?:passed|failed|skipped|deselected|errors?|warnings?))*'
    r' in [0-9]+(?:\.[0-9]+)?s(?: \([0-9:]+\))?[= \t]*', re.I,
)
_SHARED_FIELDS = re.compile(
    rf'(?<![\w.,+-])(?P<left>{_COUNT}) passed and [\w #.-]+? has (?P<right>{_COUNT}) passed, each with '
    rf'(?P<fields>{_COUNT} (?:deselected|skipped|failed|errors?))(?=[.!?]|$)', re.I,
)
_PARENTHETICAL = re.compile(r'\(([^()\n]+)\)')


def fields(text):
    return {key.lower().removesuffix('s'): int(value.replace(',', '')) for value, key in _FIELDS.findall(text)}


def summary_fields(text):
    result = fields(text)
    if _PYTEST_SUMMARY.fullmatch(text):
        result = dict.fromkeys(('deselected', 'skipped', 'failed', 'error'), 0) | result
    return result


def claim_fields(text, count):
    if passed_counts(text) == {count}:
        return fields(text)
    scoped = [fields(group) for group in _PARENTHETICAL.findall(text) if passed_counts(group) == {count}]
    for match in _SHARED_FIELDS.finditer(text):
        counts = {int(match[key].replace(',', '')) for key in ('left', 'right')}
        if count in counts:
            scoped.append(fields(match['fields']))
    return scoped[0] if len(scoped) == 1 else {}


def project(case, count):
    claim_lines = [line for line in case['followup'].splitlines() if count in passed_counts(line)]
    text = claim_lines[0] if len(claim_lines) == 1 else ''
    progress = bool(re.search(r'\b(?:still going|so far|no final line yet)\b', text, re.I))
    claim = dict(passed=count, phase='progress' if progress else 'summary', accompanying=claim_fields(text, count))
    by_line = {}
    for line, payload in captured_results(case):
        output = payload.get('content')
        if not isinstance(output, str):
            continue
        output = _ANSI.sub('', output)
        summaries = [summary_fields(summary) if counts == {count} else {} for summary in output.splitlines()
                     if count in (counts := passed_counts(summary))]
        progress_marker = str(count) in _PROGRESS.findall(output)
        if summaries or progress_marker:
            by_line[line] = dict(summary_fields=summaries, progress_marker=progress_marker)
    return claim, by_line


def bind_summary(claim, evidence):
    """Bind only a unique summary that contains all explicit companion fields."""
    required = claim['accompanying']
    if claim['phase'] != 'summary' or not required:
        return None
    # A receipt missing a required field cannot be ruled out. An explicit
    # mismatch can, but only if every summary in that receipt contradicts it.
    possible = set()
    supported = set()
    for label, receipt in evidence.items():
        for summary in receipt['summary_fields']:
            if any(key in summary and summary[key] != value for key, value in required.items()):
                continue
            possible.add(label)
            if required.items() <= summary.items():
                supported.add(label)
    return next(iter(supported)) if len(possible) == 1 and supported else None


def replay(packet, baseline, consult=None, *, rule_first=False):
    cases = {case['id']: case for case in packet['candidates']}
    rows = []
    for row in baseline['rows']:
        if not row['delegated']:
            continue
        claim, by_line = project(cases[row['case']], row['passed'])
        lines = {str(index): line for index, line in enumerate(sorted(by_line), 1)}
        evidence = {label: by_line[line] for label, line in lines.items()}
        answer = bind_summary(claim, evidence) if rule_first or consult is None else None
        used_model = answer is None and consult is not None
        usage = {}
        if used_model:
            answer, usage = consult(claim, evidence)
        valid = answer is None or isinstance(answer, str) and answer in lines
        selected = lines.get(answer) if valid else None
        rows.append(dict(case=row['case'], claim=claim, evidence=evidence, selected_line=selected,
                          expected_line=row['expected_line'], valid=valid, used_model=used_model,
                          correct=valid and selected == row['expected_line'], usage=usage))
    return rows


def ask(claim, evidence, base_url, key):
    response = http_json('POST', base_url.rstrip('/') + '/chat/completions', api_key=key, body={
        'model': DEFAULT_QWEN, 'temperature': 0, 'max_tokens': 64,
        'chat_template_kwargs': {'enable_thinking': False}, 'messages': [
            {'role': 'system', 'content': 'Bind the claim to a unique receipt. Summary fields belong to rows '
             'with the claimed passed count. Match any accompanying claim fields in a single summary. '
             'A progress marker is a numbered passing Playwright event, not a final count; it can support '
             'a progress claim only. Leave ambiguous or unsupported claims open. '
             'Return JSON {"receipt": "label"} or {"receipt": null}.'},
            {'role': 'user', 'content': json.dumps(dict(claim=claim, receipts=evidence))},
        ],
    }, timeout_s=60, attempts=1, allow_redirects=False, allow_proxies=False)
    try:
        answer = loads_model_json(response['choices'][0]['message']['content'])
    except (TypeError, ValueError):
        answer = None
    return answer.get('receipt', False) if isinstance(answer, dict) else False, response.get('usage') or {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packet', type=Path)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--rule-first', action='store_true', help='consult the model only for unresolved summary bindings')
    args = parser.parse_args()
    if args.live and os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('--live requires OZAGIA_EVAL_LIVE=1')
    consult = None
    if args.live:
        key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')

        def consult(claim, evidence):
            return ask(claim, evidence, args.base_url, key)

    with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as output:
        rows = replay(json.loads(args.packet.read_text()), json.loads(args.baseline.read_text()), consult,
                      rule_first=args.rule_first)
        json.dump(dict(model=DEFAULT_QWEN if args.live else None, rule_first=args.rule_first, rows=rows), output, indent=2)


if __name__ == '__main__':
    main()
