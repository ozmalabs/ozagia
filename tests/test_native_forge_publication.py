import json
import os
from contextlib import ExitStack
from multiprocessing import get_context

import pytest

from ozagia.native_forge import Client
from ozagia.native_forge_publication import _grants, publish, rehearsal
from ozagia.native_publication import MAIN, StalePublication, _Bare


@pytest.fixture
def lab():
    with ExitStack() as stack:
        controller = rehearsal(stack)
        root = controller.client.root
        yield controller, _Bare(root)
    assert not root.exists()


def _lost_reply(root, expected, integration):
    advance = _Bare.advance

    def crash(repo, base, proposed):
        advance(repo, base, proposed)
        os._exit(73)

    _Bare.advance = crash
    publish(Client(root, "host", authorize=_grants), integration=integration, expected=expected)


def test_restart_after_ref_commit(lab):
    c, repo = lab
    assert repo.head() == c.expected
    args = (c.client.root, c.expected, c.receipt["point"])
    child = get_context("spawn").Process(target=_lost_reply, args=args)
    child.start()
    child.join(30)
    assert child.exitcode == 73
    commit = repo.head()
    assert commit != c.expected
    assert repo.git("show", "main:README.md") == "Apple orchard"
    assert repo.git("rev-parse", "main^") == c.expected
    recorded = json.loads(repo.git("log", "-1", "--format=%B", MAIN))
    assert recorded["integration"] == c.receipt
    assert recorded["reviewers"] == ["bea", "cy"]
    assert recorded["tree"] == repo.git("rev-parse", "main^{tree}")
    assert c.view()["rows"][0]["id"] == "publish"
    assert commit in c.open("publish")["rows"][0]["detail"]
    assert c.result == dict(recorded, commit=commit)
    assert c.open("reconcile") == c.view()
    assert c.back() is None
    assert repo.git("rev-list", "--count", MAIN) == "2"
    assert repo.head() == commit


@pytest.mark.parametrize("race", [False, True])
def test_competing_commit(lab, race, monkeypatch):
    c, repo = lab
    output = c.client.root / c.receipt["output"]
    original = output.read_bytes()
    competitor = repo.commit(repo.git("rev-parse", "main^{tree}"), {"other": True}, c.expected)
    advance = _Bare.advance

    def compete(remote, base, proposed):
        advance(remote, base, competitor)
        advance(remote, base, proposed)

    if race:
        monkeypatch.setattr(_Bare, "advance", compete)
    else:
        repo.advance(c.expected, competitor)
    with pytest.raises(StalePublication, match=f"base={c.expected} current={competitor} proposed="):
        c.open("publish")
    with pytest.raises(ValueError, match="pre-review"):
        publish(c.client, integration=c.receipt["point"], expected=competitor)
    assert repo.head() == competitor
    assert output.read_bytes() == original
    assert c.client.view()["base"] == c.receipt["generation"]


@pytest.mark.parametrize(
    "revoked",
    [
        ("host", "publish"),
        ("host", "integrate"),
        ("bea", "review"),
        ("cy", "read"),
        ("ci", "check"),
    ],
)
def test_live_evidence_permissions(lab, revoked):
    c, repo = lab

    def grants(actor, action):
        return (actor, action) != revoked and _grants(actor, action)

    host = Client(c.client.root, "host", authorize=grants)
    with pytest.raises(PermissionError):
        publish(host, integration=c.receipt["point"], expected=c.expected)
    assert repo.head() == c.expected


def test_wrong_point_and_damaged_output(lab):
    c, repo = lab
    with pytest.raises(ValueError, match="stale integration"):
        publish(c.client, integration=c.receipt["decision"], expected=c.expected)
    output = c.client.root / c.receipt["output"]
    output.write_bytes((c.client.root / "source.ozma").read_bytes())
    with pytest.raises(ValueError, match="unexpected head"):
        c.open("publish")
    assert repo.head() == c.expected


def test_same_tree_different_receipt_is_not_success(lab):
    c, repo = lab
    c.open("publish")
    other = repo.commit(c.result["tree"], {"publisher": "other"}, c.expected)
    repo.advance(c.result["commit"], other)
    with pytest.raises(StalePublication):
        c.open("reconcile")
    assert repo.head() == other


def test_superseding_proposal_blocks_publication(lab):
    c, repo = lab
    Client(c.client.root, "ada", authorize=_grants).propose(
        {"file:README.md": b"Pear orchard\n"},
        base=c.receipt["generation"],
        title="Pear",
        issue="task:8",
        session="session:4",
    )
    with pytest.raises(ValueError, match="stale decision"):
        c.open("publish")
    assert repo.head() == c.expected


def test_changed_repository_config_refused(lab):
    c, repo = lab
    with (repo.path / "config").open("a") as f:
        f.write("\n# drift\n")
    with pytest.raises(ValueError, match="invalid rehearsal"):
        c.open("publish")
    assert repo.head() == c.expected


def test_no_inherited_git_destination_or_hooks(tmp_path, monkeypatch):
    trap = tmp_path / "reference-transaction"
    trap.write_text("#!/bin/sh\nexit 1\n")
    trap.chmod(0o700)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "other.git"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.hooksPath")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(tmp_path))
    with ExitStack() as stack:
        c = rehearsal(stack)
        repo = _Bare(c.client.root)
        c.open("publish")
        assert repo.head() == c.result["commit"]
        assert not (tmp_path / "other.git").exists()
        repo.git("symbolic-ref", MAIN, "refs/heads/other")
        with pytest.raises((ValueError, OSError)):
            c.open("reconcile")
