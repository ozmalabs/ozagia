"""Optional Linux SDK inspection window. Only pass already authorized projections."""

import argparse
import ctypes as c
import hashlib
import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path

SDK = "00f7f426a5f4f604c73494000abb641896a26715"
APP = "org.ozagia.inspect"


def _bytes(data):
    return json.dumps(data, ensure_ascii=False).encode()


def _text(value, limit=1024, *, blank=False):
    if (
        not isinstance(value, str)
        or len(value) > limit
        or "\0" in value
        or (not blank and not value.strip())
    ):
        raise ValueError("Invalid or oversized projection text")
    value.encode()
    return value


def _rows(view):
    if not isinstance(view, dict) or not isinstance(view.get("rows"), list):
        raise ValueError("Expected a task projection")
    _text(view.get("title"))
    if view.get("layout", "list") not in ("list", "board", "code", "diff", "graph"):
        raise ValueError("Invalid layout")
    if "search" in view:
        _query(view["search"])
    if "input" in view:
        field = view["input"]
        if not isinstance(field, dict):
            raise ValueError("Expected an input field")
        _text(field.get("label"))
        _query(field.get("value"))
    if view.get("focus") is not None:
        _text(view["focus"])
    rows = {}
    for row in view["rows"]:
        if not isinstance(row, dict):
            raise ValueError("Invalid row")
        key = _text(row.get("id"))
        if key in rows:
            raise ValueError("Duplicate row identity")
        label = _text(row.get("label"))
        if "group" in row:
            _text(row["group"], blank=True)
        if view.get("layout") == "graph":
            if "level" in row and type(row["level"]) is not int:
                raise ValueError("Expected integer graph level")
            if not isinstance(row.get("links", []), list):
                raise ValueError("Expected graph link list")
            for link in row.get("links", []):
                _text(link)
        _text(label.replace("&", "&&"))
        rows[key] = (label, _text(row.get("detail"), 65536, blank=True))
    return rows


def _query(value):
    if any(ch in _text(value, blank=True) for ch in "\r\n"):
        raise ValueError("Expected a single-line value")
    return value


_Tick = c.CFUNCTYPE(c.c_int)


def runtime_directory():
    return Path(os.environ.get('OZAGIA_NATIVE_DIR', Path.home() / '.cache/ozagia' / f'native-{SDK}'))


class _Host:
    def __init__(self):
        self.directory = runtime_directory().resolve()
        try:
            self.lib = c.CDLL(str(self.directory / "host.so"))
            self.lib.host_step_v3.argtypes = [c.c_char_p] * 5
            self.lib.host_step_v3.restype = c.c_char_p
        except (AttributeError, OSError) as exc:
            raise RuntimeError("Build the SDK host with bash scripts/native_host_build.sh") from exc
        self.lib.host_begin.restype = c.c_bool
        self.lib.host_end.restype = None
        self.lib.ozma_widget_free.argtypes = [c.c_void_p]
        self.lib.ozma_widget_free.restype = None

    def sdk(self, name, first, second):
        fn = getattr(self.lib, "ozma_widget_" + name)
        fn.argtypes = [c.c_char_p, c.c_char_p]
        fn.restype = c.c_void_p
        ptr = fn(first, _bytes(second))
        if not ptr:
            raise ValueError(f"SDK refused {name}")
        try:
            return c.string_at(ptr)
        finally:
            self.lib.ozma_widget_free(ptr)

    def resolve(self, nodes, bindings, generation):
        inventory = self.sdk("compile", APP.encode(), nodes)
        records = self.sdk("bind", inventory, bindings)
        intent = json.loads(records)["intent"]
        subjects = [n["id"] for n in nodes]
        # The renderer validates the original content-hashed inventory separately.
        intent["groups"] = [dict(id="inspection", members=subjects, relations=["same-surface"])]
        snapshot = dict(
            schema="org.ozma.interface-host-snapshot/1",
            instance="local",
            snapshot_id=f"frame-{generation}",
            generation=generation,
            state_revision=intent["revision"],
            policy_revision="inspection-1",
            captured_at=datetime.now(timezone.utc).isoformat(),
            audience="principal",
            mode="read",
            resources={},
            capabilities=dict(input=["keyboard", "pointer"], feedback=[], accessibility=[]),
            preference_revision="default",
            topology=[dict(id="qt", kind="display", trust="local", availability="available")],
        )
        resolved = subprocess.run(
            [self.directory / "ozagia-resolve"],
            input=_bytes(dict(intent=intent, snapshot=snapshot)),
            stdout=subprocess.PIPE,
            timeout=5,
        )
        if resolved.returncode or json.loads(resolved.stdout) != dict(
            surface="qt", subjects=subjects, verdict="admitted"
        ):
            raise RuntimeError("SDK refused Qt surface")
        return records, intent["revision"]


