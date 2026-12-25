import json
import subprocess
import sys

import pytest

from ozagia.integrations.ozma import delivery_group as group


def test_process_scopes_and_pins(tmp_path,monkeypatch):
    monkeypatch.setattr(group.delivery_event,'subject',lambda inputs:dict(key='key'))
    monkeypatch.setenv('GH_TOKEN','test-placeholder')
    template=tmp_path/'template'
    template.write_text(json.dumps(dict(controls='controls',lock='capacity')))
    inputs=dict(template=template,journal=tmp_path/'journal',output='private',base='base',revision='revision',
                proposal_branch='dev/branch',hosted='hosted',notice='notice')
    cmds=group.commands(inputs,'wake','state','prior','pin','after')
    assert set(cmds)=={'trigger','event','private','hosted','after'}
    assert cmds['after'][4:7]==['--after','after','--os-check']
    assert cmds['trigger'][-4:]==['--previous','prior','--previous-submission','pin']
    assert cmds['private'][5]==str(tmp_path/'journal/key') and '--notice' not in cmds['private']
    assert cmds['hosted'][-4:]==['--hosted','hosted','--notice','notice']
    assert all(cmd[3].startswith('ozagia.integrations.ozma.delivery_') for cmd in cmds.values())
    assert {k for k in cmds if 'GH_TOKEN' in group.environment(k)}=={'event','hosted'}


@pytest.mark.skipif(not hasattr(group.os,'pidfd_open'), reason='Linux observer')
@pytest.mark.parametrize('fault',['none','reader','writer'])
def test_reader_failure_preserves_writer(tmp_path,fault):
    cmd=[sys.executable,'-IB','-c']
    wait='import sys; sys.stdin.read()'
    with subprocess.Popen([*cmd,'raise SystemExit(2)' if fault=='writer' else wait],stdin=subprocess.PIPE) as child:
        try:
            reader='raise SystemExit(2)' if fault=='reader' else 'print("{}")'
            if fault=='writer':
                import select
                fd=group.os.pidfd_open(child.pid)
                try:
                    assert select.select([fd],[],[],5)[0]
                finally:
                    group.os.close(fd)
            if fault=='none':
                assert group.observe([*cmd,reader],'private',child,tmp_path)=={}
            else:
                with pytest.raises(PermissionError):
                    group.observe([*cmd,reader],'private',child,tmp_path)
            if fault!='writer':
                assert child.poll() is None
        finally:
            child.stdin.close()
