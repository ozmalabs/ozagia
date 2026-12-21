"""Host-owned edit contracts, independent approval signatures and scoped worker tickets."""

import base64
import hashlib
import json
import os
import secrets
import time
import math
from contextlib import contextmanager
from pathlib import Path

from .code_edit import CodeEditError


def host(root):
    directory = Path.home() / ".config" / "ozagia" / "admission"
    if directory.resolve().is_relative_to(Path(root).resolve()):
        raise CodeEditError("admission configuration must be outside editable checkout")
    return directory / hashlib.sha256(os.fsencode(Path(root).resolve())).hexdigest()


def policy(root):
    path = host(root) / "policy.json"
    if not path.exists() and not path.is_symlink():
        return {}
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022:
        raise CodeEditError("unsafe edit policy")
    rule = json.loads(path.read_text())
    if type(rule) is not dict or set(rule) - {
        "organization",
        "reviewers",
        "quorum",
        "operations",
        "require_atomic_cas",
        "paths",
    }:
        raise CodeEditError("invalid edit policy")
    keys = rule.get("reviewers")
    n = rule.get("quorum")
    if (
        not isinstance(rule.get("organization"), str)
        or not rule["organization"]
        or type(keys) is not dict
        or type(n) is not int
        or not 1 <= n <= len(keys)
    ):
        raise CodeEditError("invalid organization or review quorum")
    if any(
        not k or not isinstance(v, str) or len(base64.b64decode(v, validate=True)) != 32
        for k, v in keys.items()
    ) or len(set(base64.b64decode(v) for v in keys.values())) != len(keys):
        raise CodeEditError("invalid or duplicate reviewer keys")
    for field in ("operations", "paths"):
        if field in rule and (
            type(rule[field]) is not list or any(type(s) is not str for s in rule[field])
        ):
            raise CodeEditError("invalid admission list")
    if type(rule.get("require_atomic_cas", False)) is not bool:
        raise CodeEditError("invalid concurrency requirement")
    return rule


def approve(rule, pin, script):
    if not rule:
        return []
    if rule.get("require_atomic_cas"):
        raise CodeEditError("filesystem does not provide atomic conditional replacement")
    if "paths" in rule and script["file"] not in rule["paths"]:
        raise CodeEditError("resource denied by policy")
    if "operations" in rule and any(o["op"] not in rule["operations"] for o in script["ops"]):
        raise CodeEditError("operation denied by policy")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature

    votes = script.get("approvals", {})
    if type(votes) is not dict or len(votes) < rule["quorum"]:
        raise CodeEditError("review quorum required")
    for actor, sig in votes.items():
        try:
            key = Ed25519PublicKey.from_public_bytes(
                base64.b64decode(rule["reviewers"][actor], validate=True)
            )
            key.verify(base64.b64decode(sig, validate=True), b"ozagia-review-v1:" + pin.encode())
        except (InvalidSignature, KeyError, TypeError, ValueError) as exc:
            raise CodeEditError("invalid reviewer signature") from exc
    return sorted(votes)


def sign_preview(root, script, pin, actor, keyfile):
    """Sign only a freshly reproduced preview matching the supplied review pin."""
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from .dispatch import apply_edit_script

    preview = apply_edit_script(root, script)
    if preview["review"] != pin or preview["base_sha256"] != script.get("base_sha256"):
        raise CodeEditError("stale review")
    path = Path(keyfile)
    if (
        path.is_symlink()
        or path.resolve().is_relative_to(Path(root).resolve())
        or path.stat().st_mode & 0o077
        or path.stat().st_uid != os.getuid()
    ):
        raise CodeEditError("use a private reviewer key outside the checkout")
    key = load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(
        key, Ed25519PrivateKey
    ) or key.public_key().public_bytes_raw() != base64.b64decode(policy(root)["reviewers"][actor]):
        raise CodeEditError("review key mismatch")
    sig = base64.b64encode(key.sign(b"ozagia-review-v1:" + pin.encode())).decode()
    return {**script, "approvals": {**script.get("approvals", {}), actor: sig}}


@contextmanager
def issue(root, context, paths, seconds, *, origin=None):
    if (
        type(seconds) not in (int, float)
        or not math.isfinite(seconds)
        or seconds <= 0
        or not isinstance(paths, (list, tuple))
        or not paths
        or any(type(p) is not str or not p for p in paths)
        or not isinstance(context, dict)
    ):
        raise CodeEditError("invalid worker ticket parameters")
    if origin is not None and policy(root) != policy(origin):
        raise CodeEditError("checkout and project admission policies differ")
    directory = host(root) / "tickets"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    token = secrets.token_hex(32)
    path = directory / hashlib.sha256(token.encode()).hexdigest()
    with path.open("x") as f:
        os.fchmod(f.fileno(), 0o600)
        json.dump({"context": context, "paths": list(paths), "expires": time.time() + seconds}, f)
    try:
        yield token
    finally:
        path.unlink(missing_ok=True)


def worker(root, file):
    token = os.environ.get("OZAGIA_EDIT_TICKET")
    if not token:
        return None
    path = host(root) / "tickets" / hashlib.sha256(token.encode()).hexdigest()
    if (
        not path.is_file()
        or path.is_symlink()
        or path.stat().st_uid != os.getuid()
        or path.stat().st_mode & 0o077
    ):
        raise CodeEditError("invalid or expired project handoff")
    ticket = json.loads(path.read_text())
    if (
        type(ticket) is not dict
        or type(ticket.get("expires")) not in (int, float)
        or not math.isfinite(ticket["expires"])
        or not isinstance(ticket.get("context"), dict)
        or type(ticket.get("paths")) is not list
        or time.time() >= ticket["expires"]
        or file not in ticket["paths"]
    ):
        raise CodeEditError("worker grant expired or target denied")
    return ticket["context"]
