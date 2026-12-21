import json
from types import SimpleNamespace

import pytest

from ozagia.edit.dispatch import apply_edit_script, CodeEditError
from ozagia.edit.representations import inspect
from ozagia.integrations.mcp.server import DevMemoryServer
from ozagia.integrations.ozma._delta import representations as sdk
from test_native_formats import memory


def test_discover_preview_apply_and_history(tmp_path, monkeypatch):
    def render(data, ops):
        if data.decode() != ops[0]["before"]:
            raise ValueError("wrong base")
        return ops[0]["after"].encode(), ops, "preview"

    plugin = SimpleNamespace(
        name="label",
        limit=128,
        inspect=lambda data: {"value": data.decode()},
        render=render,
        operations={"rename_label": {"before": "string", "after": "string"}},
    )
    entry = SimpleNamespace(load=lambda: lambda: plugin)
    monkeypatch.setattr(sdk, "registry", lambda: {".labels": entry})
    sdk.provider.cache_clear()
    try:
        path = tmp_path / "a.labels"
        path.write_bytes(b"one")
        server = DevMemoryServer(memory(tmp_path))

        def call(tool, **args):
            response = server.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": tool, "arguments": args},
                }
            )
            return json.loads(response["result"]["content"][0]["text"])

        caps = call("dev_file", path=path.name, action="capabilities")
        assert "rename_label" in caps["operations"] and "apply" in caps["actions"]
        script = {
            "file": path.name,
            "ops": [{"op": "rename_label", "before": "one", "after": "two"}],
        }
        preview = call("dev_edit", **script)
        assert not preview["applied"] and path.read_bytes() == b"one"
        script["base_sha256"] = preview["base_sha256"]
        script['review']=preview['review']
        result = call("dev_edit", **script, apply=True)
        assert path.read_bytes() == b"two" and result["verified"]
        assert result["observed_sha256"] == preview["new_sha256"]
        assert (
            call("dev_file", path=path.name, action="history")["history"][0]["point"]
            == result["delta_point"]
        )
        with pytest.raises(CodeEditError, match="stale"):
            apply_edit_script(tmp_path, script, write=True)
        with pytest.raises(CodeEditError, match="unsupported"):
            apply_edit_script(
                tmp_path, {"file": path.name, "ops": [{"op": "arbitrary"}]}, write=True
            )
    finally:
        sdk.provider.cache_clear()


def test_markdown_validation_and_limits(tmp_path):
    file = tmp_path / "report.md"
    file.write_text("# Status\nDraft\n")
    assert inspect(tmp_path, file.name, "validate")["valid"]
    assert inspect(tmp_path, file.name)["graph"]["sections"][0]["title"] == "Status"
    with pytest.raises(CodeEditError):
        inspect(tmp_path, "../report.md")
    linked = tmp_path / "linked.md"
    linked.symlink_to(file)
    with pytest.raises(CodeEditError):
        inspect(tmp_path, linked.name)


def test_code_capabilities(tmp_path):
    (tmp_path / "main.rs").write_bytes(b"fn main() {}\r\n")
    info = inspect(tmp_path, "main.rs", "graph")
    assert info["revision"] == info["graph"]["head"]
    assert "rename" in info["capabilities"]["operations"]
    assert inspect(tmp_path, "main.rs", "validate")["valid"]


def test_readback_mismatch_is_recorded(tmp_path, monkeypatch):
    from ozagia.edit import txn

    path = tmp_path / "notes.md"
    path.write_text("# Status\nDraft\n")
    write = txn.write_bytes

    def changed(*args, **kwargs):
        backup = write(*args, **kwargs)
        path.write_text("intervening change")
        return backup

    monkeypatch.setattr(txn, "write_bytes", changed)
    script = {
        "file": path.name,
        "ops": [{"op": "replace_section_body", "section": "Status", "text": "Approved"}],
    }
    from review_helpers import reviewed
    result = apply_edit_script(tmp_path, reviewed(tmp_path,script), write=True)
    assert result["applied"] and not result["ok"]
    row = inspect(tmp_path, path.name, "history")["history"][0]
    assert not row["verified"] and row["observed_sha256"] != row["after"]
