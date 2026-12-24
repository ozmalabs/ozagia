import json
import subprocess

import pytest

from ozagia.core import controller_hls as hls
from ozagia.integrations.ozma import sdk_media as media


@pytest.mark.parametrize("fault", ["none", "line", "edition", "setup", "version", "exit", "empty"])
def test_edition_failure_identity(fault):
    phases = [
        [media.EDITION, stage, "failed" if stage == "call" else "passed"]
        for stage in ("setup", "call", "teardown")
    ]
    output = (hls.TEST + ":1269: in " + media.EDITION + "\n").encode()
    output += b"AssertionError: assert 'offer-theatrical' == 'offer-director-cut'\n"
    if fault == "line":
        output = output.replace(b":1269:", b":1270:")
    if fault == "edition":
        output = output.replace(b"offer-theatrical", b"other")
    if fault == "setup":
        phases[0][2] = "failed"
    result = dict(hls.VERSIONS, phases=phases)
    if fault == "version":
        result["fastapi"] = "changed"
    output += json.dumps(result).encode()
    proc = subprocess.CompletedProcess(
        [], 0 if fault == "exit" else 1, b"" if fault == "empty" else output
    )
    if fault == "none":
        assert media.inspect_edition(proc, True) == phases
    else:
        with pytest.raises(PermissionError):
            media.inspect_edition(proc, True)


@pytest.mark.parametrize('fault',['ok','context','name','line','duplicate','extra','syntax'])
def test_gateway_reconstructs_exact_hunks(fault):
    import difflib
    name='controller/state.py'
    base='pass\n'*12
    after=('broken (\n' if fault=='syntax' else 'a=1\n')+base+'b=2\n'
    patch=''.join(difflib.unified_diff(base.splitlines(True),after.splitlines(True),'a/'+name,'b/'+name))
    if fault=='context':
        base='a=0\n'+base
    if fault=='name':
        name='controller/api.py'
    if fault=='line':
        patch=patch.replace('@@ -1,','@@ -2,')
    if fault=='duplicate':
        patch+=patch
    if fault=='extra':
        patch+='unexpected\n'
    if fault=='ok':
        assert media.gateway_product(name,base,patch)==after
    else:
        with pytest.raises(SyntaxError if fault=='syntax' else PermissionError):
            media.gateway_product(name,base,patch)


@pytest.mark.parametrize('fault',['ok','exit','missing','swapped','failed','version','repeat'])
def test_gateway_checks_each_phase(fault):
    expected=[[name,phase,'passed'] for name in ('one','two') for phase in ('setup','call','teardown')]
    phases=[row[:] for row in expected]
    if fault=='missing':
        phases.pop()
    if fault=='swapped':
        phases.reverse()
    if fault=='failed':
        phases[1][-1]='failed'
    if fault=='repeat':
        phases=expected=phases[:3]*2
    data=dict(hls.VERSIONS,phases=phases)
    if fault=='version':
        data['fastapi']='other'
    proc=subprocess.CompletedProcess([],int(fault=='exit'),stdout=json.dumps(data).encode())
    if fault=='ok':
        media.gateway_phases(proc,expected,2)
    else:
        with pytest.raises(PermissionError):
            media.gateway_phases(proc,expected,2)
