"""Reproduce the SDK scheduler regression, verify its repair and reverse in isolated processes."""
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

from ozagia.core import consumer_intake, delivery_ci, migration_delivery
from ozagia.core.delta_order import SANDBOX
from ozagia.core.work_generation import digest

BASE = 'fd4c7f28d4dbb632c06e6143879a0b4d0a6cb858'
FIX = 'bab30e99029bd0d43edda19ca970b83b8c68c643'
PIN = '435e42cd51be984b9781c0e92bcf721cd3747ae37fbf0265aeab09b7e0d4a661'
ARCHIVES = {BASE: '76029d6d06640a4458041e08edcbfdf9f0548f81dc1c3b4079fa4ef919122498',
            FIX: 'b62fb9df9c67c91f7bd220460694429ba45ebccfd166fffd353fb022cf26363e'}
SOURCE = 'python/ozma_sdk/ozmaqueue_schedule.py'
TEST = 'conformance/suites/python/test_queue_schedule.py'
FILES = ['conformance/suites/python/test_native_schedule.py', TEST, SOURCE,
         'rust/crates/ozma-queue/src/schedule.rs', 'rust/crates/ozma-queue/tests/schedule.rs']
KIND = 'sdk-schedule-regression-v1'
CI = 'sdk-schedule-integration-v1'
RUN = '''import sys, unittest, json
sys.path[:0] = ['/sdk/python', '/sdk/conformance/suites/python']
import test_queue_schedule as tests
suite = unittest.defaultTestLoader.loadTestsFromModule(tests)
names = [test.id() for group in suite for test in group]
class Results(unittest.TestResult):
    def addFailure(self, test, err): self.failures.append((test, err[0].__name__))
    def addError(self, test, err): self.errors.append((test, err[0].__name__))
result = Results()
suite.run(result)
def failed(rows): return {t.id(): name for t,name in rows}
if result.testsRun != len(names) or result.skipped or result.expectedFailures or result.unexpectedSuccesses:
    raise ValueError('incomplete scheduler check')
print(json.dumps(dict(tests=names, failures=failed(result.failures), errors=failed(result.errors))))'''


def expected():
    prefix = 'test_queue_schedule.ScheduleTests.test_'
    names = [prefix + name for name in ('concurrent_ticks', 'exhausted_tick_counter_is_isolated',
             'last_representable_occurrence_does_not_block_others', 'migration_persists_pending_schedules',
             'missed_overlap_pause_cancel', 'restart_and_occurrence_identity', 'single_flight_after_skipped_intervals')]
    bad = dict(tests=names, failures={names[3]: 'AssertionError'}, errors={name: 'OverflowError' for name in names[1:3]})
    return dict(baseline=bad, candidate=dict(tests=names, failures={}, errors={}), restored=bad,
                scope='isolated Python schedule regression only', approval=None, acceptance=None,
                dispatch_authorized=False, live_handover=False)


def replay(repo, scratch):
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        root = Path(tmp)
        for revision, pin in ARCHIVES.items():
            raw = migration_delivery.original(repo, 'archive', revision, '--', 'python/ozma_sdk', TEST)
            delivery_ci.require(sha256(raw).hexdigest() == pin)
            with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                delivery_ci.require(all(m.isfile() or m.isdir() for m in archive))
                archive.extractall(root / revision, filter='data')
        # Keep the new regression suite identical across all three runs.
        result = expected()
        for phase, revision in [('baseline', BASE), ('candidate', FIX), ('restored', BASE)]:
            cmd = [*SANDBOX, '--ro-bind', root / revision, '/sdk', '--ro-bind', root / FIX / TEST,
                   '/sdk/' + TEST, '/usr/bin/python3', '-IB', '-c', RUN]
            actual = consumer_intake.parse(subprocess.check_output(cmd, timeout=30))
            if digest(actual) != digest(result[phase]):
                raise ValueError('unexpected scheduler regression: ' + json.dumps(actual, sort_keys=True))
            result[phase] = actual
        return result


def scope():
    return [ARCHIVES, PIN, SANDBOX, digest(Path(__file__).read_text())]


def capture(repo, folder):
    raw = consumer_intake.load(folder / (FIX + '.json'))
    delivery_ci.require(raw is not None and sha256(raw).hexdigest() == PIN)
    rows = consumer_intake.parse(raw)
    runs = {name: (workflow, number, jobs) for (name, (workflow, _, jobs)), number in
            zip(delivery_ci.RUNS.items(), (50928508056, 50928508074, 50928507996), strict=True)}
    runs['Live projections'] = (463006756, 50928507979, {'live-projections': 11})
    ci = delivery_ci.inspect_commit(rows, FIX, runs)
    live, = [row for row in rows if row['name'] == 'Live projections']
    steps = {step['name'] for step in live['jobs'][0]['steps']}
    git = migration_delivery.original
    delivery_ci.require(ci['verified'] and {'Test Rust crates', 'Run queue and native action tests'} <= steps
                        and git(repo, 'show', '-s', '--format=%P', FIX).decode().strip() == BASE
                        and git(repo, 'diff', '--no-renames', '--name-only', BASE, FIX).decode().splitlines() == FILES)
    return dict(ci, parent=BASE, files=FILES, capture=PIN, regression=digest(expected()))


def audit(repo, folder, snapshot, parent, checksum, read):
    def validate(kind, parents, result):
        key = digest(dict(project='ozma-sdk', kind=kind, snapshot=snapshot, inputs=digest(scope()), parents=parents))
        row = read(key, kind)
        delivery_ci.require(digest(row['scope']) == key and digest(row['result']) == row['digest'] == digest(result))
        return key

    check = validate(KIND, {}, expected())
    report = capture(repo, folder)
    proof = validate(CI, {check: digest(expected()), parent: checksum}, report)
    return dict(record=proof, check=check, revision=FIX, **report)
