"""The console's automatic gate evaluator: off by default, refused where the console cannot write, and stoppable."""
from __future__ import annotations

import pytest

from auto_gate_fixtures import PROJECT, audit_lines, decisions, linked_goal, registration, repo, set_policy
from auto_gate_fixtures import validated_gate
from ozagia import console
from ozagia.core import gate_policy as gp
from ozagia.core.outcomes import store as store_module


@pytest.fixture(autouse=True)
def fresh_caches(monkeypatch):
    gp._CACHE.clear()
    monkeypatch.setattr(store_module, "_read_cache", {})
    yield
    gp._CACHE.clear()


class _IdentityProvider:
    """Stands in for an OIDC client where only the write checks are exercised."""


def test_the_evaluator_is_off_by_default_and_the_flag_is_parsed(tmp_path):
    root = repo(tmp_path)
    server = console.create_server(root, port=0, token="token-value", projects=[registration(root)],
                                   manage_registry=False)
    try:
        assert server.auto_decider is None
    finally:
        server.server_close()
    assert console.build_parser().parse_args([]).auto_decide_interval is None
    assert console.build_parser().parse_args(["--auto-decide-interval", "30"]).auto_decide_interval == 30


@pytest.mark.parametrize("value", [14, 0, -1, True])
def test_intervals_below_fifteen_seconds_or_not_whole_numbers_are_refused(tmp_path, value):
    root = repo(tmp_path)
    with pytest.raises(console.ConsoleError, match="at least 15"):
        console.create_server(root, port=0, token="token-value", projects=[registration(root)],
                              manage_registry=False, auto_decide_interval=value)


def test_a_public_read_only_console_never_runs_the_evaluator(tmp_path):
    root = repo(tmp_path)
    with pytest.raises(console.ConsoleError, match="public read-only"):
        console.create_server(root, host="0.0.0.0", allow_remote=True, public_read_only=True, port=0,
                             projects=[registration(root)], manage_registry=False, auto_decide_interval=15)


def test_a_signed_in_console_without_remote_writes_refuses_the_evaluator(tmp_path):
    root = repo(tmp_path)
    with pytest.raises(console.ConsoleError, match="accepts writes"):
        console.create_server(root, port=0, oidc=_IdentityProvider(), public_url="http://127.0.0.1:9",
                              projects=[registration(root)], manage_registry=False,
                              allow_remote_writes=False, auto_decide_interval=15)


def test_a_remote_token_console_refuses_the_evaluator(tmp_path):
    root = repo(tmp_path)
    with pytest.raises(console.ConsoleError, match="accepts writes"):
        console.create_server(root, host="0.0.0.0", allow_remote=True, token="token-value", port=0,
                              projects=[registration(root)], manage_registry=False, auto_decide_interval=15)


def test_a_local_token_console_runs_the_evaluator_when_asked(tmp_path):
    root = repo(tmp_path)
    server = console.create_server(root, port=0, token="token-value", projects=[registration(root)],
                                   manage_registry=False, auto_decide_interval=15)
    try:
        assert server.auto_decider is not None and server.auto_decider.interval == 15
        assert server.auto_decider._thread is None   # built, not started until serve() runs it
    finally:
        server.server_close()


def test_a_pass_approves_policy_gates_and_audits_them_then_the_thread_stops(tmp_path):
    root = repo(tmp_path)
    store = linked_goal(root, "goal-auto")
    validated_gate(root, store, "goal-auto", "gate-auto")
    set_policy(root, decision="automatic")
    server = console.create_server(root, port=0, token="token-value", projects=[registration(root)],
                                   manage_registry=False, auto_decide_interval=15)
    try:
        decider = server.auto_decider
        rows = decider.tick()
        assert [row["decided"] for row in rows] == [True]
        assert [item.actor for item in decisions(root)] == [f"policy:{PROJECT}@{PROJECT}.v1"]
        [entry] = [line for line in audit_lines(root) if line["route"] == "policy:auto-decide"]
        assert entry["status"] == 201 and entry["assurance_level"] == "automatic"
        assert decider.tick() == []   # the gate is decided; the next pass has nothing to do

        decider.start()
        thread = decider._thread
        assert thread is not None and thread.is_alive()
        decider.stop()
        assert not thread.is_alive()
    finally:
        server.server_close()


def test_serve_starts_the_evaluator_and_stops_it_with_the_server(tmp_path, monkeypatch, capsys):
    import threading
    import time

    root = repo(tmp_path)
    captured = []
    real_create = console.create_server

    def capture(*args, **kwargs):
        captured.append(real_create(*args, **kwargs))
        return captured[-1]

    monkeypatch.setattr(console, "create_server", capture)
    runner = threading.Thread(target=console.serve, args=(root,), daemon=True, kwargs={
        "port": 0, "token": "token-value", "projects": [registration(root)], "manage_registry": False,
        "auto_decide_interval": 15})
    runner.start()
    deadline = time.time() + 10
    while not captured or captured[0].auto_decider is None or captured[0].auto_decider._thread is None:
        assert time.time() < deadline, "the evaluator did not start"
        time.sleep(0.02)
    decider = captured[0].auto_decider
    assert decider._thread.is_alive()
    assert "Automatic gate decisions: every 15 seconds" in capsys.readouterr().out
    captured[0].shutdown()
    runner.join(timeout=10)
    assert not runner.is_alive()
    assert not decider._thread.is_alive()
