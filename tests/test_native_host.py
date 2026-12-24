import json
import os

import pytest

from ozagia import native_host as host


def queue(ids="AB"):
    return dict(
        title="Needs you", rows=[dict(id=i, label=f"Gate {i}", detail=f"Evidence {i}") for i in ids]
    )


@pytest.mark.parametrize("bad", [None, {}, queue("AA"), queue([""]), queue(["\0"])])
def test_rejects_bad_identity_before_qt(bad):
    with pytest.raises(ValueError):
        host.run(bad)


def test_read_only_frames():
    rows = host._rows(queue())
    nodes, bindings, targets, focus = host._frame("Queue", rows, None, "B", True, 0)
    assert targets[focus] == "B"
    assert all("Evidence" not in n["label"] for n in nodes)
    assert {b["operation"] for b in bindings.values()} == {"open", "close", "back"}
    detail = host._frame("Queue", rows, "B", None, False, 0)[0]
    assert [n["label"] for n in detail if n["id"].startswith("detail")] == ["Evidence B"]


native = pytest.mark.skipif(os.getenv("OZAGIA_NATIVE_TEST") != "1", reason="needs SDK + Qt display")


@pytest.mark.parametrize(
    "field",
    [
        None,
        {},
        dict(label=" ", value=""),
        dict(label="Note"),
        *(dict(label="Note", value=v) for v in (False, "a\0b", "a\rb", "a\nb", "x" * 1025)),
    ],
)
def test_input_validation(field):
    with pytest.raises(ValueError):
        host._rows(dict(queue(), input=field))


def form(ids="AB"):
    return dict(
        queue(ids), search="private-filter", input=dict(label="Note & reason", value="private-note")
    )


@native
def test_sdk_independent_input(monkeypatch, capfd):
    trace = []
    original = host._Host.resolve

    def resolve(self, nodes, bindings, generation):
        assert "private-" not in json.dumps(nodes)
        assert bindings["input"]["operation"] == "submit"
        assert bindings["search"]["operation"] == "search"
        return original(self, nodes, bindings, generation)

    monkeypatch.setattr(host._Host, "resolve", resolve)

    def submit(value):
        trace.append(("input", value))
        return form("")

    def search(value):
        trace.append(("search", value))
        return form()

    result = host._run(
        form(),
        on_submit=submit,
        on_search=search,
        keys=iter(
            [
                "backtab-enter",
                "enter",
                "search:private-new",
                "submit:  private-λ & 🐈  ",
                "submit:private-text",
                "submit:",
                "render",
            ]
        ),
    )
    assert result["focus"] == "input"
    assert trace == [
        ("input", "private-note"),
        ("input", "private-note"),
        ("search", "private-new"),
        ("input", "  private-λ & 🐈  "),
        ("input", "private-text"),
        ("input", ""),
    ]
    assert "private-" not in str(capfd.readouterr())


@native
def test_submit_requires_current_control_and_callback():
    with pytest.raises(ValueError, match="unavailable"):
        host._run(form(), keys=iter(["submit:note"]))
    with pytest.raises(ValueError, match="unavailable"):
        host._run(form(), on_submit=lambda _: queue(), keys=iter(["submit:note", "submit:again"]))


@native
def test_accessible_controls():
    view = dict(form(), layout="board")
    view["rows"][0].update(label="A & B", group="Ready")
    tree = host._run(
        view,
        on_submit=lambda _: view,
        on_search=lambda _: view,
        keys=iter(["render-accessibility"]),
    )
    assert "private-" not in json.dumps(tree)
    controls = [n for n in tree if n["focusable"]]
    assert [(n["role"], n["name"]) for n in controls] == [
        ("text", "Search"),
        ("text", "Note & reason"),
        ("button", "A & B"),
        ("button", "Gate B"),
        ("button", "Close"),
    ]
    assert all(n["enabled"] for n in controls)
    assert [n["name"] for n in tree if n["focused"]] == ["A & B"]
    assert [n["description"] for n in controls[2:4]] == ["Ready", "Ungrouped"]
    assert "Ctrl+I" in controls[1]["description"]
    assert sum(n["name"] == "A & B" for n in tree) == 1
    for i, node in enumerate(tree):
        if node["role"] == "text":
            assert not node["read_only"]
            assert tree[i - 1]["name"].startswith(node["name"] + "  ·")


@native
def test_accessible_input_only_and_keyboard_exit():
    view = dict(queue(""), input=dict(label="Reply", value="draft"))
    tree = host._run(view, on_submit=id, keys=iter(["render-accessibility"]))
    assert [n["name"] for n in tree if n["focused"]] == ["Reply"]
    assert host._run(view, on_submit=pytest.fail, keys=iter(["tab-space"])) is None
    assert host._run(view, on_submit=pytest.fail, keys=iter(["escape"])) is None


@pytest.mark.parametrize("options", [{"search": None}, {"search": "a\nb"}, {"layout": "bad"}])
def test_rejects_bad_options(options):
    with pytest.raises(ValueError):
        host._rows(dict(queue(), **options))
    with pytest.raises(ValueError):
        host._rows(dict(queue(), rows=[dict(queue()["rows"][0], group=123)]))


