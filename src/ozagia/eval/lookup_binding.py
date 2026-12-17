"""Offline Ocelot replay for binding competing reviewed lookup receipts."""
import argparse
import json
import os
from pathlib import Path
from time import perf_counter

from ozagia.eval.lookup_decision import ReviewedLookup, held_open
from ozagia.eval.shell_interpretation import DEFAULT_GATEWAY, DEFAULT_QWEN, attr, equal
from ozagia.harness.native import http_json, read_api_key
from ozagia.harness.structured_output import loads_model_json


BINDING_FIELDS = ('target', 'workspace', 'revision', 'inventory')


class LookupGraph:
    def __init__(self):
        from substrate_rs import _native

        self.graph = _native.Substrate()
        self.agent = self.graph.add_node('Agent', {})
        relations = (('Agent', 'requests_lookup', 'LookupRequest'),
                     ('Agent', 'reviewed_lookup', 'LookupReceipt'),
                     ('LookupRequest', 'bound_lookup', 'LookupReceipt'))
        manifest = {
            'id': 'ozagia_lookup_binding', 'version': 1, 'depends_on': [], 'nodes': [], 'edges': [],
            'productions': [dict(src={'type': src, 'var': 's'}, edge_type=edge,
                                 tgt={'type': tgt, 'var': 't'}, provenance='seed:ozagia_lookup_binding')
                            for src, edge, tgt in relations],
            'rules': [{
                'name': 'bind_reviewed_lookup',
                'match': [['agent', 'requests_lookup', 'request'], ['agent', 'reviewed_lookup', 'receipt']],
                'where': {'type': 'And', 'items': [equal(attr('request', field), attr('receipt', field))
                                                  for field in BINDING_FIELDS]},
                'effects': [['add_edge', 'request', 'bound_lookup', 'receipt']],
            }],
        }
        installed = self.graph.load_seed_manifest(manifest, self.agent)
        if installed.get('rules_skipped') or installed.get('edges_skipped'):
            raise RuntimeError(f'Incomplete lookup seed installation: {installed}')

    def bind(self, scope, receipts):
        request = self.graph.add_node('LookupRequest', {field: scope[field] for field in BINDING_FIELDS})
        nodes = {}
        self.graph.add_edge(self.agent, 'requests_lookup', request)
        try:
            for receipt in receipts:
                if not receipt['reviewed'] or any(not receipt.get(field) for field in BINDING_FIELDS):
                    continue
                node = self.graph.add_node('LookupReceipt', {field: receipt[field] for field in BINDING_FIELDS})
                nodes[node] = receipt
                self.graph.add_edge(self.agent, 'reviewed_lookup', node)
            self.graph.run_rules(20)
            matches = self.graph.neighbours(request, 'bound_lookup')
            return nodes[matches[0]] if len(matches) == 1 else None
        finally:
            self.graph.remove_node(request)
            for node in nodes:
                self.graph.remove_node(node)


def replay(cases):
    start = perf_counter()
    graph = LookupGraph()
    rows = []
    for case in cases:
        scope = case['scope']
        receipt = graph.bind(scope, case['receipts'])
        selected = receipt['call_id'] if receipt else None
        question = None
        if receipt:
            # Task identity comes from the request after Ocelot binds its target and scope.
            identity = dict(request=scope['request'], workspace=scope['workspace'],
                            revision=scope['revision'], call_id=selected)
            annotation = ReviewedLookup(**identity, complete=receipt['complete'], matches=tuple(receipt['matches']))
            question = held_open(annotation, **identity)
        rows.append(dict(case=case['id'], selected=selected, question=question,
                         binding_correct=selected == case['expected_call'],
                         decision_correct=bool(question) == case['expected_question']))
    return dict(rows=rows, graph_ms=round((perf_counter() - start) * 1000, 2),
                delegated=sum(row['question'] is None for row in rows))


def compare_model(cases, result, base_url, key):
    """Consult once per case and reuse the response for graph-delegated cases."""
    for case, row in zip(cases, result['rows'], strict=True):
        evidence = {field: case[field] for field in ('scope', 'receipts')}
        response = http_json('POST', base_url.rstrip('/') + '/chat/completions', api_key=key,
                             body={'model': DEFAULT_QWEN, 'temperature': 0, 'max_tokens': 128,
                                   'chat_template_kwargs': {'enable_thinking': False}, 'messages': [
                                       {'role': 'system', 'content': 'Bind a unique current reviewed receipt for the '
                                        'request. Match target, workspace, revision and inventory. If none or more '
                                        'than one qualifies, leave the call null. Ask for clarification only if the '
                                        'bound lookup was complete with no matches. Return a JSON object with keys '
                                        'call_id (string or null) and ask (boolean).'},
                                       {'role': 'user', 'content': json.dumps(evidence)},
                                   ]}, timeout_s=60, attempts=1, allow_redirects=False, allow_proxies=False)
        text = response['choices'][0]['message']['content']
        try:
            answer = loads_model_json(text)
        except (ValueError, TypeError):
            answer = None
        valid = (isinstance(answer, dict) and 'call_id' in answer and type(answer.get('ask')) is bool
                 and (answer['call_id'] is None or isinstance(answer['call_id'], str)))
        row['model'] = dict(answer=answer if valid else None, raw=text, usage=response.get('usage'),
                            binding_correct=valid and answer['call_id'] == case['expected_call'],
                            decision_correct=valid and answer['ask'] == case['expected_question'])
        row['graph_then_model'] = ({'binding_correct': row['binding_correct'],
                                    'decision_correct': row['decision_correct']} if row['question'] else
                                   {field: row['model'][field] for field in ('binding_correct', 'decision_correct')})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--base-url', default=DEFAULT_GATEWAY)
    parser.add_argument('--api-key-file', type=Path)
    args = parser.parse_args()
    if args.live and os.environ.get('OZAGIA_EVAL_LIVE') != '1':
        parser.error('--live requires OZAGIA_EVAL_LIVE=1')
    cases = json.loads(args.fixture.read_text())['cases']
    result = replay(cases)
    if args.live:
        key = read_api_key(file=args.api_key_file) if args.api_key_file else os.environ.get('OZAGIA_LIVE_API_KEY')
        compare_model(cases, result, args.base_url, key)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
