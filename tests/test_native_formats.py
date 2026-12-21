import base64
import json
from zipfile import ZipFile

import pytest
from review_helpers import reviewed

from ozagia.core.memory import DevMemory, build_index
from ozagia.edit.dispatch import CodeEditError, apply_edit_script
from ozagia.program_graph import model, syntax
from ozagia.program_graph._sdk import create, read_projection


def memory(root):
    dump = root / ".ozagia" / "memory.json"
    build_index(root, dump, include_git=False)
    return DevMemory(dump=dump, journal=root / ".ozagia" / "journal", root=root)


def test_automatic_rust_and_native_graph(tmp_path):
    (tmp_path / "src").mkdir()
    file = tmp_path / "src/lib.rs"
    file.write_bytes(b"fn main() {}\r\n")
    mem = memory(tmp_path)
    info = mem.file("src/lib.rs")["attrs"]["code_graph"]
    assert info["language"] == "rust"
    assert read_projection(mem.code_graph("src/lib.rs"), info["head"]) == file.read_bytes()
    doc = model.ingest("src/lib.rs", file.read_bytes(), authority="graph")
    (tmp_path / "program.json").write_text(json.dumps(doc))
    file.write_text("fn changed() {}")
    with pytest.raises(ValueError):
        mem.code_graph("src/lib.rs")
    mem.reingest(["src/lib.rs"])
    assert mem.file("src/lib.rs")["attrs"]["code_graph"]["drift"]
    assert mem.code_graph("src/lib.rs") == doc


def test_provider_and_native_document(tmp_path, monkeypatch):
    def parse(path, data):
        return create(
            {
                "path": path,
                "language": "example",
                "parser_status": "available",
                "root": "r",
                "nodes": {
                    "r": {
                        "kind": "identifier",
                        "children": [],
                        "data": base64.b64encode(data).decode(),
                    }
                },
            }
        )

    class Provider:
        def load(self):
            return parse

    monkeypatch.setattr(syntax.code_languages, "providers", lambda: {".example": Provider()})
    (tmp_path / "src").mkdir()
    file = tmp_path / "src/library.example"
    file.write_bytes(b"alpha")
    graph = parse("src/library.example", b"alpha")
    (tmp_path / "src/stored.ozgraph").write_text(json.dumps(graph))
    mem = memory(tmp_path)
    for path in ("src/library.example", "src/stored.ozgraph"):
        assert mem.code_graph(path) == graph
    edit = {
        "file": "src/library.example",
        "graph_head": graph["head"],
        "ops": [{"op": "rename", "id": "r", "before": "alpha", "after": "beta"}],
    }
    assert not apply_edit_script(tmp_path, edit)["applied"]
    assert apply_edit_script(tmp_path, reviewed(tmp_path,edit), write=True)["delta_point"]
    with pytest.raises(ValueError, match="stale"):
        mem.code_graph("src/library.example")
    mem.reingest(["src/library.example"])
    assert mem.code_graph("src/library.example") == parse("src/library.example", b"beta")
    owned = create(model.current(graph), authority="graph")
    file.write_bytes(b"alpha")
    (tmp_path / "program.json").write_text(json.dumps(owned))
    result = apply_edit_script(tmp_path, reviewed(tmp_path,edit), write=True)
    assert result["graph_head"] == json.loads((tmp_path / "program.json").read_text())["head"]
    assert file.read_bytes() == b"beta"


def test_word_and_markdown_transactions(tmp_path):
    file = tmp_path / "report.docx"
    with ZipFile(file, "w") as z:
        z.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Old</w:t></w:r></w:p></w:body></w:document>',
        )
        z.writestr("word/media/image.png", b"preserved")
    original = file.read_bytes()
    mem = memory(tmp_path)
    info = mem.file("report.docx")
    script = {
        "file": "report.docx",
        "base_sha256": info["base_sha256"],
        "ops": [{"op": "replace_run", **info["runs"][0], "after": "New"}],
    }
    preview = mem.edit(script)
    assert not preview["applied"] and file.read_bytes() == original
    applied = mem.edit({**script, "review":preview["review"], "apply": True})
    assert applied["delta_point"] and applied["new_sha256"] == preview["new_sha256"]
    assert mem.file("report.docx")["runs"][0]["before"] == "New"
    with ZipFile(file) as z:
        assert z.read("word/media/image.png") == b"preserved"
        assert b"<w:b/>" in z.read("word/document.xml")
    with pytest.raises(CodeEditError, match="stale"):
        mem.edit({**script, "apply": True})
    markdown = tmp_path / "report.markdown"
    markdown.write_text("# Heading\nOld\n")
    script = {
        "file": markdown.name,
        "ops": [{"op": "replace_section_body", "section": "Heading", "text": "New"}],
    }
    preview = apply_edit_script(tmp_path, script)
    assert "Old" in markdown.read_text()
    assert apply_edit_script(
        tmp_path, {**script, "base_sha256": preview["base_sha256"],"review":preview["review"]}, write=True
    )["delta_point"]
    assert "New" in markdown.read_text()