def test_board_order_and_page_budget():
    rows = host._rows(queue("ABC"))
    nodes, _, targets, initial = host._frame(
        "Board", rows, None, "B", False, 0, layout="board", groups=dict(A="One", C="One")
    )
    assert list(targets.values()) == ["A", "C", "B"]
    assert targets[initial] == "B"
    assert [n["label"] for n in nodes if n["id"].startswith("caption-")] == ["One", "Ungrouped"]
    rows = {str(i): (str(i), "x" * 65536) for i in range(12)}
    nodes, bindings, _, _ = host._frame("Diff", rows, None, None, False, 0, layout="diff")
    assert len(nodes) <= 256 and "next" in bindings
    assert sum(len(n["label"]) for n in nodes if n["id"].startswith("detail")) == 3 * 65536


@native
def test_sdk_search_submit_empty_and_focus():
    queries = []

    def search(query):
        queries.append(query)
        return dict(queue("" if query else "BA"), search=query, focus="A")

    result = host._run(
        dict(queue(), search="old"),
        on_search=search,
        keys=iter(["search:new query", "search:", "render"]),
    )
    assert queries == ["new query", ""] and result["focus"] == "A"
    result = host._run(
        dict(queue(""), search="λ & β"), on_search=search, keys=iter(["enter", "render"])
    )
    assert queries[-1] == "λ & β" and result["focus"] == "search"
    host._run(dict(queue(), search=""), on_search=search, keys=iter(["search:λ", "render"]))
    assert queries[-1] == "λ"


@native
def test_sdk_board_keyboard_and_return():
    view = dict(queue("ABC"), layout="board", show_details=True)
    for row, group in zip(view["rows"], ["One", "Two", "One"], strict=True):
        row.update(group=group, label="Long & " * 110, detail="<plain>" + "z" * 120)
    result = host._run(view, keys=iter(["tab-space", "escape", "render-board"]))
    assert result["focus"] == "C"


@native
@pytest.mark.parametrize("layout", ["code", "diff"])
def test_sdk_source_keyboard(layout):
    view = dict(queue(), layout=layout)
    view["rows"][0]["detail"] = "@@ test\n-" + "x" * 1100 + "\n+value\n"
    result = host._run(view, keys=iter(["enter", "escape", "render"]))
    assert result["focus"] == "A"
    assert host._run(view, keys=iter(["render-source"]))["focus"] == layout.title()
    tree = host._run(view, keys=iter(["render-accessibility"]))
    editors = [n for n in tree if n["role"] == "text"]
    assert [n["description"] for n in editors] == ["Gate A", "Gate B"]
    assert all(n["name"] == layout.title() and n["read_only"] for n in editors)


@native
def test_sdk_keyboard_reorder_and_return():
    # A, Back, B, Reverse, Back, then read actual Qt focus after a paint.
    result = host._run(
        queue(), keys=iter(["space", "space", "tab-space", "backtab-space", "space", "render"])
    )
    assert result["focus"] == "B" and result["generation"] == 6
    assert result["revision"] == host._run(queue("BA"), keys=iter(["render"]))["revision"]


@native
def test_sdk_callback_refresh():
    trace = []

    def inspect(key):
        trace.append(key)
        return queue(key)

    def back():
        trace.append("back")
        return dict(queue("CBA"), focus="B")

    result = host._run(queue(), inspect, back, keys=iter(["tab-space", "tab-space", "render"]))
    assert trace == ["B", "back"] and result["focus"] == "B"
    assert host._run(dict(queue("A"), focus="B"), keys=iter(["render"]))["focus"] == "A"


@native
def test_sdk_rejects_stale_input():
    native_host = host._Host()
    nodes, bindings, _, focus = host._frame("Queue", host._rows(queue()), None, None, False, 0)
    records, revision = native_host.resolve(nodes, bindings, 1)
    assert json.loads(records)["application"]["revision"] == revision
    with pytest.raises(ValueError, match="refused propose"):
        native_host.sdk(
            "propose", records, dict(revision="expired", id=focus, event="activate", value="")
        )


def graph_view():
    view = dict(queue("XABC"), layout="graph", focus="A")
    view["rows"][1].update(level=-1, links=["B", "C", "outside"])
    view["rows"][2].update(level=0, links=["A", "C"])
    view["rows"][3].update(level=0, links=["C"])
    return view


@pytest.mark.parametrize("bad", [{"level": True}, {"level": 1.2}, {"links": "A"}, {"links": [0]}])
def test_graph_validates_metadata(bad):
    view = graph_view()
    view["rows"][2].update(bad)
    with pytest.raises(ValueError):
        host._rows(view)


@native
def test_sdk_graph_paint_pointer_and_keyboard(tmp_path, monkeypatch):
    view = graph_view()
    tree = host._run(view, keys=iter(["render-accessibility"]))
    (focused,) = [n for n in tree if n["focused"]]
    assert focused["name"] == "Gate A"
    assert focused["description"] == "Node 2 · Links to 3, 4 · Some targets outside this diagram"
    trace = []

    def open_row(key):
        trace.append(key)
        return dict(view, focus=key)

    path = tmp_path / "test.png"
    monkeypatch.setenv("OZAGIA_NATIVE_TEST_PNG", str(path))
    host._run(view, open_row, keys=iter(["graph-click", "escape"]))
    assert trace == ["B"] and not path.exists()
    result = host._run(view, open_row, keys=iter(["tab-space", "render"]))
    assert trace == ["B", "B"] and result["focus"] == "B"
    assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    path.unlink()
    monkeypatch.delenv("OZAGIA_NATIVE_TEST")
    result = host._run(view, keys=iter(["render"]))
    assert not path.exists()
    view["rows"][1]["links"] = []
    assert host._run(view, keys=iter(["render"]))["revision"] != result["revision"]
    assert host._run(dict(queue(), layout="graph"), keys=iter(["render"]))["focus"] == "A"
