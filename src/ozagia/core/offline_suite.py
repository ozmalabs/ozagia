"""Offline unittest observations from a reviewed read-only source projection."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core.coverage_probe import change, probes


RUN = '''import contextlib,io,json,sys,unittest
sys.path[:0]=['conformance/suites/core','tools','python','/packages']
spec=json.loads(sys.argv[1])
def flatten(suite):
    for entry in suite:
        if isinstance(entry,unittest.TestSuite):yield from flatten(entry)
        else:yield entry
cases=[]
for module in spec['modules']:
    tests=list(flatten(unittest.defaultTestLoader.loadTestsFromName(module)))
    if not tests or any(not t.id().startswith(module+'.') for t in tests):
        raise ValueError('unavailable test module: '+module)
    cases.extend(tests)
excluded=[t.id() for t in cases if t.id().split('.')[-1] in spec['exclude']]
if sorted(t.split('.')[-1] for t in excluded)!=sorted(spec['exclude']):
    raise ValueError('changed exclusions')
selected=[t for t in cases if t.id() not in excluded]
ids=[t.id() for t in selected]
if not ids or len(ids)!=len(set(ids)):raise ValueError('ambiguous inventory')
with contextlib.redirect_stdout(io.StringIO()):
    result=unittest.TextTestRunner(stream=io.StringIO()).run(unittest.TestSuite(selected))
if result.testsRun!=len(ids) or result.skipped or result.unexpectedSuccesses or result.expectedFailures:
    raise RuntimeError('incomplete suite')
print(json.dumps(dict(count=len(ids),tests=ids,excluded=excluded,
    failures=len(result.failures),failed_tests=[t.id() for t,_ in result.failures],
    errors=[t.id() for t,_ in result.errors])))'''


def run_suite(mounts, modules, exclude, scratch, *, objects=None, overlay=None):
    """Only host-selected directories, module names and explicit exclusions."""
    if (not modules or len(set(modules))!=len(modules)
            or any(not re.fullmatch('test_[a-z0-9_]+', m) for m in (*modules,*exclude))
            or not set(mounts)<= {'tools','conformance','python','spec','packages'}):
        raise ValueError('invalid suite scope')
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        cmd = ['bwrap','--unshare-all','--die-with-parent','--ro-bind','/usr','/usr',
               '--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64','--proc','/proc',
               '--dev','/dev','--tmpfs','/tmp','--dir','/work','--clearenv','--setenv','PATH','/usr/bin',
               '--setenv','HOME','/tmp','--setenv','LC_ALL','C.UTF-8']
        for key, path in mounts.items():
            cmd.extend(['--ro-bind',str(Path(path).resolve()),'/packages' if key=='packages' else '/work/'+key])
        if objects:
            git = Path(tmp)/'git'
            (git/'refs/heads').mkdir(parents=True)
            (git/'objects').mkdir()
            (git/'HEAD').write_text('ref: refs/heads/main\n')
            cmd.extend(['--ro-bind',str(git),'/work/.git','--ro-bind',str(objects),'/work/.git/objects'])
        if overlay:
            name, raw = overlay
            if not re.fullmatch('tools/[a-z0-9_]+[.]py',name):
                raise ValueError('invalid control path')
            override = Path(tmp)/'control.py'
            override.write_bytes(raw)
            cmd.extend(['--ro-bind',str(override),'/work/'+name])
        cmd.extend(['--chdir','/work','/usr/bin/python3','-IB','-c',RUN,
                    json.dumps(dict(modules=modules,exclude=exclude))])
        return json.loads(subprocess.check_output(cmd,timeout=45))


def observe(packet, modules, exclude, result, inputs):
    if (not inputs or not result['tests'] or result['count']!=len(result['tests'])
            or len(set(result['tests']))!=len(result['tests'])
            or {t.split('.')[0] for t in result['tests']}!=set(modules)
            or sorted(t.split('.')[-1] for t in result['excluded'])!=sorted(exclude)):
        raise ValueError('incomplete observation')
    return dict(task=packet['task']['id'],snapshot=packet['snapshot'],revision=packet['revision'],
                status='blocked' if result['errors'] or result['failures'] else 'suite_passed',
                inputs=inputs,result=result,runner=sha256(RUN.encode()).hexdigest(),executed=True,
                qualification='unassessed',approval=None,dispatch_authorized=False)


def followups(index, modules, exclude, inputs, limit=24):
    """Bind each control to the entire reviewed suite and its source inventory."""
    seen = set()
    controls = []
    for module in modules:
        test = f'conformance/suites/core/{module}.py'
        for probe in probes(dict(evidence=[dict(path=test)],gaps=[]),index,limit):
            key = (probe['source'],probe['line'],probe['column'])
            if key in seen:
                continue
            seen.add(key)
            controls.append(dict(probe,modules=list(modules),exclude=list(exclude),inputs=inputs))
    return controls[:limit]


def compare_control(files, probe, baseline, mounts, scratch):
    """A crash, skipped case or changed inventory cannot establish assertion coverage."""
    if (baseline['errors'] or baseline['failures'] or not baseline['count']
            or sha256(files[probe['test']]).hexdigest()!=probe['test_sha256']):
        raise ValueError('unusable baseline')
    edited = change(files[probe['source']],probe)
    changed = run_suite(mounts,probe['modules'],probe['exclude'],scratch,overlay=(probe['source'],edited))
    if changed['tests']!=baseline['tests'] or changed['excluded']!=baseline['excluded']:
        raise ValueError('suite inventory changed')
    outcome = 'survived'
    if changed['errors']:
        outcome = 'error_review'
    elif changed['failures']:
        outcome = 'detected'
    return dict(probe=probe,outcome=outcome,control=changed,mutant_sha256=sha256(edited).hexdigest(),
                approval=None,dispatch_authorized=False)
