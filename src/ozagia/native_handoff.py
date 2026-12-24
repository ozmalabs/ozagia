"""Single-operation client checkpoint for the disposable loopback drill only."""
import json
import os
from tempfile import NamedTemporaryFile

from . import native_fencing as drill
from .core import access, project_registry


def _scope(demo, client, gate):
    if (os.environ.get('OZAGIA_STATE_DIR') or client not in drill.CLIENTS
            or gate not in demo.gates):
        raise ValueError('invalid drill scope')
    projects = project_registry.read_registry(demo.root)
    workspace = demo.root / 'workspace'
    active = [p for p in projects['projects'] if p['state'] == 'active'
              and p['project_id'] == drill.PROJECT]
    if (len(active) != 1 or active[0]['root'] != str(workspace)
            or active[0]['state_dir'] is not None):
        raise ValueError('project changed')
    return dict(fixture=str(demo.root), project_revision=projects['revision'],
                issuer=drill.ISSUER, client=client, project=drill.PROJECT,
                grant_revision=access.read_registry(workspace)['revision'],
                gate=gate, intent=demo.gates[gate])


def _save(path, checkpoint):
    # Publish only a complete file. A second process cannot replace an outstanding
    # operation, even if the first process died before sending its confirmation.
    with NamedTemporaryFile(dir=path.parent) as stream:
        stream.write(drill._canonical(checkpoint).encode())
        stream.flush()
        os.fsync(stream.fileno())
        os.link(stream.name, path)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _load(path, scope):
    if path.is_symlink() or not path.is_file():
        raise ValueError('missing or invalid checkpoint')
    with path.open('rb') as stream:
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError('oversized checkpoint')
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get('request'), dict):
        raise ValueError('invalid checkpoint')
    request = data['request']
    expected = dict(version=1, scope=scope, request=request)
    if raw != drill._canonical(expected).encode():
        raise ValueError('checkpoint scope changed')
    _check_request(request, scope)
    return request


def _check_request(request, scope):
    fields = ('client', 'project', 'grant_revision', 'gate', 'intent')
    if (not isinstance(request, dict) or any(request.get(k) != scope[k] for k in fields)
            or request.get('decision') != 'rejected' or not request.get('operation_id')):
        raise ValueError('review scope changed')


def _run(demo, client, gate, rpc, *, recover):
    """One explicit rejection or lookup only. Never infer permission from disk."""
    scope = _scope(demo, client, gate)
    path = demo.root / f'{client}.pending'
    if recover:
        request = _load(path, scope)
    else:
        if path.exists():
            raise ValueError('checkpoint exists')
        request = rpc('review', gate)
        _check_request(request, scope)
        _save(path, dict(version=1, scope=scope, request=request))
    if _scope(demo, client, gate) != scope:
        raise ValueError('scope changed')
    reply = rpc('lookup' if recover else 'confirm', request)
    if _scope(demo, client, gate) != scope:
        raise ValueError('scope changed')
    if not isinstance(reply, dict):
        raise ValueError('invalid receipt')
    if 'denied' in reply:
        raise ValueError(reply['denied'])
    status = reply.get('status')
    if (reply.get('operation_id') != request['operation_id']
            or status not in ('committed', 'absent', 'unsubmitted')
            or (status == 'committed' and not reply.get('record_id'))):
        raise ValueError('invalid receipt')
    return reply