PAGE = 12


def _page_size(rows, details):
    # SDK inventory limit: 256 nodes. Reserve room for groups and navigation.
    if not details:
        return PAGE
    chunks = max(((len(detail) + 1023) // 1024 for _, detail in rows.values()), default=0)
    return min(PAGE, 192 // chunks) if chunks else PAGE


def _frame(
    title,
    rows,
    selected,
    focus,
    back,
    page,
    *,
    preview=False,
    rehearsal=False,
    local_evaluation=False,
    local_chat=False,
    local_models=False,
    local_inference=False,
    view_detail=False,
    layout="list",
    groups=None,
    graph=None,
    search=None,
    searchable=False,
    input_label=None,
):
    nodes = []
    bindings = {}
    targets = {}

    def add(key, role, label, operation=None, parent="root"):
        if operation:
            bindings[key] = dict(
                contract=APP, revision="1", operation=operation, permissions=[], confirmation=False
            )
            if role == "button":
                label = label.replace("&", "&&")
        nodes.append(
            dict(
                id=key,
                role=role,
                label=label,
                parent=parent if nodes else None,
                visible=True,
                enabled=True,
            )
        )

    def add_detail(text, index, parent):
        if text:
            block = f"{layout}-body-{index}"
            add(block, "group", "", parent=parent)
            for i in range(0, len(text), 1024):
                add(f"detail{index}-{i}", "label", text[i : i + 1024], parent=block)

    add("root", "window", title)
    add(
        "status",
        "label",
        'Live local inference · saved chat and shared model memory' if local_inference else
        'Live model lifecycle · changes local memory use' if local_models else
        'Live local chat · history saved privately' if local_chat else
        'Live local evaluation · one reviewed question' if local_evaluation else
        "Rehearsal · temporary workspace" if rehearsal else "Local inspection · project data read-only",
    )
    add("heading", "label", title)
    initial = None
    if selected is not None:
        label, detail = rows[selected]
        add("selected", "label", label)
        add_detail(detail, 0, "root")
        add("reverse", "button", "Reverse queue order", "reverse")
        initial = "back"
    else:
        if search is not None:
            if searchable:
                add("search", "text-input", "Search", "search")
            else:
                add("filter", "label", "Search")
                add("query", "label", search)
        if input_label is not None:
            add("input", "text-input", input_label, "submit")
        details = (
            layout in ("code", "diff") or view_detail or (preview and (len(rows) == 1 or rehearsal))
        )
        size = _page_size(rows, details)
        keys = list(rows)[page * size : (page + 1) * size]
        vertices = [key for key in keys if layout == "graph" and key in (graph or {})]
        if vertices:
            levels = sorted({graph[key]["level"] for key in vertices})
            add("graph", "group", "Directed graph")
            for key in vertices:
                # Page-local ordinals bind the diagram to SDK button order. Never
                # expose missing targets, raw IDs or arbitrary levels to Qt.
                links = set(graph[key].get("links", []))
                edges = [keys.index(other) for other in vertices if other in links]
                item = [keys.index(key), levels.index(graph[key]["level"]), edges]
                add(f"vertex-{keys.index(key)}", "label", json.dumps(item), parent="graph")
        columns = {}
        if layout == "board" and keys:
            add("board", "group", "")
            for key in keys:
                group = (groups or {}).get(key, "")
                columns.setdefault(group if group.strip() else "", []).append(key)
        else:
            columns[""] = keys
        for index, (group, members) in enumerate(columns.items()):
            parent = "root"
            if layout == "board" and members:
                parent = f"column-{index}"
                add(parent, "group", group, parent="board")
                add(f"caption-{index}", "label", group or "Ungrouped", parent=parent)
            for key in members:
                widget = "row-" + hashlib.sha256(key.encode()).hexdigest()
                targets[widget] = key
                add(widget, "button", rows[key][0], "open", parent)
                if key in vertices:
                    links = set(graph[key].get("links", []))
                    text = f"Node {keys.index(key) + 1}"
                    numbers = [str(keys.index(other) + 1) for other in vertices if other in links]
                    if numbers:
                        text += " · Links to " + ", ".join(numbers)
                    if links.difference(vertices):
                        text += " · Some targets outside this diagram"
                    add(f"relation-{keys.index(key)}", "label", text)
                if details:
                    add_detail(rows[key][1], len(targets), parent)
                if key == (focus if focus in keys else keys[0]):
                    initial = widget
        if not rows:
            if input_label is not None:
                initial = "input"
            else:
                add("empty", "label", "No items")
            if initial is None and searchable and search is not None:
                initial = "search"
        if page:
            add("previous", "button", "Previous page", "previous")
        if (page + 1) * size < len(rows):
            add("next", "button", "Next page", "next")
    if selected is not None or back:
        add("back", "button", "Back", "back")
    add("close", "button", "Close", "close")
    return nodes, bindings, targets, initial or ("back" if back else "close")


def _run(
    view,
    on_open=None,
    on_back=None,
    on_search=None,
    *,
    on_submit=None,
    on_tick=None,
    fast_timeline=None,
    keys: Iterator[str] | None = None,
):
    rows = _rows(view)
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("Run the native host on the main thread")
    if not any(os.environ.get(k) for k in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")):
        raise RuntimeError("Qt needs a display; use xvfb-run for headless inspection")
    host = _Host()
    if not host.lib.host_begin():
        raise RuntimeError("The native host needs its own QApplication")
    selected = None
    focus = view.get("focus")
    generation = 0
    try:
        while True:
            layout = view.get("layout", "list")
            details = (
                view.get("show_details") is True
                or layout in ("code", "diff")
                or (on_open is not None and (len(rows) == 1 or view.get("rehearsal") is True))
            )
            size = _page_size(rows, details)
            page = list(rows).index(focus) // size if focus in rows else 0
            nodes, bindings, targets, initial = _frame(
                view["title"],
                rows,
                selected,
                focus,
                on_back is not None,
                page,
                rehearsal=view.get("rehearsal") is True,
                local_evaluation=view.get('local_evaluation') is True,
                local_chat=view.get('local_chat') is True,
                local_models=view.get('local_models') is True,
                local_inference=view.get('local_inference') is True,
                view_detail=details,
                layout=layout,
                groups={row["id"]: row.get("group", "") for row in view["rows"]},
                graph={row["id"]: row for row in view["rows"] if "level" in row},
                search=view.get("search"),
                searchable=on_search is not None,
                input_label=view.get("input", {}).get("label") if on_submit is not None else None,
            )
            generation += 1
            records, revision = host.resolve(nodes, bindings, generation)
            key = next(keys) if keys is not None else ""
            if key.startswith(("search:", "submit:")):
                _query(key[7:])
                field = "search" if key.startswith("search:") else "input"
                if field not in bindings:
                    raise ValueError(f"{field.title()} is unavailable on this view")
            elif keys is not None and key not in (
                "",
                "space",
                "tab-space",
                "backtab-space",
                "enter",
                "escape",
                "render",
                "render-board",
                "render-source",
                "render-accessibility",
                "backtab-enter",
                "graph-click",
                "wait-refresh",
            ):
                raise ValueError("Unknown test key")
            args = (
                records,
                initial.encode(),
                key.encode(),
                view["search"].encode() if "search" in bindings else b"",
                view["input"]["value"].encode() if "input" in bindings else b"",
            )
            if view.get('watching') and on_tick is not None:
                if not hasattr(host.lib, 'host_step_v4'):
                    raise RuntimeError('Rebuild the native host for live monitoring')
                fast = fast_timeline and fast_timeline() and hasattr(host.lib, 'host_step_v5')
                step = host.lib.host_step_v5 if fast else host.lib.host_step_v4
                step.argtypes = [c.c_char_p] * 5 + [_Tick] + ([c.c_int] if fast else [])
                step.restype = c.c_char_p
                updates = []

                @_Tick
                def tick():
                    try:
                        update = on_tick()
                        if update is None:
                            return 0
                        updates.append(update)
                    except BaseException as exc:
                        updates.append(exc)
                    return 1

                event = step(*args, tick, 250) if fast else step(*args, tick)
                if event and event.partition(b'\n')[0] == b'@refresh':
                    update, = updates
                    if isinstance(update, BaseException):
                        raise update
                    old_focus = targets.get(event.partition(b'\n')[2].decode())
                    prior = rows.get(old_focus)
                    view = update
                    rows = _rows(view)
                    focus = view.get('focus')
                    matches = [handle for handle, row in rows.items() if row == prior]
                    if len(matches) == 1:
                        focus = matches[0]
                    continue
            else:
                event = host.lib.host_step_v3(*args)
            if event is None or (key and not event):
                raise RuntimeError("Qt render or input failed")
            if not event:
                return None
            if key == "render-accessibility":
                return json.loads(event)
            widget, submitted, value = event.decode().partition("\n")
            if key.startswith("render"):
                return dict(
                    revision=revision,
                    focus=targets.get(widget, widget),
                    surface="qt",
                    generation=generation,
                )
            proposal = json.loads(
                host.sdk(
                    "propose",
                    records,
                    dict(
                        revision=revision,
                        id=widget,
                        event="submit" if submitted else "activate",
                        value=value,
                    ),
                )
            )
            if (
                proposal["target"] != "invoke." + widget
                or proposal["app"] != APP
                or proposal["value"] != (value if submitted else None)
                or proposal["revision"] != revision
                or proposal["task"] != bindings[widget]
            ):
                raise RuntimeError("Mismatched SDK proposal")
            op = proposal["task"]["operation"]
            if op == "close":
                return None
            if op == "search" and submitted and on_search is not None:
                view = on_search(_query(value))
            elif op == "submit" and submitted and on_submit is not None:
                view = on_submit(_query(value))
            elif op == "open":
                focus = targets[widget]
                if on_open is None:
                    selected = focus
                    continue
                view = on_open(focus)
            elif op == "back":
                if selected is not None:
                    selected = None
                    continue
                view = on_back()
            elif op == "reverse":
                rows = dict(reversed(list(rows.items())))
                continue
            elif op in ("next", "previous"):
                focus = list(rows)[size * (page + (1 if op == "next" else -1))]
                continue
            else:
                raise RuntimeError("Unexpected local operation")
            rows = _rows(view)
            focus = view.get("focus")
    finally:
        host.lib.host_end()


def run(
    view: dict,
    on_open: Callable[[str], dict] | None = None,
    on_back: Callable[[], dict] | None = None,
    on_search: Callable[[str], dict] | None = None,
    *,
    on_submit: Callable[[str], dict] | None = None,
) -> None:
    """Block until closed. Callbacks synchronously return fresh, authorized projections."""
    _run(view, on_open, on_back, on_search, on_submit=on_submit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["render", "view"])
    parser.add_argument(
        "--stdin", action="store_true", required=True, help="read one JSON projection"
    )
    args = parser.parse_args()
    try:
        view = json.load(sys.stdin)
        if args.mode == "render":
            print(json.dumps(_run(view, keys=iter(["render"]))))
        else:
            run(view)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
