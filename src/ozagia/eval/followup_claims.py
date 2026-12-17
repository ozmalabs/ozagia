"""Replay reviewed test-count claims against competing local tool results."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re

from ozagia.eval.lookup_binding import LookupGraph
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN
from ozagia.harness.native import http_json, read_api_key
from ozagia.harness.structured_output import loads_model_json


_ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
_COUNT = r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)'
_PASSED = re.compile(
    rf'(?<![\w.,+-])(?P<count>{_COUNT})(?:[ \t]+(?:out[ \t]+)?of[ \t]+{_COUNT})?'
    r'(?:[ \t]+tests?)?[ \t]+passed\b',
    re.IGNORECASE,
)
_SUITE = re.compile(r'^[ \t]*Suite[ \t]+(?P<name>[\w.-]+):[ \t]*(?P<summary>.+)$', re.IGNORECASE)


def passed_counts(text):
    return {int(value.replace(',', '')) for value in _PASSED.findall(_ANSI.sub('', text))}


def count_scopes(text, count):
    """Return explicit suite names, or None for a count on an unlabeled line."""
    scopes = set()
    for line in _ANSI.sub('', text).splitlines():
        if count in passed_counts(line):
            match = _SUITE.fullmatch(line)
            scopes.add(match['name'].casefold() if match and count in passed_counts(match['summary']) else None)
    return scopes


def captured_results(case):
    """Yield the captured result line and payload, including retained window anchors."""
    for receipt in case.get('receipts', []):
        if 'payload' in receipt:
            yield receipt['result_line'], receipt['payload']
    for entry in case['intervening']:
        if entry['kind'] == 'tool_result':
            yield entry['line'], entry['payload']


def count_coverage(packet):
    """Measure parser coverage and candidate multiplicity without assigning labels."""
    totals = Counter(dict.fromkeys(('no_matches', 'one_match', 'multiple_matches',
                                   'mentions_with_explicit_suite', 'mentions_with_suite_evidence'), 0))
    for case in packet['candidates']:
        totals['followups'] += 1
        counts = passed_counts(case['followup'])
        totals['followups_with_detected_counts'] += bool(counts)
        totals['distinct_count_mentions_per_followup'] += len(counts)
        outputs = {line: payload['content'] for line, payload in captured_results(case)
                   if isinstance(payload.get('content'), str)}
        observed = {line: passed_counts(text) for line, text in outputs.items()}
        for count in counts:
            matches = [line for line, values in observed.items() if count in values]
            totals['multiple_matches' if len(matches) > 1 else 'one_match' if matches else 'no_matches'] += 1
            totals['mentions_with_explicit_suite'] += bool(count_scopes(case['followup'], count) - {None})
            totals['mentions_with_suite_evidence'] += any(count_scopes(outputs[line], count) - {None} for line in matches)
    return dict(totals)


def candidates_by_id(packet):
    candidates = {case['id']: case for case in packet['candidates']}
    if len(candidates) != len(packet['candidates']):
        raise ValueError('packet contains duplicate follow-up IDs; regenerate the review packet')
    return candidates


def review_form(packet):
    """Prepare an independent review form without earlier labels or matcher output."""
    return {
        'instructions': [
            'Read the follow-up and its captured context. Select each concrete claim about a tool result.',
            'Set disposition to reviewed or out-of-scope. Copy the exact claim text from the follow-up.',
            'Label each claim unique, multiple, unresolved, or unrelated to the captured results.',
            'Give result line numbers and short supporting quotes. For unresolved claims, explain missing or conflicting evidence.',
            'If there is no result claim, mark the candidate out-of-scope. Do not choose a result based on recency alone.',
        ],
        'candidates': [
            dict(case=case_id, disposition=None, claims=[])
            for case_id in candidates_by_id(packet)
        ],
        'claim_template': dict(text='', binding=None, result_lines=[], evidence='', notes=''),
    }


def reviewed_claims(packet, form):
    candidates = candidates_by_id(packet)
    reviewed = {}
    for row in form['candidates']:
        case_id = row['case']
        if case_id not in candidates or case_id in reviewed:
            raise ValueError(f'unknown or repeated candidate: {case_id}')
        case = candidates[case_id]
        disposition = row['disposition']
        claims = row['claims']
        if disposition not in ('reviewed', 'out-of-scope') or bool(claims) != (disposition == 'reviewed'):
            raise ValueError(f'incomplete or inconsistent review for {case_id}')
        available = {receipt['result_line'] for receipt in case.get('receipts', [])}
        available.update(event['line'] for event in case['intervening'] if event['kind'] == 'tool_result')
        labels = {}
        for claim in claims:
            text = claim['text']
            binding = claim['binding']
            lines = claim['result_lines']
            if not text.strip() or text not in case['followup'] or text in labels:
                raise ValueError(f'claim must be a distinct verbatim quote in {case_id}')
            if any(type(line) is not int or line not in available for line in lines) or len(set(lines)) != len(lines):
                raise ValueError(f'claim has invalid result lines in {case_id}')
            valid = (binding == 'unique' and len(lines) == 1
                     or binding == 'multiple' and len(lines) > 1
                     or binding in ('unresolved', 'unrelated'))
            if not valid or not (claim.get('evidence') or claim.get('notes') or '').strip():
                raise ValueError(f'claim needs a valid binding and supporting rationale in {case_id}')
            labels[text] = dict(binding=binding, result_lines=sorted(lines))
        reviewed[case_id] = dict(disposition=disposition, claims=labels)
    if reviewed.keys() != candidates.keys():
        raise ValueError('review must cover every candidate in the packet')
    return reviewed


def compare_reviews(packet, left, right):
    """Compare exact claim spans; leave alignment and adjudication to reviewers."""
    first, second = reviewed_claims(packet, left), reviewed_claims(packet, right)
    rows = []
    for case_id, a in first.items():
        b = second[case_id]
        shared = a['claims'].keys() & b['claims'].keys()
        rows.append(dict(
            case=case_id, disposition_agrees=a['disposition'] == b['disposition'],
            only_first=sorted(a['claims'].keys() - shared), only_second=sorted(b['claims'].keys() - shared),
            agreed={text: a['claims'][text] for text in sorted(shared) if a['claims'][text] == b['claims'][text]},
            disagreements={text: [a['claims'][text], b['claims'][text]] for text in sorted(shared)
                           if a['claims'][text] != b['claims'][text]},
        ))
    return dict(rows=rows, agreed_claims=sum(len(row['agreed']) for row in rows),
                shared_claims=sum(len(row['agreed']) + len(row['disagreements']) for row in rows))


def replay_agreements(packet, left, right, *, consult=None, scope_suites=False):
    comparison = compare_reviews(packet, left, right)
    followups = {case['id']: case['followup'] for case in packet['candidates']}
    claims = []
    skipped = []
    for row in comparison['rows']:
        for text, label in row['agreed'].items():
            counts = passed_counts(text)
            binding = label['binding']
            if (binding not in ('unique', 'unresolved') or len(counts) != 1
                    or not counts <= passed_counts(followups[row['case']])):
                skipped.append(dict(case=row['case'], text=text, binding=binding))
                continue
            claims.append(dict(case=row['case'], text=text, passed=next(iter(counts)),
                               result_line=label['result_lines'][0] if binding == 'unique' else None))
    return dict(comparison=comparison, skipped=skipped,
                replay=replay(packet, {'claims': claims}, consult=consult, scope_suites=scope_suites))


def replay(packet, review, *, consult=None, scope_suites=False):
    candidates = candidates_by_id(packet)
    graph = LookupGraph() if review['claims'] else None
    rows = []
    for claim in review['claims']:
        case = candidates[claim['case']]
        count = claim['passed']
        if count not in passed_counts(case['followup']):
            raise ValueError(f"reviewed count is absent from follow-up {case['id']}")
        scope = dict(target=str(count), workspace=case['id'], revision='captured', inventory='intervening-results')
        receipts = []
        suite = None
        ambiguous_suite = False
        if scope_suites and 'text' in claim:
            scopes = count_scopes(claim['text'], count)
            ambiguous_suite = len(scopes) > 1
            if len(scopes) == 1:
                suite = next(iter(scopes))
        unknown_scope_lines = set()
        latest = None
        for line, payload in captured_results(case):
            latest = line if latest is None else max(latest, line)
            output = payload.get('content')
            if not isinstance(output, str):
                continue
            values = passed_counts(output)
            if suite is not None and count in values:
                scopes = count_scopes(output, count)
                if suite not in scopes:
                    values.remove(count)
                    if None in scopes:
                        unknown_scope_lines.add(line)
            receipts.extend(dict(scope, target=str(value), reviewed=True, line=line) for value in values)
        receipt = graph.bind(scope, receipts)
        bound = receipt['line'] if receipt and not (ambiguous_suite or unknown_scope_lines) else None
        matching_lines = sorted({item['line'] for item in receipts if item['target'] == str(count)})
        row = dict(case=case['id'], **({'text': claim['text']} if 'text' in claim else {}),
                   passed=count, selected_line=bound,
                   expected_line=claim['result_line'], correct=bound == claim['result_line'],
                   matching_lines=matching_lines,
                   latest_line=latest, latest_correct=latest == claim['result_line'],
                   intervening_results=sum(entry['kind'] == 'tool_result' for entry in case['intervening']),
                   results_with_counts=len({receipt['line'] for receipt in receipts}))
        if scope_suites:
            row.update(suite=suite, ambiguous_suite=ambiguous_suite, unknown_scope_lines=sorted(unknown_scope_lines))
        if consult is not None:
            counts_by_line = {}
            for item in receipts:
                counts_by_line.setdefault(item['line'], []).append(int(item['target']))
            lines = sorted(counts_by_line)
            evidence = {str(i): sorted(counts_by_line[line]) for i, line in enumerate(lines, 1)}
            answer, usage = consult(count, evidence)
            valid = answer is None or isinstance(answer, str) and answer in evidence
            selected = lines[int(answer) - 1] if valid and answer is not None else None
            row.update(model_line=selected, model_valid=valid, model_usage=usage,
                       model_correct=valid and selected == claim['result_line'], delegated=bound is None)
            row['combined_correct'] = row['model_correct'] if row['delegated'] else row['correct']
        rows.append(row)
    result = dict(rows=rows, correct=sum(row['correct'] for row in rows),
                  latest_correct=sum(row['latest_correct'] for row in rows), total=len(rows))
    result['graph_outcomes'] = dict(
        correct_bindings=sum(row['correct'] and row['selected_line'] is not None for row in rows),
        correct_open=sum(row['correct'] and row['selected_line'] is None for row in rows),
        wrong_bindings=sum(not row['correct'] and row['selected_line'] is not None for row in rows),
        needless_open=sum(not row['correct'] and row['selected_line'] is None for row in rows),
    )
    if consult is not None:
        result['model_comparison'] = {}
        for arm, consulted, field in (('qwen', rows, 'model_correct'),
                                      ('graph_then_qwen', [row for row in rows if row['delegated']], 'combined_correct')):
            result['model_comparison'][arm] = dict(
                correct=sum(row[field] for row in rows), consultations=len(consulted),
                **{key: (sum(row['model_usage'][key] for row in consulted)
                         if all(type(row['model_usage'].get(key)) is int for row in consulted) else None)
                   for key in ('prompt_tokens', 'completion_tokens')},
            )
    return result


def model_consult(count, evidence, *, base_url, key):
    reply = http_json('POST', base_url.rstrip('/') + '/chat/completions', api_key=key, body={
        'model': DEFAULT_QWEN, 'temperature': 0, 'max_tokens': 64,
        'chat_template_kwargs': {'enable_thinking': False}, 'messages': [
            {'role': 'system', 'content': 'Choose the unique receipt containing the claimed passed-test count. '
             'If none or more than one matches, leave it open. Return JSON {"receipt": "label"} '
             'or {"receipt": null}.'},
            {'role': 'user', 'content': json.dumps(dict(passed=count, receipts=evidence))},
        ],
    }, timeout_s=60, attempts=1, allow_redirects=False, allow_proxies=False)
    try:
        answer = loads_model_json(reply['choices'][0]['message']['content'])
    except (TypeError, ValueError):
        answer = None
    return answer.get('receipt', False) if isinstance(answer, dict) else False, reply.get('usage') or {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packet', type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('review', nargs='?', type=Path)
    mode.add_argument('--review-form', type=Path, help='write a private blank review form for this packet')
    mode.add_argument('--count-coverage', action='store_true', help='report aggregate count coverage without labels')
    mode.add_argument('--compare-reviews', nargs=3, type=Path, metavar=('FIRST', 'SECOND', 'OUTPUT'),
                      help='compare two completed forms and write a private disagreement report')
    mode.add_argument('--replay-agreements', nargs=3, type=Path, metavar=('FIRST', 'SECOND', 'OUTPUT'),
                      help='score agreed single-count claims and write a private report')
    parser.add_argument('--live', action='store_true', help='include a Qwen comparison on agreed claims')
    parser.add_argument('--scope-suites', action='store_true',
                        help='require matching explicit suite labels when the reviewed quote names a suite')
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--api-key-file', type=Path)
    args = parser.parse_args()
    if args.live and (not args.replay_agreements or os.environ.get('OZAGIA_EVAL_LIVE') != '1'):
        parser.error('--live requires --replay-agreements and OZAGIA_EVAL_LIVE=1')
    if args.scope_suites and (args.live or args.compare_reviews or args.review_form):
        parser.error('--scope-suites is for offline replays only')
    packet = json.loads(args.packet.read_text())
    if args.count_coverage:
        print(json.dumps(count_coverage(packet), indent=2))
        return
    review_paths = args.compare_reviews or args.replay_agreements
    if args.review_form or review_paths:
        if review_paths:
            first, second, destination = review_paths
            if first.samefile(second):
                parser.error('provide two separate review files')
            left, right = json.loads(first.read_text()), json.loads(second.read_text())
            if args.replay_agreements:
                consult = None
                if args.live:
                    key = (read_api_key(file=args.api_key_file) if args.api_key_file else
                           os.environ.get('OZAGIA_LIVE_API_KEY'))

                    def consult(count, evidence):
                        return model_consult(count, evidence, base_url=args.base_url, key=key)

                result = replay_agreements(packet, left, right, consult=consult, scope_suites=args.scope_suites)
            else:
                result = compare_reviews(packet, left, right)
        else:
            destination = args.review_form
            result = review_form(packet)
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as output:
            json.dump(result, output, indent=2)
        return
    print(json.dumps(replay(packet, json.loads(args.review.read_text()), scope_suites=args.scope_suites), indent=2))


if __name__ == '__main__':
    main()
