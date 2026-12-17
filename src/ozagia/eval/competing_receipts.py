"""Sample redacted shell receipt windows and replay exit questions with distractors."""
import argparse
from collections import Counter, defaultdict, deque
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from time import perf_counter

from ozagia.eval.followup_claims import passed_counts
from ozagia.eval.lookup_binding import BINDING_FIELDS, LookupGraph
from ozagia.eval.process_effects import consult, score
from ozagia.eval.process_receipts import receipt_shape
from ozagia.eval.shell_corpus import object_value
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN, Graph
from ozagia.harness.native import read_api_key


def window_sample(corpus, teaching, *, per_source=4, descriptions=False, for_review=False,
                  count_windows=False, excluded_sessions=(), min_count_receipts=2, allow_unframed=False,
                  review_source='kiro', cross_harness_review=False):
    """Keep only harness receipt boundaries; payloads and commands remain local."""
    teach_sessions = {row['session'] for row in teaching}
    teach_sessions.update(excluded_sessions)
    teach_projects = {row['project'] for row in teaching}
    cutoff = max(row['date'] for row in teaching)
    recent = defaultdict(lambda: deque(maxlen=3))
    candidates = defaultdict(dict)
    coverage = Counter()
    for index, line in enumerate(corpus):
        row = json.loads(line)
        source, session = row['source'], row['session']
        if source not in ('kiro', 'claude') or (for_review and source != review_source):
            continue
        window = recent[source, session]
        stamp, cwd = row.get('timestamp'), row.get('cwd')
        if (not isinstance(stamp, str) or not cwd or (not cross_harness_review and stamp[:10] <= cutoff)
                or session in teach_sessions or Path(cwd).name in teach_projects):
            window.clear()
            continue
        result = row.get('result') or {}
        output = result.get('output')
        if for_review and isinstance(output, list):
            output = result_text(output)
        lines = output.splitlines() if isinstance(output, str) else []
        frame = None
        if source == 'kiro' and len(lines) > 1 and lines[0] == 'Output:':
            match = re.fullmatch(r'Exit Code: (\d{1,3})', lines[-1])
            if match and int(match[1]) <= 255 and result.get('success') is (int(match[1]) == 0):
                frame = f'Output:\n[redacted output]\n{lines[-1]}'
        elif source == 'claude' and lines and result.get('is_error') is True:
            match = re.fullmatch(r'Exit code ([1-9]\d{0,2})', lines[0])
            if match and int(match[1]) <= 255:
                frame = f'{lines[0]}\n[redacted output]'
        unframed = (allow_unframed and for_review and count_windows
                    and isinstance(output, str) and type(result.get('line')) is int and result['line'] > 0)
        if frame is None and not unframed:
            window.clear()
            continue
        coverage[source + ('_eligible_frames' if frame is not None else '_eligible_unframed_results')] += 1
        _, code = receipt_shape(source, frame) if frame is not None else (None, None)
        description = row.get('model_description') or ''
        has_count = count_windows and bool(passed_counts(output))
        window.append((row['call_id'], frame, code, description, result.get('line'), has_count))
        if len(window) != 3 or len({entry[0] for entry in window}) != 3:
            continue
        middle = window[1][2]
        if count_windows:
            if sum(entry[5] for entry in window) < min_count_receipts:
                continue
        elif (not for_review and not middle) or not any(entry[2] != middle for entry in window):
            continue
        group = source
        case = dict(id=f'w{index}', source=source, frames=[entry[1] for entry in window], value=middle)
        if descriptions:
            names = [' '.join(entry[3].split()) for entry in window]
            if not all(names):
                continue
            # Compare aliases without writing the model's original descriptions into the fixture.
            aliases = [sha256(name.casefold().encode()).hexdigest() for name in names]
            ambiguous = aliases.count(aliases[1]) != 1
            if ambiguous and len({entry[2] for entry, alias in zip(window, aliases) if alias == aliases[1]}) < 2:
                continue
            group += '_ambiguous' if ambiguous else '_unique'
            order = sorted(range(3), key=lambda i: sha256(f'{index}:{i}'.encode()).digest())
            case = dict(id=case['id'], source=source, target=aliases[1],
                        receipts=[dict(alias=aliases[i], frame=window[i][1]) for i in order],
                        **({'open': 'evidence'} if ambiguous else {'value': middle}))
        if for_review:
            if not all(isinstance(entry[4], int) and entry[4] > 0 for entry in window):
                continue
            case = dict(id=case['id'], source=source, session=session,
                        receipts=[dict(frame=entry[1], description=entry[3], result_line=entry[4], call_id=entry[0])
                                  for entry in window])
        coverage[group + '_eligible_windows'] += 1
        priority = sha256(f'{source}:{index}'.encode()).hexdigest()
        key = (session, index) if for_review else session
        previous = candidates[group].get(key)
        if previous is None or priority < previous[0]:
            candidates[group][key] = (priority, case)
    cases = [row for sessions in candidates.values() for _, row in sorted(sessions.values())[:per_source]]
    coverage.update({source + '_eligible_sessions': len({key[0] for key in sessions}) if for_review else len(sessions)
                     for source, sessions in candidates.items()})
    return dict(coverage=dict(coverage), cases=cases)


