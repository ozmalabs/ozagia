import base64
import json
import os
import subprocess
import sys

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia.edit import authority, governed, identities, resources
from ozagia.edit.dispatch import apply_edit_script, CodeEditError
from ozagia.edit.representations import inspect
from ozagia.integrations.ozma._delta.edit_analysis import analyze
from review_helpers import reviewed


def request(root):
    (root / "draft.md").write_text("# State\nDraft\n")
    return {
        "file": "draft.md",
        "ops": [{"op": "replace_section_body", "section": "State", "text": "Final"}],
    }


def test_signatures(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    root = tmp_path / "repo"
    root.mkdir()
    script = request(root)
    key = Ed25519PrivateKey.generate()
    from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption

    pem = tmp_path / "approver.pem"
    pem.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    pem.chmod(0o600)
    rule = {
        "organization": "example",
        "reviewers": {"operator": base64.b64encode(key.public_key().public_bytes_raw()).decode()},
        "quorum": 1,
    }
    config = authority.host(root) / "policy.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps(rule))
    config.chmod(0o600)
    pinned = reviewed(root, script)
    signed = authority.sign_preview(root, pinned, pinned["review"], "operator", pem)
    assert signed["approvals"]["operator"]
    with pytest.raises(CodeEditError, match="quorum"):
        apply_edit_script(root, pinned, write=True)

    def sign(pin):
        return base64.b64encode(key.sign(("ozagia-review-v1:" + pin).encode())).decode()

    with pytest.raises(CodeEditError, match="signature"):
        apply_edit_script(root, {**pinned, "approvals": {"operator": sign("wrong")}}, write=True)
    result = apply_edit_script(
        root, {**pinned, "approvals": {"operator": sign(pinned["review"])}}, write=True
    )
    assert result["verified"]
    assert inspect(root, "draft.md", "history")["history"][0]["reviewers"] == ["operator"]


def test_locations_and_projection(tmp_path):
    script = request(tmp_path)
    result = apply_edit_script(tmp_path, reviewed(tmp_path, script), write=True)
    path = tmp_path / "draft.md"
    fs = resources.view(tmp_path, [path.name])[path.name]
    path.rename(tmp_path / "final.md")
    assert identities.scan(tmp_path)["applied"] == {"draft.md": "final.md"}
    assert b"Final" in fs.read(0, fs.size)
    path = tmp_path / "copy.markdown"
    path.write_text("Final\n")
    info = identities.attach(tmp_path, path.name, result["resource_id"])
    assert len({r["id"] for r in info["representations"]}) == 2
    nodes = inspect(tmp_path, path.name, "paragraphs")["nodes"]
    assert nodes[0]["id"] == inspect(tmp_path, "final.md", "paragraphs")["nodes"][1]["id"]
    path.unlink()
    assert path.name in identities.scan(tmp_path, retire_missing=True)["retired"]


def test_worker_ticket(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = tmp_path / "repo"
    root.mkdir()
    script = request(root)
    context = {"intent": "i", "work": "w", "attempt": "a"}
    with authority.issue(root, context, ["draft.md"], 30) as token:
        env = {**os.environ, "OZAGIA_EDIT_TICKET": token}
        command = [
            sys.executable,
            "-c",
            "from ozagia.edit.authority import worker; import json,sys; print(json.dumps(worker(*sys.argv[1:])))",
            str(root),
        ]
        assert json.loads(subprocess.check_output([*command, "draft.md"], env=env)) == context
        assert subprocess.run([*command, "other.md"], env=env, capture_output=True).returncode
        monkeypatch.setenv("OZAGIA_EDIT_TICKET", token)
        apply_edit_script(root, reviewed(root, script), write=True)
    with pytest.raises(CodeEditError):
        authority.worker(root, "draft.md")
    assert analyze(governed.database(root))["aggregate"]["projects"] == {"i": 1}


def test_suggest_run_preserves_package(tmp_path):
    from zipfile import ZipFile

    path = tmp_path / "draft.docx"
    with ZipFile(path, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Old</w:t></w:r></w:p></w:body></w:document>',
        )
        archive.writestr("word/media/asset.bin", b"untouched")
    script = {
        "file": path.name,
        "ops": [
            {
                "op": "suggest_run",
                "paragraph": 0,
                "run": 0,
                "before": "Old",
                "after": "New",
                "author": "Editor",
            }
        ],
    }
    assert apply_edit_script(tmp_path, reviewed(tmp_path, script), write=True)["verified"]
    with ZipFile(path) as archive:
        assert archive.read("word/media/asset.bin") == b"untouched"
        xml = archive.read("word/document.xml")
        assert b"w:ins" in xml and b"w:delText" in xml and xml.count(b"<w:b/>") == 2


def test_review_and_records(tmp_path):
    request(tmp_path)

    def track(**kwargs):
        return resources.review_command(tmp_path, "draft.md", kwargs)

    base = track(action="state")["base_sha256"]
    change = track(
        action="suggest",
        base_sha256=base,
        revision=0,
        start=8,
        end=13,
        before="Draft",
        after="Final",
    )
    assert change["state"]["changes"][0]["status"] == "pending"
    decision = {
        "action": "decide",
        "id": 1,
        "revision": 0,
        "decision": "accepted",
        "base_sha256": base,
    }
    with pytest.raises(PermissionError):
        track(**decision)
    assert (
        "Final"
        in resources.review_command(tmp_path, "draft.md", decision, decide=True)["state"]["text"]
    )
    item = {"identity": "record:task"}
    resources.resource_command(tmp_path, {**item, "action": "create", "state": 0}, write=True)
    resources.resource_command(
        tmp_path,
        {**item, "action": "update", "version": 0, "state": 1, "attempt": "one"},
        write=True,
    )
    assert (
        resources.resource_command(tmp_path, {**item, "action": "observe"})["value"]["state"] == 1
    )
