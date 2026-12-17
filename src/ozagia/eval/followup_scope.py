"""Development probe for suite, duration, and call provenance in test receipts."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re
import shlex
from typing import Literal

from ozagia.eval.followup_claims import _ANSI, _COUNT, captured_results, count_scopes, passed_counts
from ozagia.eval.followup_context import _PYTEST_SUMMARY, bind_summary, claim_fields, summary_fields
from ozagia.intent.shell_graph import build_graph

_ELAPSED = re.compile(rf'(?<![\w.,+-])({_COUNT}) (?:tests? )?passed in ([0-9]+(?:\.[0-9]+)?)s\b', re.I)
_DIRECT_TEST = re.compile(r'[\w./ -]+', re.ASCII)
_RUN_CLAIM = re.compile(rf'^I (?:ran|reran|re-ran) (?:the )?(?:tests|test suite): +{_COUNT} (?:tests? )?passed\b', re.I)
_READ_CLAIM = re.compile(rf'^(?:the )?(?:saved|archived|written) (?:test )?report (?:says|shows|records) '
                         rf'{_COUNT} (?:tests? )?passed\b', re.I)


@dataclass(frozen=True)
class CapturedReceipt:
    output: str
    call_id: str


@dataclass(frozen=True)
class CapturedCall:
    call_id: str
    kind: Literal['test_execution', 'document_read']


def call_kind(name, arguments):
    """Recognize a narrow set of captured operations without interpreting output."""
    if name in ('Read', 'read_file', 'read_files'):
        return 'document_read'
    if name == 'run_tests':
        return 'test_execution'
    if name not in ('Bash', 'execute_bash', 'shell') or not isinstance(arguments, dict):
        return None
    command = arguments.get('command')
    if not isinstance(command, str) or not _DIRECT_TEST.fullmatch(command.strip()):
        return None
    words = shlex.split(command)
    if words[:3] in (['python', '-m', 'pytest'], ['python3', '-m', 'pytest']):
        words = words[2:]
    if words and words[0] == 'pytest' and all(
            word in ('-q', '-v', '-x') or not word.startswith('-') for word in words[1:]):
        return 'test_execution'
    return None


def claim_provenance(text, count):
    """Project explicit provenance only from a single count-bearing clause."""
    if '\n' in text or passed_counts(text) != {count}:
        return None
    if _RUN_CLAIM.match(text.strip()):
        return 'test_execution'
    if _READ_CLAIM.match(text.strip()):
        return 'document_read'
    return None


def shell_syntax(command):
    syntax = build_graph(command)
    children = defaultdict(list)
    for edge in syntax['edges']:
        children[edge['source']].append((edge['field'], syntax['nodes'][edge['target']]))
    return syntax, children


def command_words(node, children):
    words = []
    for field, child in children[node['id']]:
        if field == 'name':
            parts = children[child['id']]
            words.append(parts[0][1]['text'] if len(parts) == 1 and parts[0][1]['kind'] == 'word' else None)
        elif field == 'argument':
            words.append(child.get('text') if child['kind'] in ('word', 'number') else None)
        else:
            return []
    return words


def pytest_syntax(command):
    """Detect a literal pytest invocation in Bash syntax, without attributing its output."""
    if not isinstance(command, str):
        return False
    syntax, children = shell_syntax(command)
    if syntax['status'] != 'parsed':
        return False
    for node in syntax['nodes']:
        if node['kind'] != 'command':
            continue
        words = command_words(node, children)
        if words and words[0]:
            name = words[0].rsplit('/', 1)[-1]
            if name == 'pytest' or (name in ('python', 'python3') and words[1:3] == ['-m', 'pytest']):
                return True
    return False


def file_output_syntax(command):
    """Screen a literal file reader, optionally followed by a single stdin filter."""
    if not isinstance(command, str):
        return False
    syntax, children = shell_syntax(command)
    if syntax['status'] != 'parsed':
        return False
    roots = [node for _, node in children[syntax['root']]]
    if len(roots) != 1:
        return False
    root = roots[0]
    nodes = [root] if root['kind'] == 'command' else [child for _, child in children[root['id']]]
    if root['kind'] == 'pipeline' and [node['kind'] for node in nodes] == ['command', '|', 'command']:
        nodes = nodes[::2]
    elif root['kind'] != 'command':
        return False
    reader = command_words(nodes[0], children)
    if len(reader) < 2 or not all(reader) or not re.fullmatch(r'[a-zA-Z0-9_./-]+', reader[-1]) or reader[-1].startswith('-'):
        return False
    name, *options, _ = reader
    if not (name == 'cat' and not options or name in ('head', 'tail') and (
            not options or re.fullmatch(r'-[0-9]+|-n [0-9]+', ' '.join(options)))):
        return False
    if len(nodes) == 1:
        return True
    words = command_words(nodes[1], children)
    return (words in (['head'], ['tail']) or len(words) == 2 and words[1] is not None and (
        words[0] in ('head', 'tail') and bool(re.fullmatch(r'-[0-9]+', words[1]))
        or words[0] == 'grep' and bool(re.fullmatch(r'[A-Za-z0-9_]+', words[1]))))


def project_line(text, count, *, receipt=False):
    """Project one count-bearing line; time in receipts requires a full summary."""
    line = _ANSI.sub('', text)
    if len(line.splitlines()) != 1 or passed_counts(line) != {count}:
        return {}
    fields = summary_fields(line) if receipt else claim_fields(line, count)
    scopes = count_scopes(line, count) - {None}
    if scopes:
        fields['suite'] = next(iter(scopes))
    # A receipt line quoting a duration is not necessarily a test summary.
    if not receipt or _PYTEST_SUMMARY.fullmatch(line):
        times = [duration for passed, duration in _ELAPSED.findall(line)
                 if int(passed.replace(',', '')) == count]
        if len(times) == 1:
            fields['elapsed_seconds'] = Decimal(times[0])
    return fields


def bind(claim, count, receipts, *, calls=(), provenance=None):
    """Return a receipt label only when all other count matches conflict."""
    if provenance is not None and count not in passed_counts(claim):
        return None
    calls_by_id = {}
    for call in calls:
        calls_by_id.setdefault(call.call_id, []).append(call)
    evidence = {}
    for label, receipt in receipts.items():
        if isinstance(receipt, CapturedReceipt):
            output = receipt.output
            linked = calls_by_id.get(receipt.call_id, ()) if receipt.call_id else ()
        else:
            output = receipt
            linked = ()
        summaries = [project_line(line, count, receipt=True) for line in output.splitlines()
                     if count in passed_counts(line)]
        if summaries:
            if len(linked) == 1 and linked[0].kind in ('test_execution', 'document_read'):
                for summary in summaries:
                    summary['provenance'] = linked[0].kind
            evidence[label] = {'summary_fields': summaries}
    accompanying = project_line(claim, count)
    if provenance is not None:
        accompanying['provenance'] = provenance
    return bind_summary({'phase': 'summary', 'accompanying': accompanying}, evidence)


def bind_native_test_exit(turns, *, exit_code, suite='developer_unittest'):
    """Find a unique completed sandbox test with the requested suite and exit code.

    `turns` must be native transcript records from one run. Text output,
    including text from file reads, cannot attest to a test execution.
    """
    if type(exit_code) is not int:
        return None
    seen = Counter()
    matches = []
    for turn in turns:
        for record in turn.get('tools', ()):
            call_id = record.get('id')
            if not isinstance(call_id, str) or not call_id:
                continue
            seen[call_id] += 1
            receipt = record.get('test_run')
            if (record.get('name') == 'run_tests' and record.get('input') == {}
                    and isinstance(receipt, dict) and receipt.get('runner') == 'sandbox_python'
                    and receipt.get('suite') == suite and receipt.get('timed_out') is False
                    and type(receipt.get('exit_code')) is int and receipt['exit_code'] == exit_code):
                matches.append(call_id)
    return matches[0] if len(matches) == 1 and seen[matches[0]] == 1 else None


def provenance_coverage(packet, *, screen_shell=False):
    """Count projected cues without ranking or labeling natural receipts."""
    totals = Counter(dict.fromkeys(('followups', 'count_mentions', 'matching_results', 'recognized_call_kind',
                                    'missing_call_link', 'ambiguous_call_link', 'nonpreceding_call_link',
                                    'unsupported_call_kind', 'explicit_claim_provenance',
                                    'mentions_with_both_cues'), 0))
    if screen_shell:
        totals.update(dict(shell_calls_screened=0, shell_calls_with_pytest=0, shell_calls_with_file_output_shape=0))
    for case in packet['candidates']:
        calls = defaultdict(list)
        for event in case.get('anchor_calls', []) + case['intervening']:
            if event['kind'] == 'tool_call':
                payload = event['payload']
                calls[payload.get('toolCallId')].append((event['line'], payload))
        results = [(line, payload, passed_counts(payload['content'])) for line, payload in captured_results(case)
                   if isinstance(payload.get('content'), str)]
        totals['followups'] += 1
        for count in passed_counts(case['followup']):
            totals['count_mentions'] += 1
            claim_lines = [line for line in case['followup'].splitlines() if count in passed_counts(line)]
            provenance = claim_provenance(claim_lines[0], count) if len(claim_lines) == 1 else None
            totals['explicit_claim_provenance'] += provenance is not None
            recognized = False
            for line, payload, counts in results:
                if count not in counts:
                    continue
                totals['matching_results'] += 1
                call_id = payload.get('toolCallId')
                linked = calls.get(call_id, ()) if call_id else ()
                if not linked:
                    totals['missing_call_link'] += 1
                elif len(linked) > 1:
                    totals['ambiguous_call_link'] += 1
                elif linked[0][0] >= line:
                    totals['nonpreceding_call_link'] += 1
                else:
                    call = linked[0][1]
                    if call_kind(call.get('toolName'), call.get('args')) is not None:
                        totals['recognized_call_kind'] += 1
                        recognized = True
                    else:
                        totals['unsupported_call_kind'] += 1
                    args = call.get('args')
                    if screen_shell and call.get('toolName') in ('Bash', 'execute_bash', 'shell') and isinstance(args, dict):
                        totals['shell_calls_screened'] += 1
                        totals['shell_calls_with_pytest'] += pytest_syntax(args.get('command'))
                        totals['shell_calls_with_file_output_shape'] += file_output_syntax(args.get('command'))
            totals['mentions_with_both_cues'] += provenance is not None and recognized
    return dict(totals)
