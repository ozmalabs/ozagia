"""Describe one Linux PCIe path from negotiated sysfs values, without measuring traffic."""

import argparse
import json
import re
from fractions import Fraction
from pathlib import Path


_BDF = re.compile(r'[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]')
_SPEED = re.compile(r'([0-9]+(?:\.[0-9]+)?) GT/s(?: PCIe)?')
_ENCODING = {2.5: (8, 10), 5: (8, 10), 8: (128, 130), 16: (128, 130), 32: (128, 130)}


def _read(node, field):
    try:
        return (node / field).read_text(encoding='ascii').strip()
    except (OSError, UnicodeError):
        return ''


def _reading(node):
    match = _SPEED.fullmatch(_read(node, 'current_link_speed'))
    speed = Fraction(match[1]) if match else None
    width = _read(node, 'current_link_width')
    lanes = int(width) if width in ('1', '2', '4', '8', '12', '16', '32') else None
    encoding = _ENCODING.get(speed)
    ceiling = None
    if lanes and encoding:
        ceiling = round(speed * 10**9 * lanes * Fraction(*encoding))
    return dict(address=node.name, speed_gt_s=float(speed) if speed else None, width=lanes,
                encoding=f'{encoding[0]}b/{encoding[1]}b' if encoding else None,
                theoretical_ceiling_bps=ceiling)


def characterize(address, *, root=Path('/sys')):
    """Return endpoint-first readings and local pool IDs for common PCI ancestors."""
    address = address.lower()
    if not _BDF.fullmatch(address):
        raise ValueError('Expected a PCI address like 0000:01:00.0')
    devices = (root / 'devices').resolve(strict=True)
    node = (root / 'bus/pci/devices' / address).resolve(strict=True)
    if node.name != address or not node.is_relative_to(devices) or not node.is_dir():
        raise ValueError('Invalid sysfs PCI device target')
    path = []
    while node != devices:
        if _BDF.fullmatch(node.name):
            path.append(_reading(node))
        node = node.parent

    # Two ends of a link can report the same constraint; never add their rates.
    rates = [row['theoretical_ceiling_bps'] for row in path]
    ceiling = min(rates) if None not in rates else None
    return dict(schema='ozmaspan.pcie.v1', source='linux-sysfs', address=address,
                basis='theoretical-per-direction', path=path,
                theoretical_ceiling_bps=ceiling,
                bottleneck_addresses=[row['address'] for row in path
                                      if ceiling and row['theoretical_ceiling_bps'] == ceiling],
                shared_pool_ids=['pcie:' + row['address'] for row in path[1:]])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--address', required=True, metavar='DDDD:BB:DD.F')
    args = parser.parse_args(argv)
    try:
        print(json.dumps(characterize(args.address), indent=2))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
