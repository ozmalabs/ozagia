from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

import pytest

from ozagia.core.renewal_review import inspect_bundle


def test_bound_review_and_negative_controls(tmp_path):
    now = datetime.now(timezone.utc)
    batch = dict(tasks=['x'],revision='r',expires_at=(now+timedelta(hours=1)).isoformat())
    record = tmp_path/'record.json'
    manifest = tmp_path/'manifest.json'
    digest = sha256(b'one').hexdigest()
    for name in ('input','output'):
        (tmp_path/name).write_bytes(b'one')
    pins = {'input':digest}
    doc = dict(tasks=['x'],revision='r',inputs=pins,artifacts={'output':digest})
    row = dict(scope=dict(batch,snapshot='s',verifier='v'),status='review_required',approval=None,
               dispatch_authorized=False,started_at=now.isoformat(),finished_at=now.isoformat())

    def write(raw):
        manifest.write_text(raw)
        row['evidence'] = {'x':sha256(manifest.read_bytes()).hexdigest()}
        record.write_text(json.dumps(row))

    def check(**changes):
        args = dict(snapshot='s',batch=batch,verifier='v',pins=pins,artifacts={'output'},repos={},now=now)
        return inspect_bundle(record,tmp_path,tmp_path,**(args|changes))

    write(json.dumps(doc))
    assert check()['approval'] is None and check()['status']=='integrity_checked'
    for change in [dict(snapshot='other'),dict(now=now+timedelta(hours=1)),dict(verifier='other'),
                   dict(artifacts={'output','missing'}),dict(repos={'other':'r'})]:
        with pytest.raises(ValueError):
            check(**change)
    for raw in ['{"tasks":[], '+json.dumps(doc)[1:],json.dumps(dict(doc,revision='other')),
                json.dumps(dict(doc,artifacts={'../output':digest}))]:
        write(raw)
        with pytest.raises(ValueError):
            check()
    write(json.dumps(doc))
    manifest.write_text('{}')
    with pytest.raises(ValueError):
        check()
    write(json.dumps(doc))
    (tmp_path/'input').write_bytes(b'changed')
    with pytest.raises(ValueError):
        check()
    (tmp_path/'input').write_bytes(b'one')
    (tmp_path/'output').unlink()
    (tmp_path/'output').symlink_to(tmp_path/'input')
    with pytest.raises(ValueError):
        check()
