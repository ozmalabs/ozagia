import json
from pathlib import Path
import shutil

import pytest

from ozagia.integrations.ozma.inference_rollout import audit, initialize
from test_inference_rollout import setup_trial


def test_restored_copy_fails_checkpoint_and_expired_decisions_remain_auditable(tmp_path):
    host, args, sign, graph = setup_trial(tmp_path)
    path = Path(host.owner.path)
    initial = audit(path, "lab", keys=host.keys)
    backup = tmp_path / "backup.db"
    shutil.copyfile(path, backup)
    first = host.promote(*args, event=sign(), previous=initial)["checkpoint"]
    assert first["count"] == 1
    second = host.rollback(event=sign("rollback", 1), previous=first)["checkpoint"]
    host.owner.clock = lambda: 3000
    assert audit(path, "lab", keys=host.keys, previous=first) == second
    assert second["revision"] == initial["revision"] == graph["revision"]
    assert second["generation"] == 2
    with pytest.raises(ValueError):
        audit(backup, "lab", keys=host.keys, previous=second)
    for raw in ("operator", "glimmer", "signature", "decision"):
        assert raw not in json.dumps(second)


def test_tracking_damage_is_not_silently_repaired(tmp_path):
    host, args, sign, _ = setup_trial(tmp_path)
    host.promote(*args, event=sign())
    with host.owner._transaction() as db:
        db.execute("DROP TRIGGER inference_epoch_INSERT")
    with pytest.raises(ValueError, match="tracking triggers"):
        initialize(host.owner, "lab")
    with pytest.raises(ValueError, match="tracking triggers"):
        host.rollback(event=sign("rollback", 1))
    with pytest.raises(ValueError, match="tracking triggers"):
        audit(host.owner.path, "lab", keys=host.keys)


def test_missing_counter_cannot_reset_generation_after_restart(tmp_path):
    host, args, sign, _ = setup_trial(tmp_path)
    host.promote(*args, event=sign())
    with host.owner._transaction() as db:
        db.execute("DELETE FROM inference_generation")
    with pytest.raises(ValueError, match="Initialize"):
        initialize(host.owner, "lab")


def test_failed_precondition_commits_nothing(tmp_path):
    host, args, sign, graph = setup_trial(tmp_path)
    prior = audit(host.owner.path, "lab", keys=host.keys)
    with pytest.raises(ValueError):
        host.promote(*args, event=sign(), previous=dict(prior, digest="f" * 64))
    assert host.history() == [] and host.owner.snapshot("lab") == graph
    assert audit(host.owner.path, "lab", keys=host.keys) == prior


def test_external_write_requires_reconciliation_with_checkpoint(tmp_path):
    host, args, sign, graph = setup_trial(tmp_path)
    initial = audit(host.owner.path, "lab", keys=host.keys)
    host.owner.publish(graph, expected=graph["revision"])
    with pytest.raises(ValueError, match="generation gap"):
        host.promote(*args, event=sign(generation=1), previous=initial)
    assert host.history() == []


def test_cli_returns_checkpoint_only(tmp_path, monkeypatch, capsys):
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from ozagia.integrations.ozma.inference_rollout import main

    host, args, sign, _ = setup_trial(tmp_path)
    previous = tmp_path / "previous.json"
    previous.write_text(json.dumps(audit(host.owner.path, "lab", keys=host.keys)))
    expected = host.promote(*args, event=sign())["checkpoint"]
    pem = tmp_path / "public.pem"
    pem.write_bytes(host.key.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
    monkeypatch.setattr(
        "sys.argv",
        [
            "audit",
            host.owner.path,
            "--mesh",
            "lab",
            "--key",
            "operator",
            str(pem),
            "--previous",
            str(previous),
        ],
    )
    main()
    assert json.loads(capsys.readouterr().out) == expected
