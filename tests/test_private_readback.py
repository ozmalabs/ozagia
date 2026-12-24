import pytest
from ozagia.integrations.ozma.private_readback import match


@pytest.mark.parametrize('fault', ['none', 'status', 'merge', 'tree', 'base', 'head', 'before', 'inventory',
                                   'passed', 'dispatch_authorized', 'independent_review', 'acceptance'])
def test_compare_integration_results(fault):
    local = dict(status='matched', merge='private', tree='tree', base='base', head='head', before='staged',
                 inventory='tests', passed=4, after='first', dispatch_authorized=False,
                 independent_review=False, acceptance=None)
    hosted = dict(local, merge='published', after='second')
    if fault == 'none':
        result = match(local, hosted)
        assert result['tests'] == 4 and result['private_report'] == 'first' and result['hosted_report'] == 'second'
        return
    hosted[fault] = 'private' if fault == 'merge' else 'changed'
    with pytest.raises(PermissionError):
        match(local, hosted)
