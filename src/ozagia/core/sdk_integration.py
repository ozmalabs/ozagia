"""Rehearse the two-path SDK edit and rollback without updating any shared ref."""
import ast
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from ozagia.core import diagnostic_suite, migration_delivery, sdk_delta, sdk_expiry, sdk_lease_review
from ozagia.core.proposal_reconciliation import replay
from ozagia.core.work_generation import digest
from ozagia.edit import txn

BASE = 'bc4e60cf41669d0a0b965c9b79bed23b5d06f55e'
TREE = 'aa5ad6066d514bb3d84966eedc25f0072361770a'
ARCHIVE = 'ceca1c17a82da1b7e219a67e1be3dfc17d7e39fca2c12b3be6eed38fe179f7ee'
MODULES = [*sdk_delta.MODULES, 'test_infra_lock', 'test_infra_feed', 'test_infrastructure']
PATHS = ['conformance/suites/python/' + name + '.py' for name in MODULES]
KIND = 'sdk-lease-integration-drill-v1'
RESULT = '46ad4d684cc8a29fddab53985e445d6bf1561dc4273b3f616fbe85ea4f8c1cc7'
RECOVER = '''import json,sys
from pathlib import Path
from ozagia.core import sdk_integration as sdk
root=Path(sys.argv[1])
proposal,files=json.load(sys.stdin)
pending,backups=sdk.apply(root,proposal,files)
if len(pending)!=int(sys.argv[2]) or len(pending)+len(backups)!=2:
    raise ValueError('unexpected edit recovery')
for source,text in pending:
    sdk.txn.write_source(root,source,text,error_cls=ValueError)
'''


def require(ok):
    if not ok:
        raise ValueError('unexpected SDK integration state')


def read(root, name):
    return txn.read_source(root, name, suffixes=('.py',), max_bytes=100000, error_cls=ValueError)


def apply(root, proposal, files):
    """Preflight both paths and reconcile an interrupted write from its exact backup."""
    require(not os.environ.get('OZAGIA_STATE_DIR') and digest(proposal) == sdk_lease_review.PRODUCT)
    pending = []
    backups = {}
    for name, base in sdk_expiry.BASE.items():
        src = read(root, name)
        if src.sha256 == files[name]:
            backup, = (root / '.ozagia/edits/backups').glob('*_' + base[:12] + '_' + src.path.name)
            require(backup.is_file() and backup.resolve() == backup and backup.stat().st_nlink == 1
                    and sha256(backup.read_bytes()).hexdigest() == base)
            backups[name] = backup
        else:
            txn.check_base(src, base, ValueError)
            text = replay(src.text, proposal['patches'][name], name, True)
            require(sha256(txn.encode_text(src, text)).hexdigest() == files[name])
            pending.append((src, text))
    return pending, backups


def tests(root, packages, count):
    names = []
    for path in PATHS:
        module = Path(path).stem
        for cls in ast.parse((root / path).read_bytes()).body:
            if isinstance(cls, ast.ClassDef):
                names.extend(f'{module}.{cls.name}.{f.name}' for f in cls.body
                             if isinstance(f, ast.FunctionDef) and f.name.startswith('test_'))
    cases = root / 'conformance/suites'
    (cases / 'python').rename(cases / 'core')
    try:
        result = diagnostic_suite.run_suite(dict(conformance=root / 'conformance', python=root / 'python',
                                                  packages=packages), MODULES, ['test_real_apply'], root.parent,
                                            incident=(root / sdk_delta.EXAMPLE).read_bytes())
    finally:
        (cases / 'core').rename(cases / 'python')
    require(result['count'] == count and len(names) == count + 1
            and sorted(result['tests'] + result['excluded']) == sorted(names)
            and result['failures'] == 0 and not result['errors'] and not result['details'])
    return result


