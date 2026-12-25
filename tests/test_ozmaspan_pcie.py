import json

import pytest

from ozagia import native_pcie as pcie


@pytest.fixture
def tree(tmp_path):
    bus = tmp_path / 'bus/pci/devices'
    bus.mkdir(parents=True)
    bridge = tmp_path / 'devices/pci0000:00/0000:00:01.0'
    first = bridge / '0000:0a:00.0'
    second = bridge / '0000:0a:00.1'
    for node, speed, width in [(bridge, '5.0', '2'), (first, '16', '4'), (second, '2.5', '1')]:
        node.mkdir(parents=True)
        (node / 'current_link_speed').write_text(speed + ' GT/s PCIe\n')
        (node / 'current_link_width').write_text(width + '\n')
        (bus / node.name).symlink_to(node)
    return first, second


def test_upstream_and_common_pool(tmp_path, tree):
    first, second = tree
    a = pcie.characterize(first.name.upper(), root=tmp_path)
    b = pcie.characterize(second.name, root=tmp_path)
    assert a['path'][0]['theoretical_ceiling_bps'] == 63_015_384_615
    assert a['theoretical_ceiling_bps'] == 8_000_000_000
    assert a['bottleneck_addresses'] == [first.parent.name]
    assert b['theoretical_ceiling_bps'] == 2_000_000_000
    assert b['bottleneck_addresses'] == [second.name]
    assert a['shared_pool_ids'] == b['shared_pool_ids'] == ['pcie:0000:00:01.0']
    assert a['basis'] == 'theoretical-per-direction'


@pytest.mark.parametrize('field,value', [('speed', '64 GT/s PCIe'), ('speed', 'Unknown'),
                                         ('width', '0'), ('width', '3'), ('width', None)])
def test_incomplete_path(tmp_path, tree, field, value):
    first, _ = tree
    attr = first.parent / ('current_link_' + field)
    if value is None:
        attr.unlink()
    else:
        attr.write_text(value)
    result = pcie.characterize(first.name, root=tmp_path)
    assert result['theoretical_ceiling_bps'] is None
    assert result['bottleneck_addresses'] == []
    assert result['path'][0]['theoretical_ceiling_bps']
    if value == '64 GT/s PCIe':
        assert result['path'][1]['speed_gt_s'] == 64
        assert result['path'][1]['encoding'] is None


@pytest.mark.parametrize('address', ['', '../0000:00:00.0', '01:00.0', '0000:01:20.0', '0000:01:00.8'])
def test_requires_full_address(tmp_path, address):
    with pytest.raises(ValueError):
        pcie.characterize(address, root=tmp_path)


def test_cli(tmp_path, tree, monkeypatch, capsys):
    first, _ = tree
    characterize = pcie.characterize
    monkeypatch.setattr(pcie, 'characterize', lambda address: characterize(address, root=tmp_path))
    for args in ([], ['--address', '0000:ff:00.0']):
        with pytest.raises(SystemExit, match='2'):
            pcie.main(args)
    pcie.main(['--address', first.name])
    assert json.loads(capsys.readouterr().out)['address'] == first.name
