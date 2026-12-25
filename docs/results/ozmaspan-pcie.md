# Local PCIe path characterization

```sh
python -m ozagia.native_pcie --address 0000:01:00.0
```

Supply one full Linux PCI domain:bus:device.function. The optional command resolves
that entry under `/sys/bus/pci/devices` and reads `current_link_speed` and
`current_link_width` on the function and its PCI ancestors, endpoint first.
It does no discovery, device I/O benchmark, or counter collection. Missing or
invalid addresses produce a CLI error. Readings are a non-atomic snapshot.

`theoretical_ceiling_bps` is per direction, rounded to the nearest bit/s:
GT/s × 10⁹ × negotiated lanes × encoding efficiency. Efficiency is 8/10 for
2.5 and 5 GT/s and 128/130 for 8, 16 and 32 GT/s. Missing, invalid or unsupported
readings (including 64 GT/s FLIT mode) leave the affected ceiling and path
minimum null. Known readings remain available. `bottleneck_addresses` lists
all functions reporting the minimum, or none for an unknown minimum. Both ends
of a single link may appear; their rates must never be summed.

`shared_pool_ids` names each upstream PCI function, nearest first. Intersect
these lists within one host and topology snapshot to find common ancestors.
These are candidates for shared capacity; they do not prove contention or
identify independent physical links. Addresses can change after reconfiguration.
The ceiling excludes no packet overhead beyond line encoding. It does not
measure throughput, available bandwidth, or application payload rate and must
not populate a counter sample's measured rate or payload capacity.

## Local check

`realpath -e /sys/class/nvme/nvme0/device` resolved to
`/sys/devices/pci0000:00/0000:00:01.1/0000:01:00.0`. Running the command above
reported 8 GT/s ×4 at both functions, a tied ceiling of 31,507,692,308 bit/s
per direction and pool `pcie:0000:00:01.1`. No storage traffic was generated.

Run `python -m pytest -q tests/test_ozmaspan_pcie.py` for synthetic sysfs tests.
