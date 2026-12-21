import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from ozagia.core.memory import DevMemory, build_index
from ozagia.integrations.ozma.ocelot import ENGINE, investigate, watch, sdk
from ozagia.integrations.ozma.ocelot import database_path


def example():
    nodes = [
        {
            "id": "policy",
            "kind": "Requirement",
            "revision": "r1",
            "maximum": 900,
            "unit": "seconds",
        },
        {
            "id": "config",
            "kind": "Configuration",
            "revision": "r2",
            "value": 1800,
            "unit": "seconds",
        },
        {"id": "service", "kind": "Rust", "revision": "r3"},
        {"id": "handbook", "kind": "Doc", "revision": "r4"},
        {"id": "check", "kind": "Evidence", "revision": "r5"},
    ]
    edges = [
        ["config", "constrained_by", "policy"],
        ["service", "consumes", "config"],
        ["handbook", "documents", "config"],
        ["check", "verifies", "service"],
    ]
    return sdk.request(nodes, edges, ["policy"], depth=3)


def test_cross_domain(tmp_path):
    graph = example()
    first = investigate(tmp_path, "auth", graph)
    rows = first["result"]["findings"]
    assert {(r["subject"], r["kind"]) for r in rows} == {
        ("config", "may_affect"),
        ("config", "contradiction"),
        ("service", "may_affect"),
        ("handbook", "may_affect"),
        ("check", "recheck"),
    }
    assert investigate(tmp_path, "auth", graph) == first
    next(n for n in graph["nodes"] if n["id"] == "config").update(revision="r6", value=800)
    last = investigate(tmp_path, "auth", graph, expected=first["point"])
    assert last["superseded"] and any(
        f["kind"] == "within_bound" for f in last["result"]["findings"]
    )
    with pytest.raises(ValueError, match="stale"):
        investigate(tmp_path, "auth", graph, expected=first["point"])
    assert sdk.History(database_path(tmp_path), "auth").latest(first["point"]) == first


def test_installed_transport_parallel():
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda _: sdk.assess(ENGINE, example()), range(8)))
    assert all(item == results[0] for item in results)
    with pytest.raises(ValueError):
        sdk.Ocelot(ENGINE.path, "0" * 64).evaluate(example())


def test_context_and_watch(tmp_path):
    (tmp_path / "src").mkdir()
    source = tmp_path / "src/logic.py"
    source.write_text("def calculate(): return 10\n")
    (tmp_path / "src/client.py").write_text("from src.logic import calculate\n")
    dump = tmp_path / ".ozagia/graph.json"
    build_index(tmp_path, dump, include_git=False)
    mem = DevMemory(dump, root=tmp_path)
    pack = mem.context("src/logic.py")
    assert any(f["subject"] == "file:src/client.py" for f in pack["reasoning"]["findings"])
    assert pack["budget"]["estimated_tokens"] <= pack["budget"]["budget_tokens"]
    assert not database_path(tmp_path).exists()
    old = watch(mem, "src/logic.py")
    source.write_text("def calculate(): return 20\n")
    mem.reingest(["src/logic.py"], write=False)
    assert sdk.History(database_path(tmp_path), old["scope"]).latest()["point"] == old["point"]
    mem.reingest(["src/logic.py"])
    assert mem.reasoning_updates[0]["superseded"]
    assert json.dumps(mem.reasoning_updates)
    source.unlink()
    mem.reingest(["src/logic.py"])
    assert mem.reasoning_updates[0]["status"] == "missing anchor"
    source.write_text("def calculate(): return 30\n")
    mem.reingest(["src/logic.py"])
    assert mem.reasoning_updates[0]["status"] == "assessed"


@pytest.mark.parametrize("extension", ["md", "docx"])
def test_policy_document(tmp_path, extension, capsys):
    from ozagia.integrations.ozma.ocelot import main
    from ozagia.integrations.ozma._delta.delta_docx import export_docx

    text = "Policy R: age <= 900 s\nSetting C: age = 1800 s\nProposal P: age = 900 s"
    path = tmp_path / ("policy." + extension)
    path.write_bytes(text.encode() if extension == "md" else export_docx({"text": text}))
    assert main(["--root", str(tmp_path), "--scope", "age", "--document", path.name]) == 0
    result = json.loads(capsys.readouterr().out)["result"]
    assert result["sources"]["P"]["index"] == 2
    assert ("P", "within_bound") in {(f["subject"], f["kind"]) for f in result["findings"]}
    assert any(n["type"] == "OzmaFinding" for n in result["native_graph"]["nodes"])


