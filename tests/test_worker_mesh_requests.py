import json
from types import SimpleNamespace

from ozagia.harness import turn_mesh


def test_routed_turn_reports_actual_dispatch_id(monkeypatch):
    calls = []

    class Owner:
        clock = staticmethod(lambda: 1)

        def bind(self, *args, **kwargs):
            self.dispatch = kwargs["dispatch"]
            return SimpleNamespace(resolve=lambda *_: object())

    host = SimpleNamespace(
        launcher=None,
        mesh="mesh",
        owner=Owner(),
        principal="user",
        local_only=True,
        locks=None,
        disclosure="full",
    )

    def fake_request(*args, request_id, **kwargs):
        calls.append(request_id)
        ident = request_id
        host.owner.dispatch(
            host.principal, host.mesh, turn_mesh.QWEN, {"model": turn_mesh.QWEN}, {"id": ident}
        )

    monkeypatch.setattr(turn_mesh, "request", fake_request)
    seen = []
    assert (
        turn_mesh.routed_turn(
            host,
            lambda *a, **k: a[4]("Step", {"tokens": {"input": 1, "output": 1}}) or 0,
            SimpleNamespace(),
            "exe",
            ["--model", turn_mesh.QWEN],
            "p",
            lambda *_: None,
            task="general",
            cancellation=SimpleNamespace(requested=False),
            on_dispatch=seen.append,
        )
        == 0
    )
    assert seen == calls
    assert len(seen) == 1


def test_parallel_workers_keep_distinct_dispatches(tmp_path, monkeypatch):
    from ozagia.harness import coordinator

    monkeypatch.setenv("HOME", str(tmp_path))
    host = turn_mesh.default_mesh(tmp_path / "repo")

    def transport(state, exe, options, prompt, emit, **kwargs):
        emit("Step", {"tokens": {"input": 10, "output": 3}})
        emit("Ozagia", "finished")
        return 0

    monkeypatch.setattr(coordinator, "run_turn", transport)
    directory = tmp_path / "workers"
    worker = coordinator.Coordinator(
        "stub",
        ["--model", turn_mesh.QWEN],
        lambda *_: None,
        coordinator.WorkerCancellation(),
        directory,
    )
    worker.turn_mesh = host
    results = worker.batch(
        [coordinator.Assignment(title, title, 2) for title in ("Inspect A", "Inspect B")]
    )
    ids = []
    for _, status, _, ident in results:
        assert status == "Reported"
        (request,) = json.loads((directory / f"{ident}.json").read_bytes())["mesh_requests"]
        ids.append(request)
    assert len(set(ids)) == 2
    assert set(ids) == {row["request"] for row in host.owner.usage(host.mesh)}
