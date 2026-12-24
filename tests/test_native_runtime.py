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


@pytest.fixture
def signed(package, tmp_path):
    ed = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    from cryptography.hazmat.primitives import serialization as ser

    key = ed.Ed25519PrivateKey.generate()
    private = tmp_path / "private.pem"
    public = tmp_path / "public.pem"
    private.write_bytes(
        key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    )
    private.chmod(0o600)
    public.write_bytes(
        key.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo)
    )
    state = tmp_path / "floor"
    state.write_bytes(b"0\n")
    state.chmod(0o600)

    def build(version, label):
        archive = tmp_path / f"{label}.tar"
        receipt = tmp_path / f"{label}.json"
        signature = tmp_path / f"{label}.sig"
        runtime.pack(
            tmp_path / "source",
            archive,
            receipt,
            version=version,
            signing_key=private,
            signature=signature,
        )
        return archive, receipt, dict(public_key=public, signature=signature, state=state)

    return build


def test_signed_upgrade_and_rollback(signed, tmp_path, monkeypatch):
    old, first, a = signed(1, "first")
    previous = tmp_path / "previous"
    runtime.install(old, previous, first, **a)
    runtime.check(previous, first, **a)
    host = tmp_path / "source/host.so"
    host.write_bytes(host.read_bytes() + b"upgrade")
    new, second, b = signed(2, "second")
    current = tmp_path / "current"
    runtime.install(new, current, second, **b)
    runtime.check(current, second, **b)
    host.write_bytes(host.read_bytes() + b"conflict")
    other, third, c = signed(2, "other")
    monkeypatch.setattr(runtime, "probe", lambda path: pytest.fail("loaded rejected code"))
    with pytest.raises(ValueError, match="downgrade"):
        runtime.check(previous, first, **a)
    for archive, receipt, trust in [(old, first, a), (other, third, c)]:
        with pytest.raises(ValueError, match="downgrade"):
            runtime.install(archive, tmp_path / "rejected", receipt, **trust)
    assert not (tmp_path / "rejected").exists()
    assert a["state"].read_text() == f"2 {runtime.digest(second.read_bytes())}\n"


@pytest.mark.parametrize(
    "target", ["signature", "manifest", "key", "state", "missing", "archive", "pin"]
)
def test_signed_rejection_before_probe(signed, tmp_path, monkeypatch, target):
    archive, receipt, trust = signed(1, "first")
    state = trust["state"]
    if target == "signature":
        trust["signature"].write_bytes(bytes(64))
    elif target == "manifest":
        receipt.write_bytes(receipt.read_bytes().replace(b'"version": 1', b'"version": 2'))
    elif target == "key":
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        trust["signature"].write_bytes(Ed25519PrivateKey.generate().sign(receipt.read_bytes()))
    elif target == "state":
        state.write_bytes(b"corrupt")
    elif target == "missing":
        state.unlink()
    elif target == "archive":
        archive.write_bytes(archive.read_bytes() + b"!")
    else:
        trust = dict(pin=runtime.digest(receipt.read_bytes()))
    before = state.read_bytes() if state.exists() else None
    monkeypatch.setattr(runtime, "probe", lambda path: pytest.fail("loaded rejected code"))
    with pytest.raises((ValueError, FileNotFoundError)) as exc:
        runtime.install(archive, tmp_path / "rejected", receipt, **trust)
    if target in ("signature", "manifest", "key"):
        assert "invalid manifest signature" in str(exc.value)
    assert not (tmp_path / "rejected").exists()
    assert (state.read_bytes() if state.exists() else None) == before


def test_failed_signed_probe_preserves_floor(signed, tmp_path, monkeypatch):
    archive, receipt, trust = signed(7, "candidate")

    def fail(path):
        raise subprocess.CalledProcessError(1, "probe")

    monkeypatch.setattr(runtime, "probe", fail)
    with pytest.raises(subprocess.CalledProcessError):
        runtime.install(archive, tmp_path / "candidate", receipt, **trust)
    assert trust["state"].read_bytes() == b"0\n"


@pytest.fixture
def interrupted(signed, tmp_path, monkeypatch):
    archive, receipt, trust = signed(2, "candidate")
    destination = tmp_path / "runtime"
    rename = runtime.Path.rename

    def stop(stage, target):
        if target == destination:
            raise InterruptedError
        return rename(stage, target)

    with monkeypatch.context() as patch:
        patch.setattr(runtime.Path, "rename", stop)
        with pytest.raises(InterruptedError):
            runtime.install(archive, destination, receipt, **trust)
    state = trust["state"]
    assert state.read_text() == f"2 {runtime.digest(receipt.read_bytes())}\n"
    pending = runtime.pending_path(destination, state, receipt.read_bytes())
    assert pending.is_dir() and not destination.exists()
    return archive, destination, receipt, trust, pending


def test_recover_only_exact_committed_release(interrupted, signed, tmp_path, monkeypatch):
    archive, destination, receipt, trust, pending = interrupted
    archive.unlink()
    state = trust["state"]
    before = state.stat().st_ino
    _, old, previous = signed(1, "old")
    host = tmp_path / "source/host.so"
    host.write_bytes(host.read_bytes() + b"other")
    _, conflict, other = signed(2, "other")
    probes = []
    monkeypatch.setattr(runtime, "probe", probes.append)
    for record, options in [(old, previous), (conflict, other)]:
        with pytest.raises(ValueError, match="downgrade"):
            runtime.check(destination, record, **options)
    with pytest.raises(ValueError):
        runtime.check(tmp_path / "different", receipt, **trust)
    with pytest.raises(ValueError):
        runtime.check(destination, receipt, runtime.digest(receipt.read_bytes()))
    assert not probes and not destination.exists()
    runtime.check(destination, receipt, **trust)
    assert probes == [pending, destination]
    assert not pending.exists() and state.stat().st_ino == before
    runtime.check(destination, receipt, **trust)
    assert probes[-1] == destination


def test_interrupted_recovery_rechecks_stage(interrupted, monkeypatch):
    _, destination, receipt, trust, pending = interrupted
    with monkeypatch.context() as patch:

        def stop(stage, target):
            assert (stage, target) == (pending, destination)
            raise InterruptedError

        patch.setattr(runtime.Path, "rename", stop)
        with pytest.raises(InterruptedError):
            runtime.check(destination, receipt, **trust)
    assert pending.is_dir() and not destination.exists()
    runtime.check(destination, receipt, **trust)
    assert destination.is_dir() and not pending.exists()


@pytest.mark.parametrize("damage", ["signature", "bytes", "mode", "link", "occupied", "probe"])
def test_recovery_fails_closed(interrupted, damage, monkeypatch):
    _, destination, receipt, trust, pending = interrupted
    before = trust["state"].read_bytes()
    if damage == "signature":
        trust["signature"].write_bytes(bytes(64))
    elif damage == "bytes":
        host = pending / "host.so"
        host.write_bytes(host.read_bytes() + b"!")
    elif damage == "mode":
        (pending / "host.so").chmod(0o777)
    elif damage == "link":
        pending.symlink_to(pending.rename(destination.parent / "outside"))
    elif damage == "occupied":
        destination.mkdir()

    def reject(path):
        assert damage == "probe" and path == pending
        raise subprocess.CalledProcessError(1, "probe")

    monkeypatch.setattr(runtime, "probe", reject)
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        runtime.check(destination, receipt, **trust)
    assert pending.exists() and trust["state"].read_bytes() == before
    if damage == "occupied":
        assert not list(destination.iterdir())
    else:
        assert not destination.exists()
