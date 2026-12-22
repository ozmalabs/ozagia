from types import SimpleNamespace

from ozagia.harness.agent_service import mesh_usage


def test_mesh_usage_is_principal_scoped_and_aggregated():
    rows = [
        {'principal': 'p', 'receipt': {'input': 4, 'output': 2, 'elapsed_ms': 30},
         'actual': 8, 'reserved': 12, 'request': 'secret', 'decision': {'route': 'private'}},
        {'principal': 'p', 'receipt': None, 'actual': None, 'reserved': 5},
        {'principal': 'other', 'receipt': {'input': 99, 'output': 99, 'elapsed_ms': 99},
         'actual': 100, 'reserved': 100},
    ]
    mesh = SimpleNamespace(owner=SimpleNamespace(usage=lambda name: rows), mesh='private', principal='p',
                           authorize=lambda u, i, op: op == 'usage')
    result = mesh_usage(mesh)
    assert result == {'settled': 1, 'unknown': 1, 'input_tokens': 4, 'output_tokens': 2,
                      'actual_micro_usd': 8, 'reserved_micro_usd': 5, 'elapsed_ms': 30}
    assert not {'request', 'decision', 'principal', 'mesh'} & result.keys()
