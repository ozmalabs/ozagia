import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading

import pytest

from ozagia.program_graph import live, model, sessions, storage


@pytest.fixture
def root(tmp_path, monkeypatch):
    crate = tmp_path / "crate"
    shutil.copytree(
        Path(__file__).parents[1] / "examples/program-graph",
        crate,
        ignore=shutil.ignore_patterns("target", ".ozagia"),
    )
    source = crate / "src/lib.rs"
    # Both +1 edits pass independently. Their combination exceeds the budget.
    source.write_bytes(source.read_bytes() + b"pub fn cost() -> u32 { 2 + 4 }\n")
    doc = model.ingest("src/lib.rs", source.read_bytes(), authority="graph")
    (crate / "program.json").write_text(json.dumps(doc))
    with (crate / "tests/contract.rs").open("a") as f:
        f.write("\n#[test] fn budget() { assert!(ozagia_graph_pilot::cost() <= 7); }\n")
    return crate


def change(session, before, after):
    nodes = model.current(session.doc)["nodes"]
    (key,) = [
        k
        for k, n in nodes.items()
        if n["kind"] == "integer_literal" and base64.b64decode(n["data"]) == before.encode()
    ]
    return dict(op="integer", id=key, before=before, after=after)


def cargo(folder):
    result = subprocess.run(
        ["cargo", "test", "--locked", "--offline"],
        cwd=folder,
        env={**os.environ, "CARGO_TARGET_DIR": str(folder / "target")},
        capture_output=True,
    )
    if result.returncode:
        assert b"budget ... FAILED" in result.stdout, result.stderr
    return result.returncode == 0


@pytest.mark.skipif(not shutil.which("cargo"), reason="requires cargo")
@pytest.mark.parametrize("other,passes", [("3", True), ("5", False)])
def test_independent_runs_then_revalidate_combination(root, other, passes):
    barrier = threading.Barrier(2)
    paths = []

    def run(folder):
        paths.append(folder)
        if len(paths) <= 2:
            barrier.wait(timeout=15)
        return cargo(folder)

    with sessions.begin(root) as first, sessions.begin(root) as second:
        first.propose([change(first, "2", "3")])
        second.propose([change(second, "4", other)])
        with ThreadPoolExecutor(2) as pool:
            assert all(pool.map(lambda s: s.validate(run), (first, second)))
        assert paths[0] != paths[1]
        assert first.preview_together(second, cargo) is passes
        head = first.publish(run)["head"]
        assert len(paths) == 2
        if passes:
            result = second.publish(run)
            assert result["rebased"] and result["parent"] == head
            assert "3 + 3" in (root / "src/lib.rs").read_text()
        else:
            with pytest.raises(ValueError, match="rebased validation"):
                second.publish(run)
            assert storage.status(root)["head"] == head
            assert "3 + 4" in (root / "src/lib.rs").read_text()
        assert len(paths) == 3


def test_live_clash_visible_in_another_process_and_resolved_before_testing(root):
    with sessions.begin(root) as a, sessions.begin(root) as b:
        stream = live.watch(root, interval=0.001)
        assert next(stream)["proposals"] == []
        op = change(a, "2", "3")
        assert not a.reserve(reads=[], writes=[op["id"]])
        clash = b.propose([change(b, "2", "1"), change(b, "4", "3")])
        assert not a.propose([op])
        assert clash == a.clashes() == next(stream)["clashes"]
        assert clash[0]["nodes"] == [op["id"]]
        code = "from ozagia.program_graph.live import view; import sys,json,pathlib; print(json.dumps(view(pathlib.Path(sys.argv[1]))))"
        assert (
            json.loads(subprocess.check_output([sys.executable, "-c", code, root]))["clashes"]
            == clash
        )
        with pytest.raises(ValueError, match="live conflict"):
            b.validate(lambda _: pytest.fail("should not run"))
        assert b.refresh(drop=[op["id"]]) == []
        assert not a.clashes() and not next(stream)["clashes"]
        a.publish(lambda _: True)
        b.refresh()
        assert b.base == storage.status(root)["head"]
        b.publish(lambda folder: "3 + 3" in (folder / "src/lib.rs").read_text())
    assert live.view(root)["proposals"] == []


