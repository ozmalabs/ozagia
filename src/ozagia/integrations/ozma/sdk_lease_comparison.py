"""G08: compare admission after a partial allocation report in two pinned SDK models."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from ozagia.core.migration_delivery import original
from ozagia.core.sdk_evidence import BASE, CURRENT, G08
from ozagia.core.work_generation import digest
from .local_authority import require

MODEL = 'tools/resource_lease.py'
SCHEMA = 'spec/schemas/core/resource-lease-v1.schema.json'
CONTRACT = 'spec/prose/core/resource-lease.md'
PINS = {
    BASE: ('54caf5d141cf02abcaee446e1d31fea603570817', '5812357196522c4f7ceacb5be6a298c14a1ed058'),
    CURRENT: ('116437a8080d7199f74e88eb66a73eb9f677b17d', '81e8387b90495f780d489756028e311104999ac2'),
}
SCHEMA_BLOB = 'ec8f5ae30bd7c116c5b20f500a5df19bd66143f0'
PROBE = '''
import json,sys
sys.path.insert(0,'.')
from resource_lease import Claim, HostLeaseAuthorityModel, DIMENSIONS, LeaseError

def run(reported, demand):
    m = HostLeaseAuthorityModel('local',1,1,dict.fromkeys(DIMENSIONS,3),
        dict.fromkeys(DIMENSIONS,0), dict.fromkeys(DIMENSIONS,'hard'))
    def claim(key, memory, retained):
        return Claim(key,1,m.revision,('owner','local'),('project',key,1),'a'*64,
            dict(dict.fromkeys(DIMENSIONS,0),memoryBytes=memory),retained,1)
    lease = m.admit(claim('initial',1,2))
    m.now_ms = lease.expires_at_ms
    token = m.expire_and_fence(lease.lease_id)
    m.confirm_release(lease.lease_id,host_epoch=1,fencing_token=token,effects_drained=True)
    if reported:
        m.record_retained_allocation('allocation',lease.lease_id,token,reported)
    before = m.revision
    try:
        m.admit(claim('next',demand,0))
        granted = True
    except LeaseError as exc:
        if str(exc) != 'capacity exceeded: memoryBytes':
            raise
        granted = False
    return [reported,demand,granted,m.revision-before,len(m.reclamation_receipts)]

print(json.dumps([run(r,d) for r in range(3) for d in range(1,4)]))
'''


def assess(rows):
    require(set(rows) == set(PINS))
    for ref in PINS:
        expected = []
        for reported in range(3):
            for demand in range(1, 4):
                charged = reported if ref == BASE and reported else 2
                admitted = demand + charged <= 3
                expected.append([reported, demand, admitted, int(admitted), 0])
        require(digest(rows[ref]) == digest(expected))
    return dict(task=G08, scope='offline resource lease admission only',
                schema_blob=SCHEMA_BLOB, cases_per_revision=9, observations=rows,
                witness=dict(ceiling=3, declared=2, reported=1, reclaimed=0, requested=2),
                forward=dict(source=BASE, target=CURRENT, change='grant to refusal'),
                rollback=dict(source=CURRENT, target=BASE, change='refusal to grant', excess_bytes=1),
                review_required=True, approval=None, acceptance=None, dispatch_authorized=False)


def compare(root, checkpoint):
    root = Path(root).resolve(strict=True)
    rows = {}

    def guard():
        checkpoint()
        require(not any(os.path.lexists(d/n) for d in (root,root/'.ozagia') for n in ('STOP','PAUSE')))

    for ref, (model, prose) in PINS.items():
        guard()
        for path, blob in ((MODEL, model), (CONTRACT, prose), (SCHEMA, SCHEMA_BLOB)):
            require(original(root,'ls-tree',ref,'--',path) == f'100644 blob {blob}\t{path}\n'.encode())
        with tempfile.TemporaryDirectory() as tmp:
            data = original(root,'cat-file','blob',model)
            path = Path(tmp)/'resource_lease.py'
            path.write_bytes(data)
            require(original(root,'hash-object','--no-filters',str(path)).decode().strip() == model)
            guard()
            raw = subprocess.check_output([sys.executable,'-IBS','-c',PROBE],cwd=tmp,
                env=dict(PATH='/usr/bin:/bin', HOME=tmp, LC_ALL='C.UTF-8'),timeout=10)
            guard()
            rows[ref] = json.loads(raw)
    return assess(rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout')
    print(json.dumps(compare(parser.parse_args().checkout, lambda: None), sort_keys=True))
