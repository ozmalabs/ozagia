import json
import subprocess
import tarfile

import pytest

from scripts import native_runtime as runtime


@pytest.fixture
def package(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime.sys, "platform", "linux")
    monkeypatch.setattr(runtime.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(runtime, "LICENSE", runtime.digest(b"license"))
    monkeypatch.setattr(runtime, "probe", lambda path: None)
    source = tmp_path / "source"
    source.mkdir()
    for name in runtime.MODES:
        elf = b"\x7fELF\x02\x01" + bytes(12) + b">\0" + name.encode()
        (source / name).write_bytes(b"license" if name == "SDK-LICENSE" else elf)
    bundle = tmp_path / "runtime.tar"
    receipt = tmp_path / "manifest.json"
    pin = runtime.pack(source, bundle, receipt)
    return bundle, tmp_path / "installed", receipt, pin


def test_roundtrip(package, tmp_path):
    bundle, root, receipt, pin = package
    runtime.install(*package)
    with pytest.raises(FileExistsError):
        runtime.install(*package)
    moved = root.rename(tmp_path / "with spaces")
    runtime.check(moved, receipt, pin)
    assert runtime.pack(moved, tmp_path / "again.tar", tmp_path / "again.json") == pin
    with tarfile.open(bundle) as tar:
        assert tar.getnames() == list(runtime.MODES)


@pytest.mark.parametrize("field", ["sdk", "abi", "platform", "qt", "schema", "files"])
def test_even_repinned_wrong_contract_fails(package, field, monkeypatch):
    bundle, root, receipt, pin = package
    metadata = json.loads(receipt.read_bytes())
    if field == "files":
        metadata[field]["host.so"]["sha256"] = "0" * 64
    else:
        metadata[field] = "wrong"
    receipt.write_text(json.dumps(metadata, sort_keys=True, indent=2) + "\n")
    monkeypatch.setattr(runtime, "probe", lambda path: pytest.fail("loaded unverified code"))
    with pytest.raises(ValueError, match="untrusted"):
        runtime.install(*package)
    with pytest.raises(ValueError, match="invalid archive or manifest"):
        runtime.install(bundle, root, receipt, runtime.digest(receipt.read_bytes()))
    assert not root.exists()


@pytest.mark.parametrize(
    "name,kind",
    [
        ("../escape", tarfile.REGTYPE),
        ("/escape", tarfile.REGTYPE),
        ("host.so", tarfile.SYMTYPE),
        ("host.so", tarfile.LNKTYPE),
        ("ozagia-resolve", tarfile.REGTYPE),
    ],
)
def test_invalid_headers_even_with_matching_archive_digest(package, name, kind):
    bundle, root, receipt, _ = package
    files = runtime.snapshot(root.parent / "source")
    member = tarfile.TarInfo(name)
    member.mode = 0o755
    member.type = kind
    member.size = len(files["host.so"])
    data = member.tobuf() + bundle.read_bytes()[512:]
    bundle.write_bytes(data)
    receipt.write_bytes(runtime.manifest(files, data))
    with pytest.raises(ValueError, match="invalid archive member"):
        runtime.install(bundle, root, receipt, runtime.digest(receipt.read_bytes()))
    assert not root.exists() and not (root.parent / "escape").exists()


@pytest.mark.parametrize("change", ["mode", "extra", "symlink", "hardlink", "bytes"])
def test_check_before_load(package, change, monkeypatch):
    _, root, receipt, pin = package
    runtime.install(*package)
    host = root / "host.so"
    if change == "mode":
        host.chmod(0o4755)
    elif change == "extra":
        (root / "extra").touch()
    elif change == "symlink":
        host.unlink()
        host.symlink_to(root.parent / "source/host.so")
    elif change == "hardlink":
        (root.parent / "alias").hardlink_to(host)
    else:
        host.write_bytes(host.read_bytes() + b"!")
    monkeypatch.setattr(runtime, "probe", lambda path: pytest.fail("loaded unverified code"))
    with pytest.raises(ValueError):
        runtime.check(root, receipt, pin)


def test_failed_probe_discards_stage(package, monkeypatch):
    _, root, _, _ = package
    before = set(root.parent.iterdir())

    def unavailable(path):
        raise subprocess.CalledProcessError(1, "probe")

    monkeypatch.setattr(runtime, "probe", unavailable)
    with pytest.raises(subprocess.CalledProcessError):
        runtime.install(*package)
    assert set(root.parent.iterdir()) == before
