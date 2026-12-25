import json
from fractions import Fraction

import pytest

from ozagia import native_ozmaspan as ui
from ozagia.native_hardware import capture
from ozagia.core.ozmaspan_hardware import measure, sample


@pytest.fixture
def pair(tmp_path):
    device = tmp_path / 'nic'
    (device / 'statistics').mkdir(parents=True)
    for name, data in [('operstate', 'up'), ('ifindex', '12'), ('carrier_changes', '3'), ('statistics/rx_bytes', '10')]:
        (device / name).write_text(data)
    a, b = capture('nic', graph=dict(owner='local', id='board', revision='r1'), edge='ingress',
                   device='host', pool='bus', flow='receive', interval_ms=10, root=tmp_path)
    return [dict(a, monotonic_ns='0', uncertainty_ns='0', capacity_bps='1000000000'),
            dict(b, monotonic_ns='1000000000', uncertainty_ns='0', capacity_bps='1000000000', bytes='62500010')]


def rate(pair):
    return measure(*pair, max_interval_ns=2000000000)


def test_bandwidth(pair, tmp_path, monkeypatch):
    result = rate(pair)
    assert result['bps'] == 500000000 and result['utilization'] == Fraction(1, 2)
    path = tmp_path / 'hw.json'
    path.write_text(json.dumps(pair))
    views = []
    monkeypatch.setattr(ui, 'run_terminal', lambda workspace: views.append(str(workspace.current)))
    ui.main([str(path), '--terminal'])
    assert '500,000,000.00 bit/s' in views[0] and '50.00%' in views[0]
    pair[1]['uncertainty_ns'] = '100000000'
    result = rate(pair)
    assert result['lower_bps'] < result['bps'] < result['upper_bps']
    pair[1]['capacity_bps'] = None
    assert rate(pair)['utilization'] is None
    pair[1]['bytes'] = '10'
    assert rate(pair)['bps'] == 0


@pytest.mark.parametrize('key,value', [('bytes','9'), ('counter_epoch','restart'), ('monotonic_ns','0'),
                                       ('monotonic_ns','2000000001'), ('uncertainty_ns','1000000000')])
def test_unknown(pair, key, value):
    pair[1][key] = value
    assert rate(pair)['status'] == 'unknown'


@pytest.mark.parametrize('key,value', [('bytes','-1'), ('bytes',str(2**64)), ('flow','transmit'), ('port','other'),
                                       ('clock','other'), ('layer','payload'), ('capacity_bps','0'), ('pool','other')])
def test_incompatible(pair, key, value):
    pair[1][key] = value
    with pytest.raises(ValueError):
        rate(pair)


def test_binding(pair):
    pair[1]['observation']['coverage'] = 'partial'
    assert rate(pair)['status'] == 'unknown'
    pair[1]['observation']['graph']['revision'] = 'r2'
    with pytest.raises(ValueError):
        rate(pair)
    pair[1]['observation']['purpose'] = 'planning'
    with pytest.raises(ValueError):
        sample(pair[1])


def test_durable_rate(pair, tmp_path):
    from ozagia.core.ozmaspan_journal import Journal
    path = tmp_path / 'hardware.db'
    journal = Journal.create(path, {'lab': 'owner'})
    key = pair[0]['observation']['occurrence']
    for row in reversed(pair):
        journal.append('lab', 'owner', row)
    assert Journal(path).replay('lab', 'owner', key, through=1).missing
    assert rate(Journal(path).records('lab', 'owner', key)) == rate(pair)
    with pytest.raises(ValueError, match='Conflicting'):
        journal.append('lab', 'owner', dict(pair[0], bytes='20'))
