"""Run the pinned SDK Delta suites with a missing-example control."""
from hashlib import sha256
import io
from pathlib import Path
import tarfile
import tempfile

from ozagia.core import diagnostic_suite, sdk_rollback, sdk_successor
from ozagia.core.work_generation import digest

KIND = 'sdk-delta-operations-v1'
REV = 'c4f3ba7b1d8111f880a39c7fd950319d7acc03b4'
ARCHIVE = 'f0ae2fa8e2f1d116065f10b212ca17de915042f328f6198462c552a903ea99fa'
EXAMPLE = 'examples/infrastructure/incident.py'
INCIDENT = '76d555613bffd4f5d55b04bcc81371418047550915ad1e10456701b7115905d6'
MODULES = ['test_delta_' + n for n in ('lease', 'ledger', 'obligations', 'operations')]
BEFORE = '8e7ba6633ef91854a5c38185d58b85176952692213ee9b468f8f56ca239c8047'
AFTER = '07619beffec6d20711274dd7e0b754d15de424b76e67797f699d66df39d638e2'


def scope():
    return [REV, ARCHIVE, digest(Path(__file__).read_text()), digest(Path(diagnostic_suite.__file__).read_text())]


def validate(result):
    if (set(result) != {'before', 'after', 'incident'} or result['incident'] != INCIDENT
            or digest(result['before']) != BEFORE or digest(result['after']) != AFTER):
        raise ValueError('unexpected Delta suite observations')


def compare(root, state, packages):
    git = sdk_rollback.drift.delivery.original
    paths = ['conformance/suites/python/' + m + '.py' for m in MODULES]
    raw = git(root, 'archive', REV, '--', 'python', EXAMPLE, *paths)
    if (sha256(raw).hexdigest() != ARCHIVE
            or git(root, 'show', '-s', '--format=%P', REV).decode().strip() != sdk_successor.REV):
        raise ValueError('changed Delta input')
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if not all(m.isfile() or m.isdir() for m in archive):
                raise ValueError('indirect Delta input')
            archive.extractall(tmp, filter='data')
        (tmp / 'conformance/suites/python').rename(tmp / 'conformance/suites/core')
        example = (tmp / EXAMPLE).read_bytes()
        if sha256(example).hexdigest() != INCIDENT:
            raise ValueError('unexpected incident example')
        mounts = dict(conformance=tmp / 'conformance', python=tmp / 'python', packages=packages)
        before = diagnostic_suite.run_suite(mounts, MODULES, [], tmp)
        after = diagnostic_suite.run_suite(mounts, MODULES, [], tmp, incident=example)
    result = dict(before=before, after=after, incident=INCIDENT)
    validate(result)
    return result


def register(work, stages, member, packages):
    if work.snapshot != sdk_successor.V76 or 'sdk_rollback' not in stages:
        return
    work.add('ozma-sdk', KIND, scope(), lambda: compare(Path(member['root']), work.state, packages),
             heavy=True, parents=[stages['sdk_rollback']['record']])


def audit(graph, jobs, read):
    if graph['snapshot_digest'] != sdk_successor.V76:
        return
    key, = [k for k, job in jobs.items() if job['kind'] == KIND]
    parent, = [k for k, job in jobs.items() if job['kind'] == sdk_rollback.KIND]
    row = read(key, KIND)
    binding = dict(project='ozma-sdk', kind=KIND, snapshot=sdk_successor.V76, inputs=digest(scope()),
                   parents={parent: read(parent, sdk_rollback.KIND)['digest']})
    if not (digest(binding) == key == digest(row['scope']) and digest(row['result']) == row['digest']):
        raise ValueError('detached Delta evidence')
    validate(row['result'])
