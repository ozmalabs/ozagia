import hashlib
import subprocess

import pytest

from ozagia.core.memory import DevMemory, build_index
from ozagia.integrations.ozma.context import sdk_task_context, validate_context_approvals


def test_native_context_checks_content_and_git_policy_at_delivery(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    files = {"approved.py": "def marker(): return 'approved source'\n",
             "ignored.py": "def marker(): return 'ignored source'\n",
             "unreviewed.py": "def marker(): return 'unreviewed source'\n",
             "unsafe.py": "password = 'marker credential'\n"}
    for path, text in files.items():
        (tmp_path / path).write_text(text, encoding="utf-8")
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture")
    (tmp_path / ".gitignore").write_text("ignored.py\n")
    (tmp_path / "eligible.py").write_text("def marker(): return 'approved untracked'\n")
    dump = tmp_path / ".ozagia" / "graph.json"
    build_index(tmp_path, dump)
    memory = DevMemory(dump, dump.parent / "journal.jsonl", root=tmp_path)
    approvals = validate_context_approvals([
        f"{name}={hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()}"
        for name in ("approved.py", "eligible.py", "ignored.py", "unsafe.py")])

    result = sdk_task_context(memory, "marker", approved_paths=approvals)
    assert result["ok"], result
    assert {item["snippet"]["path"] for item in result["items"]} == {"approved.py", "eligible.py"}
    assert all(not item["attrs"] and not item["related"] for item in result["items"])
    assert result["snapshot"]["root"] == result["snapshot"]["snapshot_root"] == str(tmp_path.resolve())
    assert sdk_task_context(memory, "marker", approved_paths={})["items"] == []

    (tmp_path / ".gitignore").write_text("ignored.py\napproved.py\n")
    (tmp_path / "eligible.py").write_text("def marker(): return 'unreviewed replacement'\n")
    withheld = sdk_task_context(memory, "marker", approved_paths=approvals, allow_stale=True)
    assert withheld["ok"] and withheld["items"] == []

    # Even the approved bytes are ineligible when they are reached through an
    # escaping symlink rather than read from the selected checkout.
    outside = tmp_path.parent / f"{tmp_path.name}-outside-source"
    outside.write_text(files["approved.py"], encoding="utf-8")
    approved = tmp_path / "approved.py"
    approved.unlink()
    approved.symlink_to(outside)
    (tmp_path / ".gitignore").write_text("ignored.py\n")
    assert sdk_task_context(memory, "marker", approved_paths=approvals, allow_stale=True)["items"] == []


@pytest.mark.parametrize("path", ["a//b.py", "a/./b.py", "a/.GiT/b.py", "~user/x.py", "x:y.py",
                                  "x\x7f.py", "a/.env.py", "id_rsa.py", "keys.pem"])
def test_invalid_approval_paths_are_rejected(path):
    with pytest.raises(ValueError, match="path=sha256"):
        validate_context_approvals([f"{path}={'1' * 64}"])
