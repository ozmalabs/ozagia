import json
import shutil
import subprocess

import pytest

from ozagia.program_graph.evidence import attach_result, validation_plan
from ozagia.program_graph.model import edit, ingest
from ozagia.program_graph.semantics import cargo_context
from ozagia.program_graph.syntax import project


def _workspace(root):
    (root / "a" / "src").mkdir(parents=True)
    (root / "b" / "src").mkdir(parents=True)
    (root / "Cargo.toml").write_text('[workspace]\nmembers = ["a", "b"]\nresolver = "2"\n')
    (root / "a" / "Cargo.toml").write_text(
        '[package]\nname="a"\nversion="0.1.0"\nedition="2021"\n[dependencies]\nb={path="../b"}\n'
    )
    (root / "a" / "src/lib.rs").write_text("pub fn run() { b::value(); }\n")
    (root / "b" / "Cargo.toml").write_text('[package]\nname="b"\nversion="0.1.0"\nedition="2021"\n')
    (root / "b" / "src/lib.rs").write_text("pub fn value() {}\n")


def test_plan_and_attach_revision_bound_evidence(tmp_path):
    if not shutil.which("cargo"):
        pytest.skip("cargo is unavailable")
    _workspace(tmp_path)
    raw = subprocess.run(
        ["cargo", "metadata", "--offline", "--format-version", "1"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    metadata = json.loads(raw.stdout)
    packages = {p["name"]: p["id"] for p in metadata["packages"]}
    context = cargo_context(metadata, target=packages["a"], features=[], toolchain="stable")
    doc = ingest("a/src/lib.rs", b"pub fn run() { b::value(); }\n")
    tree = doc["history"][doc["head"]]["tree"]
    syntax_id = next(iter(tree["nodes"]))
    contracts = [
        {
            "requirement": "b value available",
            "target_node": packages["a"],
            "test": "cargo test -p a",
            "assumptions": ["offline"],
        }
    ]
    plan = validation_plan(doc, context, packages["a"], [syntax_id], contracts)

    assert packages["a"] in plan["dag"]["affected"]
    assert plan["contracts"] == contracts
    attached = attach_result(
        plan,
        revision=doc["head"],
        fingerprint=context["fingerprint"],
        command=["cargo", "test", "-p", "a"],
        passed=True,
        elapsed_ms=12,
    )
    assert attached["results"][0]["passed"]
    with pytest.raises(ValueError, match="stale"):
        attach_result(
            plan,
            revision="old",
            fingerprint=context["fingerprint"],
            command=["cargo", "test"],
            passed=True,
            elapsed_ms=1,
        )


def test_dependency_breakage_updates_context_and_plan(tmp_path):
    if not shutil.which("cargo"):
        pytest.skip("cargo is unavailable")
    _workspace(tmp_path)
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
    doc = ingest("b/src/lib.rs", b"pub fn value() {}\n")
    nodes = doc["history"][doc["head"]]["tree"]["nodes"]
    node = next(key for key, value in nodes.items() if value.get("data") == "dmFsdWU=")
    updated = edit(
        doc, doc["head"], [{"id": node, "op": "rename", "before": "value", "after": "other"}]
    )
    plan = validation_plan(
        updated,
        context,
        b_id,
        [node],
        [
            {
                "requirement": "consumer rebuild",
                "target_node": a_id,
                "test": "cargo test -p a",
                "assumptions": [],
            }
        ],
    )
    assert a_id in plan["dag"]["affected"]
    assert plan["dag"]["waves"] == [[[b_id]], [[a_id]]]
    command = ["cargo", "test", "--locked", "--offline", "-p", "a"]
    subprocess.run(command, cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "b/src/lib.rs").write_bytes(project(updated["history"][updated["head"]]["tree"]))
    failure = subprocess.run(command, cwd=tmp_path, capture_output=True)
    assert failure.returncode and b"b::value" in failure.stderr
    with pytest.raises(ValueError, match="stale"):
        attach_result(
            plan,
            revision=updated["head"],
            fingerprint="changed-context",
            command=["cargo", "test"],
            passed=False,
            elapsed_ms=10,
        )
