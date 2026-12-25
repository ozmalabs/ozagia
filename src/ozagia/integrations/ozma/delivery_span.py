"""Project a verified delivery into partial observations of receipt publication."""
import os
from pathlib import Path
import time

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import delivery_replay, delivery_selection, sdk_events, span_intake
from .catalog_follow import once
from .local_authority import require
from .sdk_premerge import capacity_slot


def project(records, epoch, key, observed):
    """Link receipts by their dependencies. File timestamps describe the receipts only."""
    events = []
    for edge, purpose, parents in (
        ('admission','selection',()), ('claim','execution',(0,)), ('return','execution',(1,)),
        ('restart','replay',(2,)), ('private','verification',(3,)), ('hosted','verification',(4,)),
        ('readback','observation',(5,)), ('integration','verification',(5,)),
        ('reconciled','verification',(6,7)),
    ):
        row, written = records[edge]
        require(type(written) is int and 0 < written <= observed < 2**64)
        require(row.get('dispatch_authorized',edge!='return') is False and row.get('approval') is row.get('acceptance') is None
                and row.get('publication_authorized',False) is row.get('live_handover',False) is False)
        events.append(dict(schema='org.ozma.span/1', source='ozagia', epoch=epoch, occurrence=key,
                           id=digest([key,edge,row]), attempt='receipt1', graph=dict(owner='ozagia',id='delivery',revision=epoch),
                           edge=edge, direction='forward', purpose=purpose, phase='completed', basis='observed',
                           actor='receipt-reader', coverage='partial', time_ns=str(written), observed_ns=str(observed),
                           predecessors=['ozagia/'+epoch+'/'+events[i]['id'] for i in parents]))
    return events


def capture(inputs, output, integration):
    request = parse(load(inputs['template']))
    require(digest(request) == inputs['pin'])
    controls, lock = Path(request['controls']), Path(request['lock'])
    key = delivery_selection.identity(span_intake.MERGED, inputs['revision'])
    folder = inputs['journal']/key
    scope = folder/'work/delivery'
    private = inputs['output']
    observer = inputs['hosted']/'observer-run'
    files = dict(admission=folder/'start.json', claim=scope/'owner-transfer.json',
                 restart=scope/'cycle.json', private=private/'launch.json', hosted=observer/'comparison/review.json',
                 readback=observer/'comparison/readback.json', integration=observer/'lanes.json',
                 reconciled=private/'reconciled.json')
    files['return'] = scope/'owner-return.json'
    dirs = {d:d.lstat() for d in (output,output.parent,controls,controls.parent,folder,scope,observer,private)}
    fixed = {p:stamp(p) for p in (*files.values(),inputs['template'],lock)}

    def guard():
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
            require(not any(os.path.lexists(d/n) for n in ('STOP','PAUSE')))
        require(all(s and p.resolve(strict=True)==p and stamp(p)==s for p,s in fixed.items()))
        require(output.stat().st_uid==os.geteuid() and not output.stat().st_mode&0o077)

    guard()
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in
                    (inputs['journal'],inputs['hosted'],private,controls,inputs['incoming'],inputs['objects'])))
    with sdk_events.owner(output):
        result = delivery_replay.reopen(inputs,key,guard)
        require(result['sdk']==span_intake.MERGED and result['integration']==integration)
        with capacity_slot(lock,output,controls,True):
            guard()
            records = {k:(parse(load(p)),p.stat().st_mtime_ns) for k,p in files.items()}
            lanes = records['integration'][0]
            require(digest(lanes)==result['observer'] and records['reconciled'][0]==result
                    and records['admission'][0]['key']==records['private'][0]['key']==key
                    and records['claim'][0]==lanes['local_claim'] and records['return'][0]==lanes['ownership_return'])
            epoch = lanes['snapshot']
            binding = [key,epoch,integration,digest(records),digest(Path(__file__).read_text())]
            path,pin = once(output,'delivery',binding,lambda:project(records,epoch,key,time.time_ns()),guard)
            events = parse(load(path))
            require(events==project(records,epoch,key,int(events[0]['observed_ns'])))
            guard()
            return dict(receipt=pin, events=len(events), coverage='partial', integration=integration,
                        acceptance=None, approval=None, dispatch_authorized=False, live_handover=False)