def drill(repo, state, packages, proposal, evidence):
    require(digest(proposal) == sdk_lease_review.PRODUCT and digest(evidence) == sdk_lease_review.RESULT)
    files = evidence['files']
    raw = migration_delivery.original(repo, 'archive', sdk_delta.REV, '--', 'python', sdk_delta.EXAMPLE, *PATHS)
    require(sha256(raw).hexdigest() == ARCHIVE)
    objects = migration_delivery.original(repo, 'rev-parse', '--path-format=absolute', '--git-path', 'objects')
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch).resolve()
        root = tmp / 'sdk'
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            require(all(m.isfile() or m.isdir() for m in archive))
            archive.extractall(root, filter='data')
        env = dict(PATH='/usr/bin', HOME=str(tmp), GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_ALTERNATE_OBJECT_DIRECTORIES=objects.decode().strip(), GIT_ALLOW_PROTOCOL='', GIT_NO_LAZY_FETCH='1')

        def git(*args):
            return subprocess.check_output(['git', '--no-replace-objects', *args], cwd=root, env=env, timeout=15)

        git('init', '--quiet', '--template=')
        git('read-tree', sdk_delta.REV)
        require(git('write-tree').decode().strip() == BASE)
        baseline = tests(root, packages, 30)
        pending, backups = apply(root, proposal, files)
        require(len(pending) == 2 and not backups)
        src, text = pending[0]
        txn.write_source(root, src, text, error_cls=ValueError)
        # Discard the first response and restart planning from disk.
        for remaining in (1, 0):
            subprocess.run([sys.executable, '-IB', '-c', RECOVER, root, str(remaining)], check=True,
                           input=json.dumps([proposal, files]).encode(), timeout=15, env=env)
        pending, backups = apply(root, proposal, files)
        require(not pending and len(backups) == 2)
        git('add', '--', *files)
        require(git('write-tree').decode().strip() == TREE)
        require(git('diff', '--cached', '--name-only', sdk_delta.REV).decode().splitlines() == sorted(files))
        git('diff', '--cached', '--check', sdk_delta.REV)
        for name, pin in files.items():
            require(sha256(git('show', ':' + name)).hexdigest() == pin)
        candidate = tests(root, packages, 35)
        for name in reversed(list(files)):
            src = read(root, name)
            txn.check_base(src, files[name], ValueError)
            original = backups[name].read_bytes()
            require(sha256(original).hexdigest() == sdk_expiry.BASE[name])
            txn.write_source(root, src, original.decode(), error_cls=ValueError)
        git('add', '--', *files)
        restored = git('write-tree').decode().strip()
        require(restored == BASE and tests(root, packages, 30) == baseline)
    return dict(revision=sdk_delta.REV, base=BASE, tree=TREE, restored=restored, baseline=baseline,
                candidate=candidate, writes=2, retry_writes=0, patch=sdk_lease_review.PATCH,
                scope='private Git index and edit backups only', **sdk_expiry.LIMITS)


def scope():
    return [ARCHIVE, BASE, TREE, digest(Path(__file__).read_text()), digest(Path(txn.__file__).read_text()),
            digest(Path(diagnostic_suite.__file__).read_text())]


def register(work, stages, member, packages):
    link = stages.get('lease_review')
    if work.snapshot != migration_delivery.V76 or not link:
        return
    check = link['record']
    product, = [k for k, row in work.records.items() if row['kind'] == sdk_lease_review.REPAIR]

    def run():
        require(sdk_lease_review.current(work.state, dict(snapshot=work.snapshot, lease_review=link)))
        result = drill(Path(member['root']), work.state, packages, work.results[product], work.results[check])
        require(digest(result) == RESULT)
        return result

    key = work.add('ozma-sdk', KIND, scope(), run, parents=[product, check], heavy=True)
    if key in work.results:
        stages['sdk_integration'] = dict(record=key, **work.results[key])


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    check = queue['lease_review']['record']
    proof = read(check, sdk_lease_review.CHECK)
    require(proof['digest'] == sdk_lease_review.RESULT)
    product, = [k for k, pin in proof['scope']['parents'].items() if pin == sdk_lease_review.PRODUCT]
    candidate = read(product, sdk_lease_review.REPAIR)
    require(candidate['digest'] == sdk_lease_review.PRODUCT)
    binding = dict(project='ozma-sdk', kind=KIND, snapshot=migration_delivery.V76, inputs=digest(scope()),
                   parents={product: candidate['digest'], check: proof['digest']})
    key = digest(binding)
    row = read(key, KIND)
    require(digest(row['scope']) == key and digest(row['result']) == row['digest'] == RESULT)
    link = dict(record=key, **row['result'])
    require(all(digest(src.get('sdk_integration')) == digest(link) for src in (stages, queue)))
