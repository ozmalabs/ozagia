import json

from ozagia.core.memory import DevMemory, build_index
from ozagia.integrations.mcp.server import DevMemoryServer


def test_declared_gamma_contract_has_queryable_test_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv('OZAGIA_ADAPTERS', 'ozagia.integrations.tenet:register')
    root = tmp_path / 'repo'
    (root / 'contracts').mkdir(parents=True)
    (root / 'tests').mkdir()
    test = root / 'tests/test_cart.py'
    test.write_text('def test_requires_cart():\n    assert True\n')
    spec = root / 'contracts/openapi.json'
    spec.write_text(json.dumps({'paths': {'/checkout': {'post': {
        'operationId': 'checkout', 'x-gamma': {'requires_prior': ['create_cart']},
    }}}}))
    mapping = root / 'contracts/gamma-tests.json'
    mapping.write_text(json.dumps({'links': [{
        'operation': 'checkout', 'rule': 'requires_prior', 'value': 'create_cart',
        'test': 'tests/test_cart.py::test_requires_cart', 'outcome': 'rejected',
    }]}))
    dump = root / '.ozagia/graph.json'
    build_index(root, dump, include_git=False)
    memory = DevMemory(dump, root / '.ozagia/journal.jsonl', root=root)
    server = DevMemoryServer(memory)
    response = server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
        'name': 'dev_gamma_contracts', 'arguments': {'operation': 'checkout'},
    }})
    result = json.loads(response['result']['content'][0]['text'])
    [rule] = result['contracts'][0]['rules']
    assert rule['provenance'] == 'declared_x_gamma'
    assert rule['mapped_outcomes'] == ['rejected']
    assert rule['tests'][0]['test']['type'] == 'Test'
    assert result['executed'] is False

    test.write_text('def test_renamed():\n    assert True\n')
    memory.reingest(['tests/test_cart.py'])
    [rule] = memory.adapter_query('gamma_contracts', operation='checkout')['contracts'][0]['rules']
    assert rule['unresolved_tests'] == ['tests/test_cart.py::test_requires_cart']
    assert not rule['tests']

    spec.unlink()
    memory.reingest(['contracts/openapi.json'])
    assert not memory.adapter_query('gamma_contracts', operation='checkout')['contracts']
