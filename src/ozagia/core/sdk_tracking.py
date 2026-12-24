"""Observe a successor's local SDK tracking ref without inheriting prior comparisons."""
from pathlib import Path
import re

from ozagia.core import consumer_intake, sdk_tip
from ozagia.core.connected_fixture import TRACKING_SNAPSHOTS, V78 as V78, V79, V80
from ozagia.core.work_generation import digest

KIND = 'sdk-tracking-observation-v1'


def report(tip):
    if tip not in (None, 'invalid') and (not isinstance(tip, str) or not re.fullmatch('[0-9a-f]{40}', tip)):
        raise ValueError('invalid tracking observation')
    return dict(tracking=tip, source='local loose origin/main', candidate_ci=None,
                status='tracking_unavailable' if tip in (None, 'invalid') else 'revision_review_required',
                **sdk_tip.sdk_expiry.LIMITS)


def inputs(tip):
    return [tip, digest(Path(__file__).read_text()), digest(Path(sdk_tip.__file__).read_text())]


def register(work, stages):
    if work.snapshot not in TRACKING_SNAPSHOTS:
        return
    tip = sdk_tip.observe(sdk_tip.tracking(work.state))
    key = work.add('ozma-sdk', KIND, inputs(tip), lambda: report(tip))
    if key in work.results:
        if digest(work.results[key]) != digest(report(tip)):
            raise ValueError('changed SDK observation')
        stages['sdk_tip'] = dict(record=key, **report(tip))


def audit(graph, stages, queue, read, state=None):
    if graph['snapshot_digest'] not in TRACKING_SNAPSHOTS:
        return
    tip = queue['sdk_tip']['tracking']
    result = report(tip)
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=graph['snapshot_digest'], inputs=digest(inputs(tip)), parents={}))
    if (graph['snapshot_digest'] == V79 and tip == 'b9ab5883ab8a86caa43f25588731cd3451219f9f'
            and stages.get('sdk_tip', {}).get('record') == 'af4f943146268ce7d4107978e053fa3ff48efb50db1a242cd862fbcda8c4222b'):
        # Only the pinned e655cc71 reader's original v79 observation profile.
        # Registration always measures the actual running sources.
        legacy=[tip,'e36bee38774e3427afb2a6f62f21e941f66d34c0da873675789d3a1d7c0259f5',
                '8536844c74994bc2488cf84980363311a06174c6e2424e037278b019f5cd1088']
        prior=digest(dict(project='ozma-sdk',kind=KIND,snapshot=V79,inputs=digest(legacy),parents={}))
        if stages['sdk_tip'].get('record')==prior:
            key=prior
    if (graph['snapshot_digest'] == V80 and tip == 'c7576bc8ea9d684ee45583746ee525d930793839'
            and stages.get('sdk_tip', {}).get('record') == '0b9da51f51fd5d2c4134530d66f668b23347ba4a9cea6996f92cf3c0d05a62e6'):
        # Exact pre-renewal v80 observation. Never use this key for registration.
        legacy = [tip,'abe8f489bbda528ba0762e894f2cd3577c1a27a7ad4ea3032ebe930e1ea684b0',
                  '8536844c74994bc2488cf84980363311a06174c6e2424e037278b019f5cd1088']
        key = digest(dict(project='ozma-sdk',kind=KIND,snapshot=V80,inputs=digest(legacy),parents={}))
    row = read(key, KIND)
    if (digest(row['scope']) != key or row['digest'] != digest(result) or digest(row['result']) != row['digest']
            or digest(dict(record=key, **result)) != digest(stages['sdk_tip'])
            or digest(stages['sdk_tip']) != digest(queue['sdk_tip'])):
        raise ValueError('unbound successor tracking claim')
    if state is not None and sdk_tip.observe(sdk_tip.tracking(state)) != tip:
        raise consumer_intake.InputChanged('reassess local SDK tracking ref')
