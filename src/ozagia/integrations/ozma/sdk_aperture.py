"""Check G08 dependency replacement across pinned SDK reference models."""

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

TREES = {
    'spec/contracts': 'ee7e894a0187126dfcda208067059213aa9e16d2',
    'spec/schemas': '26948e8faba13677cc74794b85755beeaa688c44',
    'spec/proto': '97e90a17a4de7a02bcf52c01d3a8680015a62ddb',
}
MODELS = {BASE: 'e971efa55c68f61ae0d7161a7a377d0920f35f4a',
          CURRENT: 'ec7000b22d2ebc303730be319b7b216332f6f272'}
LAWS = 'f64141c09f721abccb185c23ea707aad3e729311'
PROBE = '''
import sys,json
sys.path.insert(0,'.')
from profile_reference import IndexedFixture
keys = ['grant', 'link', 'other:0']
def members(mask):
    return [name for bit,name in enumerate(keys) if mask & (1 << bit)]
results = []
for first in range(1,8):
    for last in range(1,8):
        for bit,removed in enumerate(keys):
            fixture = IndexedFixture(1)
            fixture.establish('target',members(first))
            fixture.establish('target',members(last))
            fixture.revoke(removed)
            results.append([first,last,1 << bit,fixture.dispatch('target')])
print(json.dumps(results))
'''


def assess(rows):
    require(set(rows) == set(MODELS))
    changes = []
    for ref in MODELS:
        expected = []
        for first in range(1, 8):
            for last in range(1, 8):
                for removed in (1, 2, 4):
                    dependencies = first | last if ref == BASE else last
                    expected.append([first, last, removed, not (dependencies & removed)])
                    if ref == CURRENT and removed & first and not removed & last:
                        changes.append([first, last, removed])
        require(digest(rows[ref]) == digest(expected))
    require(len(changes) == 36)
    return dict(task=G08, law='aperture.replace', law_blob=LAWS, source_trees=TREES,
                scope='offline dispatch boolean only', cases_per_revision=147,
                bits={'grant': 1, 'link': 2, 'other:0': 4}, changes=changes,
                columns=['first', 'last', 'removed'], observations=rows,
                forward=dict(source=BASE, target=CURRENT, change='inactive to active'),
                rollback=dict(source=CURRENT, target=BASE, change='active to inactive'),
                review_required=True, approval=None, acceptance=None, dispatch_authorized=False)


def compare(root, checkpoint):
    root = Path(root).resolve(strict=True)

    def guard():
        checkpoint()
        require(not any(os.path.lexists(d/n) for d in (root, root/'.ozagia') for n in ('STOP', 'PAUSE')))

    guard()
    require(original(root, 'rev-parse', CURRENT+':spec/meta/obligations.json').decode().strip() == LAWS)
    law, = [entry for entry in json.loads(original(root, 'cat-file', 'blob', LAWS))['laws']
            if entry['id'] == 'aperture.replace']
    require(law['cases'] == 147 and law['source'] == 'tools/profile_reference.py')
    rows = {}
    for ref, blob in MODELS.items():
        guard()
        for path, tree in TREES.items():
            require(original(root, 'rev-parse', ref+':'+path).decode().strip() == tree)
        require(original(root,'ls-tree',ref,'--',law['source']) ==
                f'100644 blob {blob}\ttools/profile_reference.py\n'.encode())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'profile_reference.py'
            path.write_bytes(original(root, 'cat-file', 'blob', blob))
            require(original(root, 'hash-object', '--no-filters', str(path)).decode().strip() == blob)
            guard()
            raw = subprocess.check_output([sys.executable, '-IBS', '-c', PROBE], cwd=tmp,
                env=dict(PATH='/usr/bin:/bin', HOME=tmp, LC_ALL='C.UTF-8'), timeout=10)
            guard()
            rows[ref] = json.loads(raw)
    return assess(rows)
