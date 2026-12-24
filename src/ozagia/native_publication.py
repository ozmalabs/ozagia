"""Git plumbing for the synthetic Orchard rehearsal only."""

import json
import os
import subprocess
from hashlib import sha256
from tempfile import TemporaryDirectory

from .integrations.ozma._delta.ozmapack_git import files

MAIN = "refs/heads/main"


class StalePublication(ValueError):
    def __init__(self, expected, current, proposed):
        super().__init__(
            f"stale publication: base={expected} current={current} proposed={proposed}"
        )


class _Bare:
    def __init__(self, root, *, create=False):
        self.path = root / "orchard-rehearsal.git"
        if create:
            self.path.mkdir(mode=0o700)
            self.git("init", "--bare", "--template=", "--initial-branch=main", "-q")
            (self.path / "orchard-v1").write_text(self._identity())
        if (
            self.path.is_symlink()
            or not self.path.is_dir()
            or any(p.is_symlink() for p in self.path.rglob("*"))
            or (self.path / "orchard-v1").read_text() != self._identity()
            or (self.path / "commondir").exists()
            or (self.path / "objects/info/alternates").exists()
            or self.git("rev-parse", "--is-bare-repository") != "true"
        ):
            raise ValueError("invalid rehearsal repository")

    def _identity(self):
        config = sha256((self.path / "config").read_bytes()).hexdigest()
        return f"{self.path.stat().st_ino}:{config}"

    def git(self, *args, data=b"", index=None):
        env = dict(
            PATH=os.defpath,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_ALLOW_PROTOCOL="",
            GIT_NO_REPLACE_OBJECTS="1",
            GIT_DIR=".",
        )
        if index:
            env["GIT_INDEX_FILE"] = str(index)
        return (
            subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", *args],
                cwd=self.path,
                env=env,
                input=data,
                capture_output=True,
                check=True,
                timeout=15,
            )
            .stdout.decode()
            .strip()
        )

    def tree(self, pack):
        # Only complete regular-file snapshots qualify. Never silently drop a binding.
        entries = bytearray()
        count = 0
        for name, mode, resource in files(pack, pack.head):
            if mode == "120000" or resource.metadata.get("local_only", False) is not False:
                raise ValueError("restricted resource")
            oid = self.git("hash-object", "-w", "--stdin", data=resource.read(0, resource.size))
            entries.extend(f"{mode} {oid}\t{name}\0".encode())
            count += 1
        if not count or count != sum(1 for _ in pack.resources()):
            raise ValueError("expected only native file bindings")
        with TemporaryDirectory(dir=self.path) as tmp:
            index = os.path.join(tmp, "index")
            self.git("update-index", "-z", "--index-info", data=entries, index=index)
            return self.git("write-tree", index=index)

    def commit(self, tree, record, parent=None):
        # A fixed fixture identity/time makes lost-response retries byte-identical.
        who = "Orchard <fixture@example.invalid> 1700000000 +0000"
        headers = f"tree {tree}\n" + (f"parent {parent}\n" if parent else "")
        body = json.dumps(record, sort_keys=True, separators=(",", ":"))
        raw = f"{headers}author {who}\ncommitter {who}\n\n{body}\n".encode()
        return self.git("hash-object", "-t", "commit", "-w", "--stdin", data=raw)

    def head(self):
        if (self.path / MAIN).read_bytes().startswith(b"ref:"):
            raise ValueError("expected direct main ref")
        return self.git("rev-parse", "--verify", MAIN)

    def advance(self, expected, proposed):
        try:
            self.git("update-ref", "--no-deref", MAIN, proposed, expected)
        except subprocess.CalledProcessError:
            current = self.head()
            if current != expected:
                raise StalePublication(expected, current, proposed) from None
            raise
