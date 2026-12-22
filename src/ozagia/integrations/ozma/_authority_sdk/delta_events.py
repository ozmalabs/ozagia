# SPDX-License-Identifier: MIT
"""Portable signed envelopes for OzmaDelta ledger records."""

import hashlib
import json
import re

from . import delta_evidence
from .delta_ledger import _json

_SCHEMA = 'org.ozma.delta-event/1'
_RECORD_KEYS = {'point', 'scope', 'kind', 'ref', 'parents'}
_POINT = re.compile(r'[0-9a-f]{64}\Z')
FAILURE_KIND = 'org.ozma.test-failure/1'


def _failure(ref):
    if (type(ref) is not dict or set(ref) != {'project', 'head', 'signal', 'exit'}
            or type(ref['exit']) is not int or not 1 <= ref['exit'] <= 255
            or not isinstance(ref['head'], str) or not re.fullmatch('[0-9a-f]{40}', ref['head'])
            or any(not isinstance(ref[k], str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', ref[k])
                   for k in ('project', 'signal'))):
        raise ValueError('invalid test failure')
    return ref


def record_failure(ledger, scope, *, project, head, signal, exit_code, parents=()):
    """Append a minimal failure notification. Include the run point as a parent when available."""
    ref = _failure({'project': project, 'head': head, 'signal': signal, 'exit': exit_code})
    return ledger.append(scope, FAILURE_KIND, ref, parents=parents)


def failure_notification(event, *, scope, project, signer, public_key):
    """Convert a verified event for a host-selected subscription to a local review input."""
    row = verify_event(event, keys={signer: public_key})
    if row['scope'] != scope or row['kind'] != FAILURE_KIND:
        raise PermissionError('unexpected failure stream')
    ref = _failure(row['ref'])
    if ref['project'] != project:
        raise PermissionError('unexpected failure project')
    return {**ref, 'id': row['point']}


def _validate_record(record):
    if not isinstance(record, dict) or set(record) != _RECORD_KEYS:
        raise ValueError('expected one ledger record')
    point, scope, kind, ref, parents = (record[k] for k in ('point', 'scope', 'kind', 'ref', 'parents'))
    if not isinstance(point, str) or not _POINT.fullmatch(point):
        raise ValueError('invalid ledger point')
    if not all(isinstance(value, str) and value for value in (scope, kind)):
        raise ValueError('scope and kind must be non-empty strings')
    if not isinstance(parents, list) or any(
        not isinstance(p, str) or not _POINT.fullmatch(p) for p in parents
    ):
        raise ValueError('parents must be an ordered list of point strings')
    if len(set(parents)) != len(parents):
        raise ValueError('duplicate parent')
    if json.loads(_json(ref)) != ref:
        raise ValueError('expected JSON reference')
    identity = _json([scope, kind, ref, parents])
    expected = hashlib.sha256(identity.encode('utf-8')).hexdigest()
    if expected != point:
        raise ValueError('ledger point does not match record')


def envelope(record, *, signer, private_key):
    """Create a signed event; signer is a non-empty caller-defined key identifier."""
    if not isinstance(signer, str) or not signer:
        raise ValueError('signer must be a non-empty string')
    _validate_record(record)
    return {
        'schema': _SCHEMA,
        'record': json.loads(_json(record)),
        'signer': signer,
        'signature': delta_evidence.attest(record, private_key),
    }


def verify_event(event, *, keys):
    """Verify an event against caller-pinned signer keys and return its record."""
    if not isinstance(event, dict) or set(event) != {'schema', 'record', 'signer', 'signature'}:
        raise ValueError('invalid delta event shape')
    if event['schema'] != _SCHEMA:
        raise ValueError('unsupported delta event schema')
    signer = event['signer']
    if not isinstance(signer, str) or not signer:
        raise ValueError('invalid signer')
    if signer not in keys:
        raise ValueError('untrusted signer')
    _validate_record(event['record'])
    delta_evidence.verify(event['record'], event['signature'], keys[signer])
    return json.loads(_json(event['record']))
