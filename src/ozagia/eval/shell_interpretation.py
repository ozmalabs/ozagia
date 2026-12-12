"""Offline Ocelot shell/prose replay; never executes an observed command."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from time import perf_counter

from ozagia.harness.native import http_json, read_api_key
from ozagia.intent.process_graph import build_process_graph, ingest_process_graph, native_process_views
from ozagia.intent.shell_graph import build_graph, ingest_ocelot


LABELS = {
    'changes': 'inspect working tree, staging area, status or diff',
    'search': 'search for a pattern or locate a definition',
    'read': 'read or extract contents from a specified file',
    'verify': 'run a check or test for a specified property',
    'open-target': 'the target, referent, or check is missing; do not guess it',
    'open-evidence': 'the request is about a prior result whose evidence has not been provided',
}
CHOICES = dict(zip('ABCDEF', LABELS, strict=True))
DEFAULT_QWEN = 'qwen4-35b-a3b'
DEFAULT_GATEWAY = 'http://127.0.0.1:18020/v1'
OPERATORS = {'&&': 'and-list', '||': 'or-list', '|': 'pipeline',
             '2>&1': 'merge-stderr', '|&': 'bash-pipe-merge'}
SUBCOMMANDS = {'git', 'cargo', 'npm'}
LEX = re.compile(r'''2>&1|\|&|&&|\|\||[|;&<>()\n]|'(?:[^']*)'|"(?:[^"\\]|\\.)*"|[^\s'"|;&<>()\\]+''')
WORD = re.compile(r'[a-zA-Z0-9_./-]+')
PROSE_LITERAL = re.compile(r'`[^`\n]+`')


def observation(kind, text):
    """Project a narrow lexical observation, keeping the source intact in replay.

    Refuse to infer structure from concatenated words, compound expansions,
    or other shell syntax outside this pilot's explicitly supported subset.
    """
    if kind == 'prose':
        shape = ' '.join(PROSE_LITERAL.sub('<value>', text.lower()).split())
        return [f'prose:{shape}'], []
    tokens = []
    end = 0
    for match in LEX.finditer(text):
        if text[end:match.start()].strip():
            return [], []
        if tokens and end == match.start() and tokens[-1] not in OPERATORS and match[0] not in OPERATORS:
            return [], []
        tokens.append(match[0])
        end = match.end()
    if text[end:].strip():
        return [], []
    features, heads = set(), []
    start = True
    for i, token in enumerate(tokens):
        if token in OPERATORS:
            features.add(OPERATORS[token])
            if token != '2>&1':
                start = True
        elif token[0] in "\"'" and not start:
            if token[0] == '"' and any(c in token for c in '$`\\'):
                return [], []
            features.add('quoted-words')
        elif not re.fullmatch(r'[\w./:=*?+,-]+', token) or any(c in token for c in '*?'):
            return [], []
        elif start:
            if not WORD.fullmatch(token):
                return [], []
            head = token.rsplit('/', 1)[-1]
            if head in SUBCOMMANDS and i + 1 < len(tokens) and WORD.fullmatch(tokens[i + 1]):
                head += '.' + tokens[i + 1]
            heads.append(f'shell:{head}')
            features.add(head)
            start = False
    return (sorted(set(heads)), sorted(features)) if not start else ([], [])


def syntax_observation(syntax):
    """Project command heads only through documented shell control structures."""
    nodes = syntax['nodes']
    children = defaultdict(list)
    for edge in syntax['edges']:
        children[edge['source']].append((nodes[edge['target']], edge['field']))
    features = {OPERATORS[n['kind']] for n in nodes if n['kind'] in OPERATORS}
    if any(n['kind'] in ('string', 'raw_string', 'ansi_c_string') for n in nodes):
        features.add('quoted-words')
    source = syntax['source'].encode()
    for node in nodes:
        if node['kind'] == 'file_redirect' and source[node['start_byte']:node['end_byte']] == b'2>&1':
            features.add('merge-stderr')
    if syntax['status'] != 'parsed':
        return [], sorted(features)

    heads = []
    pending = [(nodes[syntax['root']], False)]
    containers = {'program', 'list', 'subshell', 'redirected_statement'}
    while pending:
        node, pipeline_input = pending.pop()
        kind = node['kind']
        parts = children[node['id']]
        if kind == 'pipeline':
            stages = [child for child, _ in parts if child['named'] and child['kind'] != 'comment']
            pending.extend((child, i > 0) for i, child in reversed(list(enumerate(stages))))
        elif kind in containers:
            pending.extend((child, pipeline_input) for child, field in reversed(parts)
                           if child['named'] and field != 'redirect')
        elif kind == 'command':
            name = next((child for child, field in parts if field == 'name'), None)
            words = children[name['id']] if name is not None else []
            if len(words) != 1 or words[0][0]['kind'] != 'word':
                return [], sorted(features)
            executable = words[0][0]['text']
            if not WORD.fullmatch(executable):
                return [], sorted(features)
            head = executable.rsplit('/', 1)[-1]
            args = [child for child, field in parts if field == 'argument']
            if head in SUBCOMMANDS and args and WORD.fullmatch(args[0].get('text', '')):
                head += '.' + args[0]['text']
            features.add(head)
            # A bare tail filter can consume piped input; a file argument makes
            # it a separate operation. Do not promote it over the producer.
            if head == 'tail' and pipeline_input:
                values = [arg.get('text', '') for arg in args]
                if not values or re.fullmatch(r'(?:-n )?-?\d+', ' '.join(values)):
                    continue
            if head != 'cd':
                heads.append(head)
        elif kind != 'comment':
            # Branches, loops, definitions and expansions remain in the graph.
            # This projection has no rule yet for selecting their outer intent.
            return [], sorted(features)
    return [f'shell:{heads[0]}'] if len(heads) == 1 else [], sorted(features)


def literal(value):
    return {'type': 'Lit', 'value': value}


def var(name):
    return {'type': 'Var', 'name': name}


def attr(node, key):
    return {'type': 'Attr', 'node': var(node), 'key': key}


def equal(a, b):
    return {'type': 'Eq', 'a': a, 'b': b}


def distinct(a, b):
    return {'type': 'Not', 'arg': equal(a, b)}


RELATIONS = [
    ('Agent', 'observes', 'ShellObservation'), ('Agent', 'knows', 'ShellShape'),
    ('Agent', 'reviewed', 'ShellFeedback'), ('Agent', 'holds_fact', 'ShellFact'),
    ('Agent', 'observes_feature', 'ShellFeature'), ('ShellFeature', 'explained_by', 'ShellFact'),
    ('ShellObservation', 'candidate', 'ShellShape'),
    ('ShellObservation', 'learned_candidate', 'ShellFeedback'),
    ('ShellSyntax', 'shell_child', 'ShellSyntax'),
    ('ShellObservation', 'has_syntax', 'ShellSyntax'),
    ('ProcessEvidence', 'process_relation', 'ProcessEvidence'),
    ('ProcessEvidence', 'process_ast', 'AstNode'),
    ('ProcessEvidence', 'process_cst', 'CstNode'),
]


def seed_manifest(reference, *, learn=False):
    rules = [{
        'name': 'resolve_reference_shape',
        'match': [['agent', 'observes', 'obs'], ['agent', 'knows', 'shape']],
        'where': equal(attr('obs', 'key'), attr('shape', 'key')),
        'effects': [['add_edge', 'obs', 'candidate', 'shape']],
    }, {
        'name': 'explain_shell_feature',
        'match': [['agent', 'observes_feature', 'feature'], ['agent', 'holds_fact', 'fact']],
        'where': equal(attr('feature', 'feature'), attr('fact', 'feature')),
        'effects': [['add_edge', 'feature', 'explained_by', 'fact']],
    }]
    if learn:
        rules.append({
            'name': 'resolve_repeated_reviewed_shape',
            'match': [['agent', 'observes', 'obs'], ['agent', 'reviewed', 'left'],
                      ['agent', 'reviewed', 'right']],
            'where': {'type': 'And', 'items': [
                equal(attr('obs', 'key'), attr('left', 'key')),
                equal(attr('left', 'key'), attr('right', 'key')),
                equal(attr('left', 'intent'), attr('right', 'intent')),
                distinct(attr('left', 'trajectory'), attr('right', 'trajectory')),
            ]},
            'effects': [['add_edge', 'obs', 'learned_candidate', 'left']],
        })
    nodes, edges = [], []
    shapes = [{'key': key, 'intent': intent} for key, intent in reference['interpretations'].items()]
    for node_type, relation, entries in [('ShellShape', 'knows', shapes),
                                         ('ShellFact', 'holds_fact', reference['facts'])]:
        for attrs in entries:
            node_id = len(nodes)
            nodes.append({'local_id': node_id, 'type': node_type, 'attrs': attrs})
            edges.append({'src': {'role': 'agent_root'}, 'type': relation, 'tgt': {'local': node_id}})
    return {'id': 'ozagia_shell', 'version': reference['version'], 'depends_on': [],
            'nodes': nodes, 'edges': edges, 'rules': rules,
            'productions': [dict(src={'type': src, 'var': 's'}, edge_type=rel,
                                 tgt={'type': tgt, 'var': 't'}, provenance=f'seed:ozagia_shell:{rel}')
                            for src, rel, tgt in RELATIONS]}


class Graph:
    def __init__(self, reference, teaching=None, *, use_syntax=False):
        from substrate_rs import _native

        self.graph = _native.Substrate()
        self.use_syntax = use_syntax
        self.agent = self.graph.add_node('Agent', {})
        installed = self.graph.load_seed_manifest(seed_manifest(reference, learn=teaching is not None), self.agent)
        if installed.get('rules_skipped') or installed.get('edges_skipped'):
            raise RuntimeError(f'Incomplete shell seed installation: {installed}')
        for feedback in teaching or ():
            keys, _, _ = self.project(feedback['kind'], feedback['text'])
            if len(keys) != 1:
                raise ValueError('teaching needs exactly one reviewed shape')
            node = self.graph.add_node('ShellFeedback', {'key': keys[0], 'intent': feedback['intent'],
                                                        'trajectory': feedback['trajectory']})
            self.graph.add_edge(self.agent, 'reviewed', node)

    def project(self, kind, text):
        if self.use_syntax and kind == 'shell':
            syntax = build_graph(text)
            keys, features = syntax_observation(syntax)
            return keys, features, syntax
        keys, features = observation(kind, text)
        return keys, features, None

    def propose(self, kind, text):
        keys, features, syntax = self.project(kind, text)
        syntax_nodes = []
        if syntax is not None:
            syntax_root = ingest_ocelot(self.graph, syntax, handles=syntax_nodes)
        observations = [self.graph.add_node('ShellObservation', {'key': key}) for key in keys]
        if syntax is not None and not observations:
            observations.append(self.graph.add_node('ShellObservation', {'key': 'unprojected'}))
        feature_nodes = [self.graph.add_node('ShellFeature', {'feature': feature}) for feature in features]
        for node in observations:
            self.graph.add_edge(self.agent, 'observes', node)
            if syntax is not None:
                self.graph.add_edge(node, 'has_syntax', syntax_root)
        for node in feature_nodes:
            self.graph.add_edge(self.agent, 'observes_feature', node)
        self.graph.run_rules(20)
        candidates = {
            self.graph.node(target)['attrs']['intent']
            for node in observations for relation in ('candidate', 'learned_candidate')
            for target in self.graph.neighbours(node, relation)
        }
        grounded = sorted({
            self.graph.node(target)['attrs']['feature']
            for node in feature_nodes for target in self.graph.neighbours(node, 'explained_by')
        })
        for node in observations + feature_nodes + syntax_nodes:
            self.graph.remove_node(node)
        return (next(iter(candidates)) if len(candidates) == 1 else None), grounded


def consultation_messages(kind, text):
    choices = '\n'.join(f'{code}. {LABELS[label]}' for code, label in CHOICES.items())
    return [
        {'role': 'system', 'content': 'Classify one model observation using only the supplied evidence. '
         'Choose A–F. If a needed assumption is not established, choose the corresponding open label.'},
        {'role': 'user', 'content': f'{choices}\n\nObservation ({kind}): {text}\nAnswer with one letter.'},
    ]


class SmallModel:
    """One offline consultation: choose among six single-token labels."""

    def __init__(self, checkpoint):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        torch.set_num_threads(min(4, os.cpu_count() or 1))
        self.torch = torch
        self.model = AutoModelForCausalLM.from_pretrained(checkpoint, local_files_only=True).eval()
        self.tokenizer = AutoTokenizer.from_pretrained(checkpoint, local_files_only=True)
        self.token_ids = [self.tokenizer.encode(code, add_special_tokens=False) for code in CHOICES]
        if any(len(ids) != 1 for ids in self.token_ids):
            raise ValueError('consultation labels must be single tokens')

    def consult(self, kind, text):
        started = perf_counter()
        ids = self.tokenizer.apply_chat_template(consultation_messages(kind, text),
                                                 add_generation_prompt=True, return_tensors='pt')
        with self.torch.inference_mode():
            logits = self.model(ids, use_cache=False, logits_to_keep=1).logits[0, -1]
            pick = logits[[ids[0] for ids in self.token_ids]].argmax().item()
        return list(CHOICES.values())[pick], {
            'input_tokens': ids.shape[-1], 'output_tokens': 1,
            'model_ms': round((perf_counter() - started) * 1000, 2),
        }


class GatewayModel:
    def __init__(self, checkpoint, base_url, api_key):
        self.checkpoint = checkpoint
        self.base_url = base_url.rstrip('/')
        self.api_key = api_key

    def consult(self, kind, text):
        started = perf_counter()
        reply = http_json('POST', self.base_url + '/chat/completions', api_key=self.api_key,
                          body={'model': self.checkpoint, 'messages': consultation_messages(kind, text),
                                'stream': False, 'max_tokens': 12, 'temperature': 0,
                                'chat_template_kwargs': {'enable_thinking': False}},
                          timeout_s=120, attempts=1, allow_redirects=False, allow_proxies=False)
        answer = (reply['choices'][0]['message'].get('content') or '').strip().rstrip('.')
        usage = reply.get('usage') or {}
        return CHOICES.get(answer), {
            'input_tokens': usage.get('prompt_tokens'), 'output_tokens': usage.get('completion_tokens'),
            'model_ms': round((perf_counter() - started) * 1000, 2),
        }


def score(expected, actual):
    if actual == expected:
        return 'correct_held_open' if actual.startswith('open-') else 'correct_interpretation'
    if actual is None:
        return 'unresolved'
    if actual.startswith('open-'):
        return 'wrong_open_assumption' if expected.startswith('open-') else 'needless_abstention'
    return 'unsupported_commitment'


def replay(reference, fixture, model, *, compare_syntax=False):
    arms = {'seed': Graph(reference), 'learned': Graph(reference, fixture['teaching']), 'model': None}
    if compare_syntax:
        arms.update(syntax_seed=Graph(reference, use_syntax=True),
                    syntax_learned=Graph(reference, fixture['teaching'], use_syntax=True))
    records = []
    cache = {}
    for case in fixture['held_out']:
        stages = [('initial', case['text'], case['intent'])]
        if follow := case.get('follow_up'):
            if 'earlier_context' in follow:
                enriched = f"Earlier context: {follow['earlier_context']}\nObservation: {case['text']}"
            else:
                enriched = f"{case['text']}\nClarification: {follow['text']}"
            stages.append(('new_evidence', enriched, follow['intent']))
        for stage, text, expected in stages:
            for arm, graph in arms.items():
                started = perf_counter()
                actual, grounded = graph.propose(case['kind'], text) if graph else (None, [])
                graph_ms = round((perf_counter() - started) * 1000, 2) if graph else 0
                work = {}
                consulted = actual is None and model is not None
                if consulted:
                    key = case['kind'], text
                    if key not in cache:
                        cache[key] = model.consult(*key)
                    actual, work = cache[key]
                records.append(dict(id=case['id'], arm=arm, stage=stage, expected=expected,
                                    predicted=actual, outcome=score(expected, actual),
                                    consultations=int(consulted), graph_ms=graph_ms, grounded=grounded, **work))
                if graph and stage == 'initial' and 'features' in case and grounded != case['features']:
                    raise RuntimeError(f"Shell reference mismatch for {case['id']}: {grounded}")
    summary = {}
    for arm in arms:
        summary[arm] = {}
        for stage in ('initial', 'new_evidence'):
            rows = [r for r in records if r['arm'] == arm and r['stage'] == stage]
            summary[arm][stage] = {
                'outcomes': dict(Counter(r['outcome'] for r in rows)),
                'graph_only_correct': sum(r['outcome'].startswith('correct_') and not r['consultations'] for r in rows),
                'consultations_without_token_usage': sum(
                    r['consultations'] and (r.get('input_tokens') is None or r.get('output_tokens') is None)
                    for r in rows),
                **{key: round(sum(r.get(key) or 0 for r in rows), 2) for key in
                   ('consultations', 'input_tokens', 'output_tokens', 'model_ms', 'graph_ms')},
            }
    return {'summary': summary, 'records': records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='reference.json and replay.json directory')
    parser.add_argument('--replay-file', type=Path, help='override replay.json with a private labeled replay')
    parser.add_argument('--model', help=f'gateway checkpoint (default: {DEFAULT_QWEN}); also used with --offline-model')
    parser.add_argument('--offline-model', action='store_true', help='use the named cached Transformers checkpoint')
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--api-key-file', type=Path)
    parser.add_argument('--api-key-env')
    parser.add_argument('--live', action='store_true', help='allow local model inference')
    parser.add_argument('--emit-seed', action='store_true', help='print the Ocelot core seed manifest')
    parser.add_argument('--inspect-shell', type=Path, help='parse a Bash file and ingest its syntax into Ocelot')
    parser.add_argument('--inspect-process', type=Path, help='ingest a process graph from a source file into Ocelot')
    parser.add_argument('--process-language', default='bash', help='language of --inspect-process source')
    parser.add_argument('--native-process-views', type=Path, metavar='OCELOT_ROOT',
                        help='with --inspect-process, try Ocelot process views for supported observations')
    parser.add_argument('--compare-syntax', action='store_true', help='include Bash syntax graph replay arms')
    args = parser.parse_args()
    if args.native_process_views and not args.inspect_process:
        parser.error('--native-process-views requires --inspect-process')
    reference = json.loads((args.directory / 'reference.json').read_text())
    if args.emit_seed:
        print(json.dumps(seed_manifest(reference), indent=2))
        return
    if args.inspect_shell:
        graph = Graph(reference).graph
        syntax = build_graph(args.inspect_shell.read_bytes().decode('utf-8'))
        root = ingest_ocelot(graph, syntax)
        print(json.dumps(dict(status=syntax['status'], syntax_nodes=len(syntax['nodes']),
                              syntax_edges=len(syntax['edges']), root=graph.node(root)['attrs']), indent=2))
        return
    if args.inspect_process:
        runtime = Graph(reference)
        graph = runtime.graph
        process = build_process_graph(args.inspect_process.read_bytes().decode(), language=args.process_language)
        handles = []
        root = ingest_process_graph(graph, process, handles=handles)
        result = dict(schema=process['schema'], nodes=len(process['nodes']),
                      edges=len(process['edges']), root=graph.node(root)['attrs'])
        if args.native_process_views:
            result['native_process_views'] = native_process_views(graph, runtime.agent, process, handles,
                                                                  args.native_process_views)
        print(json.dumps(result, indent=2))
        return
    if (args.model or args.offline_model) and not args.live:
        parser.error('--model and --offline-model require --live')
    if args.offline_model and not args.model:
        parser.error('--offline-model requires an explicit cached --model')
    if args.live and os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('--live requires OZAGIA_EVAL_LIVE=1')
    replay_file = args.replay_file or args.directory / 'replay.json'
    fixture_bytes = replay_file.read_bytes()
    fixture = json.loads(fixture_bytes)
    checkpoint = args.model or DEFAULT_QWEN
    model = None
    if args.live:
        if args.offline_model:
            model = SmallModel(checkpoint)
        else:
            key_env = args.api_key_env
            if not key_env and not args.api_key_file and os.environ.get('OZAGIA_LIVE_API_KEY'):
                key_env = 'OZAGIA_LIVE_API_KEY'
            model = GatewayModel(checkpoint, args.base_url, read_api_key(env_name=key_env, file=args.api_key_file))
    from substrate_rs import _native

    result = replay(reference, fixture, model, compare_syntax=args.compare_syntax)
    result.update(model=checkpoint if model else None,
                  replay_sha256=sha256(fixture_bytes).hexdigest(),
                  engine_sha256=sha256(Path(_native.__file__).read_bytes()).hexdigest())
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