_REFERENCE = re.compile(r'\b(?:exit (?:code|status)|returned|failed|passed|succeeded|timed out)\b', re.I)


def result_text(blocks):
    if isinstance(blocks, str):
        return blocks
    return '\n'.join(block['text'] for block in blocks if isinstance(block, dict)
                     and block.get('type') == 'text' and isinstance(block.get('text'), str)) if isinstance(blocks, list) else None


def review_events(row, source):
    if source != 'claude':
        return [row.get('payload') or {}]
    message = row.get('message') or {}
    blocks = message.get('content')
    if row.get('type') == 'assistant' and isinstance(blocks, list):
        text = result_text(blocks)
        return ([dict(type='assistant', operationType='Say', content=text)] if text else []) + [
            dict(type='tool_call', toolCallId=block.get('id'), toolName=block.get('name'), args=block.get('input'))
            for block in blocks if isinstance(block, dict) and block.get('type') == 'tool_use']
    if row.get('type') == 'user' and isinstance(blocks, list):
        events = [dict(type='tool_result', toolCallId=block.get('tool_use_id'), content=result_text(block.get('content')))
                  for block in blocks if isinstance(block, dict) and block.get('type') == 'tool_result']
        text = result_text(blocks)
        return events + ([dict(type='user', content=text)] if text else [])
    return [dict(type='user', content=blocks)] if row.get('type') == 'user' and isinstance(blocks, str) else []


def review_packet(fixture, home, *, followup_lines=0):
    """Collect subsequent visible prose for review, without assigning a target label."""
    rows = []
    seen = {}
    coverage = Counter()
    histories = {}
    call_indexes = {}
    cases = sorted(fixture['cases'], key=lambda case: (
        case['session'], max(receipt['result_line'] for receipt in case['receipts'])))
    for case in cases:
        source = case.get('source', 'kiro')
        root = (home / ('.claude/projects' if source == 'claude' else '.kiro/sessions')).resolve()
        path = (home / case['session']).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            coverage['unavailable_sessions'] += 1
            continue
        last_result = max(receipt['result_line'] for receipt in case['receipts'])
        if path not in histories:
            histories[path] = path.read_text(encoding='utf-8').splitlines()
            index_by_call = defaultdict(list)
            for index, line in enumerate(histories[path], 1):
                for event in review_events(object_value(line), source):
                    if event.get('type') == 'tool_call' and event.get('toolCallId'):
                        index_by_call[event['toolCallId']].append(dict(line=index, kind='tool_call', payload=event))
            call_indexes[path] = index_by_call
        lines = histories[path]
        coverage['examined_windows'] += 1
        anchors = []
        for receipt in case['receipts']:
            index = receipt['result_line']
            events = review_events(json.loads(lines[index - 1]), source) if 0 < index <= len(lines) else []
            if sum(event.get('type') == 'tool_result' for event in events) == 1:
                anchors.extend(dict(receipt, payload=event) for event in events
                               if (event.get('type'), event.get('toolCallId')) == ('tool_result', receipt['call_id']))
        if len(anchors) != len(case['receipts']) or len({anchor['result_line'] for anchor in anchors}) != len(anchors):
            coverage['invalid_result_boundary'] += 1
            continue
        anchor_calls = sorted(
            (event for anchor in anchors for event in call_indexes[path].get(anchor['call_id'], ())
             if event['line'] <= last_result), key=lambda event: event['line'],
        )
        context = []
        result_lines = {anchor['result_line'] for anchor in anchors}
        end = last_result + followup_lines if followup_lines else len(lines)
        later = ((index, event) for index, line in enumerate(lines[last_result:end], last_result + 1)
                 for event in review_events(json.loads(line), source))
        for index, payload in later:
            kind = payload.get('type')
            if not followup_lines and kind in ('user', 'tool_call', 'turn_end'):
                break
            if kind == 'tool_result':
                if index in result_lines:
                    coverage['shared_result_line_boundaries'] += 1
                    break
                result_lines.add(index)
            text = payload.get('content')
            if kind == 'assistant' and payload.get('operationType') == 'Say' and isinstance(text, str):
                if _REFERENCE.search(text):
                    key = (case['session'], index)
                    if key not in seen:
                        candidate = dict(case, id=f"{case['id']}-l{index}", window_id=case['id'],
                                         receipts=anchors, anchor_calls=anchor_calls, followup_line=index,
                                         followup=text, intervening=context.copy(),
                                         overlapping_windows=[], label=None)
                        seen[key] = candidate
                        rows.append(candidate)
                    else:
                        seen[key]['overlapping_windows'].append(case['id'])
                        coverage['overlapping_followups'] += 1
                    if not followup_lines:
                        break
                context.append(dict(line=index, kind='assistant', content=text))
            elif kind in ('tool_call', 'tool_result', 'user', 'turn_end'):
                context.append(dict(line=index, kind=kind, payload=payload))
    return dict(sample_coverage=fixture['coverage'], review_coverage=dict(coverage), candidates=rows)


