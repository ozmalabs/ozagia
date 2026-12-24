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