def test_inputs_changed_or_read_clash(root):
    with sessions.begin(root) as a, sessions.begin(root) as b:
        op = change(a, "2", "1")
        a.propose([op])
        assert b.propose([change(b, "4", "3")], reads=[op["id"]])
        a.publish(lambda _: True)
        with pytest.raises(ValueError, match="conflict"):
            b.publish(lambda _: True)
        b.refresh(drop=[op["id"]])
        (root / "contracts.json").write_text("[]")
        with pytest.raises(ValueError, match="inputs changed"):
            b.publish(lambda _: True)


def test_interactive_reservation_visible_and_released_on_eof(root):
    with sessions.begin(root) as second:
        op = change(second, "2", "3")
        with subprocess.Popen(
            [sys.executable, "-m", "ozagia.program_graph", "--root", str(root), "session"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as proc:
            assert json.loads(proc.stdout.readline())["base"] == second.base
            print(
                json.dumps({"action": "reserve", "reads": [], "writes": [op["id"]]}),
                file=proc.stdin,
                flush=True,
            )
            assert not json.loads(proc.stdout.readline())["clashes"]
            assert second.propose([op])
            print('{"action":"clashes"}', file=proc.stdin, flush=True)
            assert json.loads(proc.stdout.readline())["clashes"][0]["waiting"] == second.id
            proc.stdin.close()
            assert proc.wait(timeout=10) == 0
        assert second.clashes() == []


def test_head_advances_during_validation(root):
    with sessions.begin(root) as a, sessions.begin(root) as b:
        a.propose([change(a, "2", "3")])
        b.propose([change(b, "4", "3")])
        seen = []

        def runner(crate):
            seen.append((crate / "src/lib.rs").read_text())
            if len(seen) == 1:
                a.publish(lambda _: True)
            return True

        assert b.publish(runner)["rebased"]
        assert len(seen) == 2 and "2 + 3" in seen[0] and "3 + 3" in seen[1]


@pytest.mark.skipif(not shutil.which("cargo"), reason="requires cargo")
def test_two_cli_publishers_can_resolve_without_restarting(root):
    command = [
        sys.executable,
        "-m",
        "ozagia.program_graph",
        "--root",
        str(root),
        "session",
        "--cargo",
    ]

    def send(proc, **msg):
        print(json.dumps(msg), file=proc.stdin, flush=True)
        response = json.loads(proc.stdout.readline())
        assert "error" not in response, response
        return response

    with sessions.begin(root) as snapshot:
        a = change(snapshot, "2", "3")
        b = change(snapshot, "4", "3")
        head = snapshot.base
    with (
        subprocess.Popen(
            command, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as first,
        subprocess.Popen(
            command, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as second,
    ):
        for proc in (first, second):
            assert json.loads(proc.stdout.readline())["base"] == head
        send(first, action="reserve", reads=[], writes=[a["id"]])
        assert send(second, action="propose", operations=[a, b])["clashes"]
        assert send(first, action="clashes")["clashes"]
        assert not send(second, action="refresh", drop=[a["id"]])["clashes"]
        assert not send(first, action="propose", operations=[a])["clashes"]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda proc: send(proc, action="validate"), (first, second)))
        assert all(r["passed"] for r in results)
        one = send(first, action="publish", expected=head, apply=True)["published"]
        two = send(second, action="publish", expected=head, apply=True)["published"]
        assert two["parent"] == one["head"] and two["rebased"]
        assert storage.status(root)["head"] == two["head"]
        assert "3 + 3" in (root / "src/lib.rs").read_text()
