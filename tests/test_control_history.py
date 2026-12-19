from hashlib import sha256
import json

import pytest

from ozagia.core.control_history import control_path


def test_current_legacy_control_only_reused_with_exact_scope(tmp_path):
    probe = dict(line=12)
    old = tmp_path / ("probe-" + sha256(json.dumps(probe).encode()).hexdigest() + ".json")
    raw = json.dumps(dict(task="t", revision="r", snapshot="s", probe=probe, outcome="detected"))
    old.write_text(raw)
    assert control_path(tmp_path, "t", "r", "s", probe) == old
    others = [
        control_path(tmp_path, *scope, probe)
        for scope in [("x", "r", "s"), ("t", "x", "s"), ("t", "r", "x")]
    ]
    assert len(set(others)) == 3 and all(not path.exists() for path in others)
    others[0].write_text(raw)
    with pytest.raises(ValueError):
        control_path(tmp_path, "x", "r", "s", probe)
    assert old.read_text() == raw


def test_interrupt_cannot_start_another_attempt(tmp_path):
    probe = dict(line=3)
    path = control_path(tmp_path, "t", "r", "s", probe)
    path.write_text(
        json.dumps(dict(task="t", revision="r", snapshot="s", probe=probe, outcome="interrupted"))
    )
    assert control_path(tmp_path, "t", "r", "s", probe) == path
    path.write_text(json.dumps(dict(probe=probe, outcome="interrupted")))
    with pytest.raises(ValueError):
        control_path(tmp_path, "t", "r", "s", probe)
