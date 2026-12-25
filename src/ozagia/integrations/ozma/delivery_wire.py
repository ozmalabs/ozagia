"""Compare the reviewed TypeScript SDK to one private delivery's temporary console."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from xml.etree import ElementTree

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import delivery_selection, sdk_events
from .catalog_follow import once
from .delivery_follow import returned_scope
from .local_authority import require
from .sdk_premerge import capacity_slot
from .stream_ci import JSON_MERGED, JSON_TREE

TEST = 'test_console_contract_on_pinned_sdk'
PROFILE = {
    'tests/test_console_wire.py':'1384bf93f94076cfef0db5feee39a04f1485a590',
    'tests/agent_harness.py':'a981278cdd807347a8b71b207986db03f09c86d2',
    'tests/test_console_runs.py':'f69b3559fcd28eef7a13d0ba62ad2e81604aea50',
    'src/ozagia/integrations/ozma/console_wire.py':'77653a7b6cc13297030990e3be7615e16500c45d',
}


def expected():
    return dict(sdk=JSON_MERGED, requests=6, frames=2, turns=1, submissions=2, console_instances=2,
                calls=[['runs',200],['submit',201],['submit',201],['run',200],['cancel',201],['events',200]],
                model='simulated',approval=None,acceptance=None,dispatch_authorized=False,live_handover=False)


def checked(raw):
    require(0<len(raw)<=65536)
    root = ElementTree.fromstring(raw)
    require(root.tag=='testsuites' and len(root)==1)
    suite = root[0]
    require(suite.tag=='testsuite' and len(suite)==1 and suite.get('tests')=='1'
            and all(suite.get(k)=='0' for k in ('skipped','errors','failures')))
    test = suite[0]
    require(test.tag=='testcase' and len(test)==1 and test.get('name')==TEST
            and test.get('classname')=='tests.test_console_wire')
    require(test[0].tag=='properties' and len(test[0])==1 and test[0][0].tag=='property'
            and test[0][0].get('name')=='sdk_console')
    observed = parse(test[0][0].attrib['value'].encode())
    require(digest(observed)==digest(expected()))
    return dict(observed,test=TEST,tree=JSON_TREE,status='passed')


def compare(folder, private, output, controls, lock, submission_pin):
    source = Path(__file__).resolve().parents[4]
    scope = folder/'work/delivery'
    sdk = scope/'sdk'
    dirs = {d:d.lstat() for d in (folder,folder.parent,scope.parent,scope,scope/'operation',sdk,source,
                                  private,output,output.parent,controls,controls.parent)}
    fixed = {p:stamp(p) for p in (folder/'submission.json',private/'comparison.json',private/'launch.json',lock)}
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in (folder,private,source,controls)))

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
            require(not any(os.path.lexists(root/n) for root in (d,d/'.ozagia') for n in ('STOP','PAUSE')))
        require(not os.path.lexists(scope/'held.json'))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077 for d in (private,output,folder)))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))

    guard()
    with returned_scope(output,guard,120), capacity_slot(lock,output,controls,True):
        guard()
        launch = parse(load(private/'launch.json'))
        proof = parse(load(private/'comparison.json'))
        submission = parse(load(folder/'submission.json'))
        require(launch['submission']==proof['submission']==submission_pin==digest(submission)
                and launch['comparison']==digest(proof) and launch['review']==proof['review']==submission['review']
                and launch['key']==proof['key']==folder.name and launch['sdk']==JSON_MERGED
                and launch['status']=='review_required' and proof['head']==submission['head']
                and proof['tree']==submission['tree'])
        require(all(row['approval'] is row['acceptance'] is None and row['dispatch_authorized'] is
                    row['publication_authorized'] is False for row in (launch,proof,submission)))
        revision = launch['source']
        require(delivery_selection.identity(JSON_MERGED,revision)==folder.name)
        require(original(source,'rev-parse','--show-toplevel').decode().strip()==str(source))

        def current():
            guard()
            require(original(source,'rev-parse','HEAD').decode().strip()==revision
                    and not original(source,'--no-optional-locks','status','--porcelain')
                    and original(sdk,'show','-s','--format=%H %T','HEAD').decode().split()==[JSON_MERGED,JSON_TREE])
            for name,blob in PROFILE.items():
                require(original(source,'rev-parse',revision+':'+name).decode().strip()==blob)

        def run():
            with tempfile.TemporaryDirectory(dir=output) as tmp:
                report = Path(tmp)/'wire.xml'
                env = dict(PATH=os.environ['PATH'], HOME=str(Path.home()), LANG='C.UTF-8',
                           PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',OZAGIA_CONSOLE_WIRE_SDK=str(sdk),
                           OZAGIA_CONSOLE_WIRE_CONTROLS=str(controls))
                current()
                subprocess.run([sys.executable,'-IB','-m','pytest','-q','--junitxml',report,
                                'tests/test_console_wire.py::'+TEST],cwd=source,env=env,timeout=300,
                               stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
                current()
                return checked(load(report))

        binding = [submission_pin,revision,digest(proof),JSON_MERGED,JSON_TREE,PROFILE]
        with sdk_events.dependent_owner(sdk) as check:
            path,pin = once(output,'wire',binding,run,lambda:check(current))
        result = parse(load(path))
        require(digest(result)==digest(dict(expected(),test=TEST,tree=JSON_TREE,status='passed')))
        current()
        return dict(result,submission=submission_pin,source=revision,receipt=pin)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder','private','output','controls','lock'):
        parser.add_argument('--'+name,required=True,type=lambda x:Path(x).absolute())
    parser.add_argument('--submission-pin',required=True)
    print(json.dumps(compare(**vars(parser.parse_args())),sort_keys=True))
