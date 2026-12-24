import pytest

from ozagia.integrations.ozma import sdk_lease_comparison as leases


@pytest.mark.parametrize('fault', ['none', 'lost', 'duplicate', 'revision', 'counterexample', 'receipt', 'type'])
def test_lease_matrix(fault):
    rows = {ref: [[reported, demand, demand == 1, int(demand == 1), 0]
                  for reported in range(3) for demand in (1, 2, 3)] for ref in leases.PINS}
    rows[leases.BASE][4] = [1, 2, True, 1, 0]
    current = rows[leases.CURRENT]
    if fault == 'none':
        result = leases.assess(rows)
        assert result['rollback']['excess_bytes'] == 1
        assert result['review_required'] and result['acceptance'] is None
        return
    if fault == 'lost':
        current.pop()
    elif fault == 'duplicate':
        current[2] = current[1]
    elif fault == 'revision':
        current[4][3] = 1
    elif fault == 'counterexample':
        current[4] = rows[leases.BASE][4]
    elif fault == 'receipt':
        current[4][-1] = 1
    else:
        current[4][2] = 0
    with pytest.raises(PermissionError):
        leases.assess(rows)


@pytest.mark.parametrize('marker', ['STOP', 'PAUSE', 'wrong_pin'])
def test_comparison_holds_before_execution(tmp_path, monkeypatch, marker):
    if marker != 'wrong_pin':
        (tmp_path/marker).touch()
    monkeypatch.setattr(leases, 'original', lambda *args: b'100644 blob wrong\n')
    monkeypatch.setattr(leases.subprocess, 'check_output', lambda *a, **kw: pytest.fail('ran unreviewed model'))
    with pytest.raises(PermissionError):
        leases.compare(tmp_path, lambda: None)
