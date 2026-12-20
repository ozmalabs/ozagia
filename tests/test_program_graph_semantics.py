import json
import shutil
import subprocess

import pytest

from ozagia.program_graph.semantics import cargo_context, python_references, rust_references


def test_rust_import_evidence_keeps_identity_provenance_and_unresolved():
    result = rust_references(
        [
            {
                "path": "src/lib.rs",
                "range": [2, 3],
                "name": "Thing",
                "symbol": "scip-rust pkg/Thing#",
            },
            {"path": "src/lib.rs", "range": [4, 5], "name": "missing"},
        ],
        provenance="scip:export-1",
    )
    resolved, unresolved = result["references"]
    assert resolved["identity"] == "scip-rust pkg/Thing#"
    assert resolved["resolved"] and resolved["provenance"] == "scip:export-1"
    assert unresolved["identity"] is None and not unresolved["resolved"]
    assert unresolved["provenance"] == "scip:export-1"


def test_python_dynamic_import_is_explicitly_unresolved():
    result = python_references(b"import os\n__import__(name)\n")
    assert result["references"] == [{"kind": "import", "name": "os", "line": 1, "resolved": False}]
    assert result["unresolved"][0]["kind"] == "dynamic_import"
    assert result["complete"] is False


def test_cargo_context_from_offline_tiny_workspace(tmp_path):
    if not shutil.which("cargo"):
        pytest.skip("cargo is unavailable")
    (tmp_path / "a" / "src").mkdir(parents=True)
    (tmp_path / "b" / "src").mkdir(parents=True)
    (tmp_path / "Cargo.toml").write_text('[workspace]\nmembers = ["a", "b"]\nresolver = "2"\n')
    (tmp_path / "a" / "Cargo.toml").write_text(
        '[package]\nname="a"\nversion="0.1.0"\nedition="2021"\n[dependencies]\nb={path="../b"}\n'
    )
    (tmp_path / "a" / "src/lib.rs").write_text("pub fn a() {}\n")
    (tmp_path / "b" / "Cargo.toml").write_text(
        '[package]\nname="b"\nversion="0.1.0"\nedition="2021"\n'
    )
    (tmp_path / "b" / "src/lib.rs").write_text("pub fn b() {}\n")
    raw = subprocess.run(
        ["cargo", "metadata", "--offline", "--format-version", "1"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    metadata = json.loads(raw.stdout)
    a_id = next(p["id"] for p in metadata["packages"] if p["name"] == "a")
    b_id = next(p["id"] for p in metadata["packages"] if p["name"] == "b")
    context = cargo_context(metadata, target=a_id, features=[], toolchain="stable")
    assert context["dependencies"][a_id] == [b_id]
    assert (
        cargo_context(metadata, target=a_id, features=["x"], toolchain="stable")["fingerprint"]
        != context["fingerprint"]
    )
    with (tmp_path / "a/Cargo.toml").open("a") as manifest:
        manifest.write("[features]\nx=[]\n")
    changed = subprocess.check_output(
        ["cargo", "metadata", "--offline", "--format-version", "1", "--features", "a/x"],
        cwd=tmp_path,
    )
    assert (
        cargo_context(json.loads(changed), target=a_id, features=[], toolchain="stable")[
            "fingerprint"
        ]
        != context["fingerprint"]
    )
    with pytest.raises(ValueError):
        cargo_context({**metadata, "resolve": None}, target=a_id, features=[], toolchain="stable")