def test_ready_order(tmp_path, monkeypatch):
    from ozagia.integrations.ozma.ocelot import order_ready

    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/a.py").write_text("def f(): pass\n")
    (tmp_path / "src/b.py").write_text("from src.a import f\n")
    tasks = {k: {"paths": [f"src/{k}.py"]} for k in "ab"}
    rows = [{"work_id": k} for k in "ba"]
    assert order_ready(tmp_path, tasks, rows) == rows
    build_index(tmp_path, tmp_path / ".ozagia/graph.json", include_git=False)
    assert order_ready(tmp_path, tasks, rows) == rows[::-1]


@pytest.mark.parametrize(
    "file,seed", [("seeds/sample.json", True), ("sample.ocseed", True), ("sample.ocgraph", False)]
)
def test_native_authoring(tmp_path, file, seed):
    from ozagia.integrations.ozma._delta.ocelot_data import Seed, Graph
    from ozagia.edit.dispatch import apply_edit_script
    from ozagia.edit import governed, representations
    from ozagia.integrations.ozma._delta.delta_edits import graph_at

    resource = Seed.create("sample") if seed else Graph.create()
    governed.create_file(tmp_path, file, resource.raw)
    item = {"type": "Concept", "attrs": {"name": "alpha"}}
    if seed:
        item["local_id"] = 0
    script = {"file": file, "ops": [{"op": "append", "section": "nodes", "item": item}]}
    if file.endswith(".json"):
        script["representation"] = "ocelot-seed"
    preview = apply_edit_script(tmp_path, script, write=False)
    assert (tmp_path / file).read_bytes() == resource.raw
    script.update({k: preview[k] for k in ("base_sha256", "review")})
    applied = apply_edit_script(tmp_path, script, write=True)
    assert type(resource)((tmp_path / file).read_bytes()).node(0)["attrs"]["name"] == "alpha"
    assert representations.inspect(tmp_path, file, fmt=script.get("representation"))["graph"][
        "native"
    ]["nodes"]
    history = representations.inspect(tmp_path, file, "history")["history"]
    assert graph_at(governed.database(tmp_path), file, history[0]["point"], phase="observed")[
        "graph"
    ]["native"]["nodes"]
    assert applied["applied"]


def test_large_archive_and_unseen_drift(tmp_path):
    from ozagia.edit import governed, representations
    from ozagia.edit.dispatch import apply_edit_script
    from ozagia.integrations.ozma._delta.delta_edits import archived_file
    from ozagia.integrations.ozma._delta.ocelot_data import Seed

    file = "large.ocseed"
    path = tmp_path / file
    raw = (
        b'{"id":"demo","nodes":['
        + b",".join(
            json.dumps({"local_id": i, "type": "Concept", "attrs": {"name": "x" * 16384}}).encode()
            for i in range(72)
        )
        + b"]}"
    )
    path.write_bytes(raw)
    page = representations.inspect(tmp_path, file, aperture={"offset": 70, "limit": 1})["graph"]
    assert page["items"][0]["item"]["local_id"] == 70 and page["next"] == 71
    script = {"file": file, "ops": [{"op": "set_attrs", "id": 70, "attrs": {"name": "changed"}}]}
    preview = apply_edit_script(tmp_path, script, write=False)
    script.update({k: preview[k] for k in ("base_sha256", "review")})
    path.write_bytes(raw + b" ")
    with pytest.raises(ValueError, match="stale"):
        apply_edit_script(tmp_path, script, write=True)
    path.write_bytes(raw)
    apply_edit_script(tmp_path, script, write=True)
    point = representations.inspect(tmp_path, file, "history")["history"][0]["point"]
    path.unlink()
    for phase, expected in [("before", "x" * 16384), ("observed", "changed")]:
        frozen = archived_file(governed.database(tmp_path), file, point, phase=phase)
        with frozen.open() as stream, Seed.aperture(stream) as view:
            assert view.node(70)["attrs"]["name"] == expected
