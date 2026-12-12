"""Index exported Tenet contracts without importing the application or Tenet."""
import json
from hashlib import sha256

SPEC = 'contracts/openapi.json'
TEST_MAP = 'contracts/gamma-tests.json'
METHODS = {'get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'}
RULES = ('preconditions', 'postconditions', 'states', 'transitions', 'requires_state',
         'produces_state', 'requires_prior', 'forbidden_after')
OUTCOMES = {'allowed', 'rejected'}


def _read(ctx, rel):
    path = (ctx.root / rel).resolve()
    if not path.is_relative_to(ctx.root.resolve()):
        raise ValueError(f'{rel} resolves outside the repository')
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError(f'{rel} must contain a JSON object')
    return data


def _operations(spec):
    for path, item in spec.get('paths', {}).items():
        for method, operation in item.items():
            if method not in METHODS or not isinstance(operation, dict):
                continue
            gamma = operation.get('x-gamma')
            if gamma is None:
                continue
            if not isinstance(gamma, dict):
                raise ValueError(f'{method} {path}: x-gamma must be an object')
            yield path, method, operation.get('operationId') or f'{method}_{path}', gamma


def _rule_values(gamma):
    for name in RULES:
        value = gamma.get(name)
        if value is None:
            continue
        values = value if isinstance(value, list) else [value]
        for entry in values:
            yield name, entry, json.dumps(entry, sort_keys=True, separators=(',', ':'))


def _key(*identity):
    return sha256(json.dumps(identity, separators=(',', ':')).encode()).hexdigest()


def _index(ctx):
    spec, mapping = _read(ctx, SPEC), _read(ctx, TEST_MAP)
    operations = list(_operations(spec))
    if not operations:
        return
    by_id = {op_id: (path, method, gamma) for path, method, op_id, gamma in operations}
    if len(by_id) != len(operations):
        raise ValueError(f'{SPEC} contains duplicate constrained operation IDs')

    links, unmapped = {}, {}
    for row in mapping.get('links', []):
        operation, name, test, outcome = (row[key] for key in ('operation', 'rule', 'test', 'outcome'))
        value = json.dumps(row['value'], sort_keys=True, separators=(',', ':'))
        if operation not in by_id or (name, value) not in {
            (rule, key) for rule, _, key in _rule_values(by_id[operation][2])
        }:
            unmapped.setdefault(operation, []).append(row)
            continue
        path, separator, qualname = test.partition('::')
        if not separator or not qualname or outcome not in OUTCOMES:
            raise ValueError(f'{TEST_MAP}: expected a test file::qualname and allowed or rejected outcome')
        test_id = ctx.builder.find(('test', path, qualname))
        links.setdefault((operation, name, value), {}).setdefault((test, test_id), set()).add(outcome)

    b = ctx.builder
    spec_id = ctx.file_node(SPEC)
    map_id = ctx.file_node(TEST_MAP) if links or unmapped else None
    if unmapped:
        b.attrs(map_id)['unmatched_gamma_test_mappings'] = unmapped
    for path, method, op_id, gamma in operations:
        op = b.node('GammaOperation', {'operation_id': op_id, 'method': method.upper(), 'path': path,
                                      'source': SPEC}, key=('gamma_operation', _key(method, path)))
        b.edge(spec_id, 'declares_gamma_operation', op)
        for name, value, key in _rule_values(gamma):
            test_links = links.get((op_id, name, key), {})
            rule = b.node('GammaRule', {'operation_id': op_id, 'kind': name, 'value': value,
                                        'source': SPEC, 'provenance': 'declared_x_gamma',
                                        'unresolved_tests': sorted(test for test, nid in test_links if nid is None)},
                          key=('gamma_rule', _key(method, path, name, key)))
            b.edge(op, 'declares_gamma_rule', rule)
            if test_links:
                b.edge(map_id, 'declares_gamma_test_mapping', rule)
            for (_test, nid), outcomes in test_links.items():
                b.edge(rule, 'has_gamma_test', nid, {'outcomes': sorted(outcomes), 'source': TEST_MAP})


def contracts(memory, operation):
    """Return contract evidence for an OpenAPI operation ID, before any test run."""
    rows = []
    for nid, node in memory.nodes.items():
        if node['type'] != 'GammaOperation' or node['attrs']['operation_id'] != operation:
            continue
        rules = []
        for edge in memory._out.get(nid, []):
            if edge['type'] != 'declares_gamma_rule':
                continue
            rule_id = edge['tgt']
            rule = memory.nodes[rule_id]['attrs']
            tests = [{'test': memory.view(link['tgt']), **link['attrs']}
                     for link in memory._out.get(rule_id, []) if link['type'] == 'has_gamma_test']
            mapped = {outcome for link in tests for outcome in link['outcomes']}
            rules.append({**rule, 'tests': tests, 'mapped_outcomes': sorted(mapped)})
        rows.append({**node['attrs'], 'rules': rules})
    mapping = memory.nodes.get(memory.node_by_key(f'file:{TEST_MAP}'), {})
    unmatched = mapping.get('attrs', {}).get('unmatched_gamma_test_mappings', {}).get(operation, [])
    return {'operation': operation, 'contracts': rows, 'unmatched_test_mappings': unmatched, 'executed': False}


def register(registry):
    registry.add_indexer(_index, watch=(SPEC, TEST_MAP), texts=False)
    registry.add_graph_query('gamma_contracts', contracts)
    registry.add_mcp_tool({
        'name': 'dev_gamma_contracts',
        'description': 'Look up an OpenAPI operation’s declared x-gamma rules and mapped tests before editing.',
        'inputSchema': {'type': 'object', 'properties': {'operation': {'type': 'string'}},
                        'required': ['operation'], 'additionalProperties': False},
    }, lambda memory, args: contracts(memory, args['operation']))
