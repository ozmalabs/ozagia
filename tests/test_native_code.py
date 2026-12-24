import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from ozagia.native_code import Navigator, View, demo_view, demo_workspace, index_texts

PRICE = "calc.py::price"
TEST = "tests/test_calc.py::test_price"


def test_diff_to_failure_and_back():
    nav = demo_workspace()
    diff = nav.open(View("head", "diff", "calc.py", base="base", focus="calc.py:5", scroll=4))
    assert diff["focus"] == "calc.py:5"
    assert diff["rows"][-1]["detail"] == "+    return 4\n"
    graph = nav.open(View("head", "graph", PRICE))
    assert graph["tree"][1]["path"] == [PRICE, TEST]
    assert graph["timeline"][0]["label"] == TEST
    assert "failed" in graph["rows"][1]["detail"]
    assert graph["rows"] == demo_view()["rows"]
    nav.save("price")
    edge = graph["links"][0]
    ref = nav.open(View("head", "reference", edge["source"], target=edge["target"]))
    assert ref["span"] == ("tests/test_calc.py", 4, 4)
    assert "assert price()" in ref["rows"][0]["detail"]
    assert nav.back() == graph
    assert nav.back() == diff
    assert nav.restore("price") == graph


def test_browse_search_definition_and_dependencies():
    nav = demo_workspace()
    assert nav.open(View("head"))["tree"][1]["path"] == ["tests", "test_calc.py"]
    symbol = nav.open(View("head", "symbols", query="TEST_PRICE"))["rows"][0]["id"]
    assert nav.open(View("head", "definition", symbol))["span"] == ("tests/test_calc.py", 3, 4)
    for direction in ("callees", "dependencies"):
        result = nav.open(View("head", "graph", symbol, direction=direction))
        assert result["tree"][1]["path"] == [TEST, PRICE]
    assert nav.open(View("head", "source", "calc.py"))["rows"][1]["detail"].strip() == "return 4"


def test_cycles_partial_gap_and_budgets():
    snapshot = index_texts({"a.py": "def alpha(): beta()\ndef beta(): gamma()\ndef gamma(): alpha()\n"})
    key = "a.py::alpha"
    gap = ((1, key, "A", "ok"), (3, key, "B", "failed"))
    nav = Navigator(lambda _: replace(snapshot, partial=True, events=gap))
    view = View("a", "graph", key)
    result = nav.open(view)
    assert result["partial"] and result["refresh_required"] and not result["timeline"]
    assert len(result["links"]) == len(result["tree"]) == 3
    for group in (result["rows"], result["tree"], result["studio"]["nodes"]):
        assert [r["id"] for r in group] == [key, "a.py::gamma", "a.py::beta"]
    for limited in (replace(view, budget=2), replace(view, depth=1),
                    replace(view, direction="callers")):
        small = nav.open(limited)
        assert small["limited"] and len(small["rows"]) == 2
        assert len(small["links"]) == 1
    with pytest.raises(ValueError):
        nav.open(replace(view, budget=101))


def test_ambiguous_links_and_repeated_reference_lines():
    snap = index_texts({"a.py": "def calculate(): pass\n", "b.py": "def calculate(): pass\n",
                        "run.py": "def run():\n    calculate()\n    calculate()\n"})
    nav = Navigator(lambda _: snap)
    view = View("r", "graph", "run.py::run", direction="callees")
    edges = nav.open(view)["links"]
    assert len(edges) == 2 and all(e["count"] == 2 and e["confidence"] == .5 for e in edges)
    assert not nav.open(replace(view, confidence=1))["links"]
    sites = replace(view, page="reference", target=edges[0]["target"])
    assert nav.open(sites)["span"] == ("run.py", 2, 2)
    assert nav.open(replace(sites, offset=1))["span"] == ("run.py", 3, 3)


def test_revoked_owner_clears_navigation_and_saved_views():
    snap = index_texts({"secret.py": "def private(): pass\n"})
    access = {"head": snap, "base": snap}
    nav = Navigator(access.get)
    nav.open(View("head", "graph", "secret.py::private"))
    nav.save("secret")
    nav.open(View("head", "diff", "secret.py", base="base"))
    del access["base"]
    denied = {"status": "unavailable", "rows": []}
    assert nav.refresh() == nav.back() == nav.restore("secret") == denied
    access.clear()
    assert nav.open(View("head")) == denied


def test_scope_reduction_and_unindexed_source_never_call_reader():
    files = {"a.py": "def public(): pass\n", "secret.py": "def private(): public()\n"}
    snap = index_texts(files)
    nav = Navigator(lambda _: snap)
    nav.open(View("head", "graph", "a.py::public", focus="secret.py::private"))
    snap = replace(snap, files={"a.py": snap.files["a.py"]}, read=lambda _: pytest.fail())
    result = nav.refresh()
    assert "secret" not in json.dumps(result)
    assert not result["links"] and len(result["rows"]) == 1
    assert nav.open(View("head", "source", "../secret.py"))["status"] == "unavailable"


def test_stale_text_never_used_for_evidence_or_compare():
    texts = {"a.py": "def alpha(): pass\ndef beta(): alpha()\n"}
    snap = index_texts(texts)
    texts["a.py"] = "unexpected replacement"
    nav = Navigator(lambda _: snap)
    for view in (View("r", "source", "a.py"), View("r", "diff", "a.py", base="old"),
                 View("r", "definition", "a.py::alpha"),
                 View("r", "reference", "a.py::beta", target="a.py::alpha")):
        result = nav.open(view)
        assert "stale" in result["status"] and result["rows"] == []


@pytest.mark.skipif(not shutil.which("node"), reason="Studio validation requires Node")
def test_vendored_studio_model():
    studio = demo_workspace().open(View("head", "graph", PRICE))["studio"]
    vendor = Path(__file__).resolve().parents[1] / "web/vendor/studio-graph"
    subprocess.run(["node", "--input-type=module", "-e",
                    "import {validate} from './model.js'; validate(JSON.parse(process.argv[1]))",
                    json.dumps(studio)], cwd=vendor, check=True)
