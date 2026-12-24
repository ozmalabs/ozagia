import json
import os
from types import SimpleNamespace

import pytest

from ozagia.integrations.ozma import delivery_owner as handoff


@pytest.mark.parametrize('fault', ['unowned', 'active', 'pause', 'interrupted', 'changed', 'partial', 'timeout'])
def test_private_scope_fails_closed(tmp_path, fault):
    args = SimpleNamespace(folder=tmp_path / 'operation', sdk=tmp_path / 'sdk', controls=tmp_path / 'controls')
    for d in (args.folder, args.sdk, args.controls):
        d.mkdir(mode=0o700)
    if fault == 'unowned':
        with pytest.raises(RuntimeError):
            handoff.excluded(tmp_path)
    elif fault == 'active':
        with handoff.sdk_events.owner(tmp_path):
            assert handoff.excluded(tmp_path)
            with pytest.raises(handoff.sdk_events.ScopeBusy):
                handoff.transfer(args, [])
        assert not (tmp_path / 'owner-start.json').exists()
    elif fault in ('timeout', 'partial'):
        r, w = os.pipe()
        with os.fdopen(r, 'rb', buffering=0) as stream:
            if fault == 'partial':
                os.write(w, b'{')
                os.close(w)
            with pytest.raises(PermissionError):
                handoff.line(stream, 0.1)
            if fault == 'timeout':
                os.close(w)
    else:
        if fault == 'pause':
            (args.controls / 'PAUSE').touch()
        else:
            (tmp_path / 'owner-start.json').write_text('{}')
            if fault == 'changed':
                row = dict(scope='other', prior=12, successor=13)
                (tmp_path / 'owner-transfer.json').write_text(json.dumps(row))
        with pytest.raises(PermissionError):
            handoff.transfer(args, [])
        assert not any(args.folder.iterdir())
