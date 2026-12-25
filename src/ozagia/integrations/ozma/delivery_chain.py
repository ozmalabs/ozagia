"""Follow an independently submitted PR from its local notice to retained reconciliation."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.project_backup import _publish_no_replace
from ozagia.core.work_generation import digest
from . import delivery_plan, delivery_watch, sdk_events
from .capture_check import wait_capture
from .local_authority import require
from .merge_notice import BRANCH, REF, URL
from .sdk_premerge import capacity_slot


def submitted(notice, proposal, comparison, pin):
    require(comparison['submission']==pin==digest(proposal) and comparison['review']==proposal['review']
            and proposal['repository']=='ozmalabs/ozagia' and proposal['base_branch']==BRANCH
            and proposal['head']==comparison['head']==notice['head'] and proposal['tree']==comparison['tree'])
    require(all(r['publication_authorized'] is r['dispatch_authorized'] is False
                and r['approval'] is r['acceptance'] is None for r in (proposal,comparison)))
    match = re.fullmatch(r'https://github\.com/ozmalabs/ozagia/pull/([1-9][0-9]{0,9})',notice['url'])
    require(match and set(notice)=={'url','head'})
    return int(match[1])


def initialize(observer, base, guard):
    require(re.fullmatch('[a-f0-9]{40}',base))

    def git(root,*args):
        guard()
        return subprocess.check_output(['git','-c','core.hooksPath=/dev/null',*args],cwd=root,timeout=120,
            env=dict(PATH='/usr/bin:/bin',HOME='/nonexistent',GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM='1',
                     GIT_NO_REPLACE_OBJECTS='1',GIT_TERMINAL_PROMPT='0',GIT_ALLOW_PROTOCOL='https'),
            stderr=subprocess.PIPE).decode().strip()

    def validate(root):
        for d in (root,root/'observer',root/'observer/.git',root/'comparison',root/'output',root/'output/suite'):
            require(d.resolve(strict=True)==d and d.is_dir() and not any(os.path.lexists(d/k) for k in ('STOP','PAUSE')))
        repo = root/'observer'
        require(git(repo,'config','--local','--get','remote.origin.url')==URL
                and not os.path.lexists(repo/'.git/objects/info/alternates') and git(repo,'rev-parse','HEAD')==base)
        tip = git(repo,'rev-parse','--verify',REF)
        if tip != base:
            response = parse(load(root/'comparison/response.json'))
            require(response['merged'] is True and response['sha']==tip)

    guard()
    if not os.path.lexists(observer):
        with tempfile.TemporaryDirectory(dir=observer.parent) as tmp:
            root = Path(tmp)/'stage'
            root.mkdir(mode=0o700)
            for name in ('comparison','output','output/suite'):
                (root/name).mkdir(mode=0o700)
            git(root,'clone','--template=','--quiet','--no-tags','--no-checkout','--single-branch','--branch',BRANCH,URL,'observer')
            validate(root)
            guard()
            _publish_no_replace(root,observer)
    validate(observer)
    guard()


def chain(folder, private, notice, template, output, controls, lock, submission_pin, template_pin):
    observer = output/'observer-run'
    dirs = {d:d.lstat() for d in (folder,folder.parent,private,notice.parent,template.parent,output,output.parent,controls,controls.parent)}
    fixed = {p:stamp(p) for p in (folder/'submission.json',private/'comparison.json',template,lock)}

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(info,d.lstat()))
            require(not any(os.path.lexists(d/k) for k in ('STOP','PAUSE')))
        require(all(before and p.resolve(strict=True)==p and stamp(p)==before for p,before in fixed.items()))
        require(all(d.stat().st_uid==os.geteuid() and not d.stat().st_mode&0o077 for d in (folder,private,output)))
        require(not os.path.lexists(folder/'work/delivery/held.json'))

    guard()
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in (folder,private,controls,template.parent)))
    require(digest(parse(load(template)))==template_pin)
    wait_capture(notice,dirs,guard,3600)
    fixed[notice] = stamp(notice)
    guard()
    proposal = parse(load(folder/'submission.json'))
    number = submitted(parse(load(notice)),proposal,parse(load(private/'comparison.json')),submission_pin)
    guard()
    plan = delivery_plan.discover(folder,controls,lock,template,template_pin,submission_pin,number,output)
    guard()
    with sdk_events.owner(output), capacity_slot(lock,output,controls,True):
        initialize(observer,proposal['base'],guard)
    guard()
    print(json.dumps(plan,sort_keys=True),flush=True)
    result = delivery_watch.watch(folder,private,observer,controls,lock,submission_pin,plan['plan'],watch_run=True)
    guard()
    return result


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder','private','notice','template','output','controls','lock'):
        parser.add_argument('--'+name,required=True,type=lambda p:Path(p).absolute())
    for name in ('submission-pin','template-pin'):
        parser.add_argument('--'+name,required=True)
    print(json.dumps(chain(**vars(parser.parse_args())),sort_keys=True))