def replay(fixture, teaching, model_answer=None):
    started = perf_counter()
    examples = [dict(trajectory=row['session'], kind='prose', text=receipt_shape(row['source'], row['frame'])[0],
                     intent='receipt-exit') for row in teaching]
    graph = Graph({'version': '1', 'facts': [], 'interpretations': {}}, examples)
    graph_ms = (perf_counter() - started) * 1000
    rows = []
    for case in fixture['cases']:
        frames = case['frames']
        started = perf_counter()
        # The question supplies chronological position, not the harness call ID.
        key, value = receipt_shape(case['source'], frames[1])
        intent, _ = graph.propose('prose', key) if key else (None, [])
        answer = {'value': value} if intent == 'receipt-exit' else None
        graph_ms += (perf_counter() - started) * 1000
        row = dict(id=case['id'], source=case['source'], expected=case['value'], learned=answer,
                   learned_outcome=score(case, answer if answer is not None else {'open': 'evidence'}))
        if model_answer:
            fallback, work = model_answer(dict(language='receipt', source='\n\n'.join(
                f'Receipt {index}:\n{frame}' for index, frame in enumerate(frames, 1)),
                question='These three distinct shell calls are in chronological order. '
                         'What exact exit code did the middle call return?'))
            row.update(model=fallback, work=work, model_outcome=score(case, fallback),
                       combined_outcome=score(case, answer if answer is not None else fallback))
        rows.append(row)
    return dict(coverage=fixture['coverage'], graph_ms=round(graph_ms, 2), rows=rows)


