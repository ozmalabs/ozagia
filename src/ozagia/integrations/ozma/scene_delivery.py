"""Verify the direct SDK scene pushes and the current watcher selection independently."""
from hashlib import sha256
import json
import os

from ozagia.core import bootstrap_review
from ozagia.core.consumer_intake import load, parse, stamp, unique
from ozagia.core.migration_delivery import original
from . import delivery_intake, portfolio_event, scene_revision as scene, sdk_portfolio_readers
from .local_authority import require

RUNS = '3e47bbef4764fe04f062013f6e4762a9474d39200d37242b5d05ce2bb358047b'
NATIVE = '82b0d2c26bb44458244225c8fc29fa8786905d0238bf687a438c2dddf38a7706'
BROWSER = 'cc1531ff4b3e853930e1f277c3c948972a0559e12600c4ba24700b680589801f'


def inventory(rows):
    require(len(rows)==len({r['databaseId'] for r in rows})==8)
    result = []
    jobs = set()
    for revision in (scene.FIRST,scene.TIP):
        runs = [r for r in rows if r['headSha']==revision]
        require(len(runs)==4 and {r['workflowDatabaseId'] for r in runs}=={443561846,445076985,440446556,463006756})
        require(all(r['event']=='push' and r['headBranch']=='main' and r['attempt']==1 and r['status']=='completed'
                    and r['conclusion']=='success' for r in runs))
        group = [j for r in runs for j in r['jobs']]
        steps = [s for j in group for s in j['steps']]
        require(len(group)==8 and len(steps)==85 and all(s['conclusion']=='success' for s in steps))
        require(all(j['status']=='completed' and j['conclusion']=='success' for j in group))
        jobs.update(j['databaseId'] for j in group)
        result.append(dict(revision=revision,runs=[r['databaseId'] for r in runs],jobs=len(group),steps=len(steps)))
    require(len(jobs)==16)
    return result


def compare(sdk,evidence,controls,guard):
    status = controls/'event-status.json'
    paths = [evidence/n for n in ('runs.json','native-child.log','browser-sdk.log')]
    fixed = {p:stamp(p) for p in (*paths,status)}

    def current():
        guard()
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(not any(os.path.lexists(d/n) for d in (sdk,sdk/'.ozagia',evidence,controls,controls.parent)
                        for n in ('STOP','PAUSE')))

    current()
    rows,native,browser = [load(p) for p in paths]
    require([sha256(x).hexdigest() for x in (rows,native,browser)]==[RUNS,NATIVE,BROWSER])
    require(b'9 passed' in native and b'no page errors' in browser)
    pushes = inventory(parse(rows))
    scene.verify(original,sdk,original(sdk,'show','-s','--format=%H %P %T','HEAD').decode().split())
    status_row = json.loads(load(status),object_pairs_hook=unique)
    require(status_row.get('phase')=='idle' and type(status_row.get('next_wake_us')) is int)
    portfolio_event.confirm_watcher(controls,status_row)
    queue,review = bootstrap_review.read_pair(controls)
    key = queue['sdk_tip']['record']
    record = bootstrap_review.read_record(controls/('generated-'+queue['snapshot']),key,queue['snapshot'])
    ranked = sdk_portfolio_readers.select(controls.parent,current)
    intake = delivery_intake.validate(queue,status_row,ranked,scene.TIP,record)
    require(bootstrap_review.read_pair(controls)==(queue,review))
    current()
    return dict(status='matched',task='scene',merged=scene.TIP,tree=scene.TREE,authorship='external',
                pushes=pushes,capture=RUNS,intake=intake,priority=ranked['ranked'][0],native=NATIVE,browser=BROWSER,
                approval=None,acceptance=None,publication_authorized=False,dispatch_authorized=False,live_handover=False)