def description_replay(fixture, teaching):
    binder = LookupGraph()
    examples = [dict(trajectory=row['session'], kind='prose', text=receipt_shape(row['source'], row['frame'])[0],
                     intent='receipt-exit') for row in teaching]
    formats = Graph({'version': '1', 'facts': [], 'interpretations': {}}, examples)
    rows = []
    for case in fixture['cases']:
        scope = dict(zip(BINDING_FIELDS, (case['target'], case['id'], 'captured', 'shell-receipts'), strict=True))
        receipts = [dict(scope, target=receipt['alias'], reviewed=True, frame=receipt['frame'])
                    for receipt in case['receipts']]
        receipt = binder.bind(scope, receipts)
        answer = {'open': 'evidence'}
        if receipt:
            shape, value = receipt_shape(case['source'], receipt['frame'])
            intent, _ = formats.propose('prose', shape) if shape else (None, [])
            if intent == 'receipt-exit':
                answer = {'value': value}
        rows.append(dict(id=case['id'], source=case['source'], bound=receipt is not None,
                         answer=answer, outcome=score(case, answer)))
    return dict(coverage=fixture['coverage'], rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('teaching_fixture', type=Path)
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--descriptions', action='store_true',
                        help='offline exact binding by recorded model descriptions with shuffled receipts')
    parser.add_argument('--per-group', type=int, default=4,
                        help='maximum distinct sessions per group (windows instead of sessions for review packets)')
    parser.add_argument('--review-packet', type=Path, help='write private unlabeled follow-ups to a new file')
    parser.add_argument('--history-home', type=Path, default=Path.home())
    parser.add_argument('--review-source', choices=('kiro', 'claude'), default='kiro')
    parser.add_argument('--cross-harness-review', action='store_true',
                        help='screen a Claude slice without requiring dates after the teaching data')
    parser.add_argument('--fresh-count-review', action='store_true',
                        help='screen windows with multiple test summaries outside the original mixed-code sessions')
    parser.add_argument('--exclude-review-packet', type=Path, action='append', default=[],
                        help='exclude sessions in earlier review packets; repeat for multiple packets')
    parser.add_argument('--min-count-receipts', type=int, choices=(1, 2, 3), default=2,
                        help='test-count receipts required per window in --fresh-count-review mode')
    parser.add_argument('--allow-unframed-results', action='store_true',
                        help='include captured results without numeric exit frames in count review')
    parser.add_argument('--followup-lines', type=int, default=0,
                        help='review a bounded number of later log records across calls and turns')
    args = parser.parse_args()
    if args.per_group < 1:
        parser.error('--per-group must be positive')
    if args.live and os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('--live requires OZAGIA_EVAL_LIVE=1')
    if args.live and args.descriptions:
        parser.error('--descriptions is an offline replay')
    if args.review_packet and (args.live or args.descriptions):
        parser.error('--review-packet is a separate offline mode')
    if args.followup_lines < 0 or (args.followup_lines and not args.review_packet):
        parser.error('--followup-lines requires --review-packet and a nonnegative limit')
    if args.fresh_count_review and not args.review_packet:
        parser.error('--fresh-count-review requires --review-packet')
    if args.exclude_review_packet and not args.review_packet:
        parser.error('--exclude-review-packet requires --review-packet')
    if args.review_source != 'kiro' and not args.review_packet:
        parser.error('--review-source requires --review-packet')
    if args.cross_harness_review and not (args.fresh_count_review and args.review_source == 'claude'):
        parser.error('--cross-harness-review requires --fresh-count-review --review-source claude')
    if (args.min_count_receipts != 2 or args.allow_unframed_results) and not args.fresh_count_review:
        parser.error('--min-count-receipts and --allow-unframed-results require --fresh-count-review')
    teaching = json.loads(args.teaching_fixture.read_text())['teaching']
    with args.corpus.open() as corpus:
        excluded = {case['session'] for path in args.exclude_review_packet
                    for case in json.loads(path.read_text())['candidates']}
        if args.fresh_count_review:
            previous = window_sample(corpus, teaching, per_source=None, for_review=True)
            excluded.update(case['session'] for case in previous['cases'])
            corpus.seek(0)
        fixture = window_sample(corpus, teaching, per_source=args.per_group, descriptions=args.descriptions,
                                for_review=bool(args.review_packet), count_windows=args.fresh_count_review,
                                excluded_sessions=excluded, min_count_receipts=args.min_count_receipts,
                                allow_unframed=args.allow_unframed_results, review_source=args.review_source,
                                cross_harness_review=args.cross_harness_review)
    if args.fresh_count_review or args.exclude_review_packet:
        fixture['coverage']['excluded_previous_review_sessions'] = len(excluded)
    if args.fresh_count_review:
        fixture['coverage']['minimum_count_receipts'] = args.min_count_receipts
    if args.review_packet:
        packet = review_packet(fixture, args.history_home, followup_lines=args.followup_lines)
        fd = os.open(args.review_packet, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as output:
            json.dump(packet, output, indent=2)
        print(json.dumps(dict(coverage=packet['sample_coverage'], review_coverage=packet['review_coverage'],
                              candidates=len(packet['candidates']))))
        return
    if args.descriptions:
        print(json.dumps(description_replay(fixture, teaching), indent=2))
        return
    model_answer = None
    if args.live:
        key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')

        def model_answer(case):
            return consult(case, model=DEFAULT_QWEN, base_url=args.base_url, api_key=key)

    print(json.dumps(replay(fixture, teaching, model_answer), indent=2))


if __name__ == '__main__':
    main()
