"""Build and inspect OzmaPack snapshots and publish reviewed resource replacements."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

from ozagia.core.bounded_read import open_regular
from ozagia.edit import authority, governed
from ._delta.ozmapack import Package
from ._delta.delta_ledger import Ledger


def _put(batch, root, rel, fmt, *, key=None, metadata=None, shared=False):
    rel = governed.relative(rel)
    key = key or "file:" + rel
    metadata = {"path": rel} if metadata is None else metadata
    with open_regular(root, root / rel) as stream:
        prior = os.fstat(stream.fileno())
        if fmt in ("ocelot-seed", "ocelot-graph"):
            revision = batch.ocelot(key, stream, seed=fmt == "ocelot-seed", metadata=metadata)
        else:
            revision = batch.put(key, stream, kind=fmt, metadata=metadata, reflink=shared)
        if prior.st_ctime_ns != os.fstat(stream.fileno()).st_ctime_ns or not os.path.samestat(
            prior, (root / rel).lstat()
        ):
            raise ValueError("source changed during export")
        return revision


def create(path, root, files, seeds, graphs, tracked, events, *, alignment=None, shared=False):
    if shared and (seeds or graphs):
        raise ValueError("use --file to clone unchanged native bytes")
    if os.environ.get("OZAGIA_EDIT_TICKET") or authority.policy(root):
        raise ValueError("export requires an unrestricted local operator")
    if path.resolve().is_relative_to(root):
        raise ValueError("export outside the source checkout")
    selected = {}
    if tracked:
        raw = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--", "."]
        )
        selected.update((os.fsdecode(f), "bytes") for f in raw.split(b"\0") if f)
    for paths, kind in ((files, "bytes"), (seeds, "ocelot-seed"), (graphs, "ocelot-graph")):
        for rel in paths:
            rel = governed.relative(rel)
            if rel in selected and selected[rel] != "bytes":
                raise ValueError("duplicate representation")
            selected[rel] = kind
    if not selected and not events:
        raise ValueError("select --file, --seed, --graph, --tracked or --events")
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "snapshot.ozma"
        with Package.create(staged, alignment=alignment or (4096 if shared else None)) as p:
            # The private staging file permits many bounded batches before export.
            names = sorted(selected)
            for i in range(0, len(names), 256):
                with p.workspace(expected=p.head, evidence={"origin": "ozagia:export"}) as batch:
                    for rel in names[i : i + 256]:
                        _put(batch, root, rel, selected[rel], shared=shared)
            if events:
                db = governed.database(root)
                if not db.is_file():
                    raise ValueError("missing edit history")
                with p.workspace(
                    expected=p.head, evidence={"origin": "ozagia:edit-events"}
                ) as batch:
                    batch.ledger(Ledger(db))
            result = p.verify()
        os.chmod(staged, 0o600)
        os.link(staged, path)
        return result


class _Preview(Exception):
    pass


def replace(path, root, key, source, *, review=None, approvals=None):
    """Recompute the candidate under the transaction lock; preview rolls back."""
    if path.is_symlink() or path.resolve() != path.absolute() or path.stat().st_nlink != 1:
        raise ValueError("linked package")
    if path.resolve().is_relative_to(root):
        raise ValueError("package must be outside the source checkout")
    if os.environ.get("OZAGIA_EDIT_TICKET"):
        raise ValueError("worker tickets do not grant package publication")
    policy = authority.policy(root)
    with Package.open(path, writable=True) as p:
        base = p.head
        current = p.resolve(key, at=base)
        rel = current.metadata.get("path")
        if not rel or current.kind not in (
            "bytes",
            "org.ozma.ocelot.seed/1",
            "org.ozma.ocelot.graph/1",
        ):
            raise ValueError("expected an exported file resource")
        fmt = {
            "org.ozma.ocelot.seed/1": "ocelot-seed",
            "org.ozma.ocelot.graph/1": "ocelot-graph",
        }.get(current.kind, "bytes")
        script = {"file": rel, "ops": [{"op": "package_replace"}], "approvals": approvals or {}}
        try:
            with p.workspace(expected=base) as batch:
                candidate = _put(batch, root, source, fmt, key=key, metadata=current.metadata)
                data = {
                    "package": p.id,
                    "destination": str(path.resolve()),
                    "base": base,
                    "key": key,
                    "before": current.revision,
                    "candidate": candidate,
                    "source": source,
                    "root": str(root),
                    "policy": policy,
                }
                pin = hashlib.sha256(
                    json.dumps(data, sort_keys=True, allow_nan=False).encode()
                ).hexdigest()
                result = {
                    "review": pin,
                    "base": base,
                    "candidate": candidate,
                    "before": current.revision,
                    "applied": False,
                }
                if review is None:
                    raise _Preview
                if review != pin:
                    raise ValueError("stale package review")
                reviewers = authority.approve(policy, pin, script)
                batch.text = json.dumps(
                    {
                        "review": pin,
                        "reviewers": reviewers,
                        "approvals": script["approvals"] if reviewers else {},
                        "operation": "package_replace",
                        "inputs": data,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                )
        except _Preview:
            return result
        observed = p.resolve(key, at=batch.generation)
        if observed.revision != candidate:
            raise ValueError("published revision mismatch")
        return {**result, "applied": True, "head": batch.generation}


def _diff(package, before, after):
    """Merge two ordered binding streams without loading payloads or full catalogs."""
    from heapq import merge
    from itertools import groupby
    from operator import itemgetter

    def bindings(point, side):
        for r in package.resources(at=point):
            yield (r.resource_id, r.representation_id), side, r.revision

    rows = merge(bindings(before, 0), bindings(after, 1))
    for (key, rep), group in groupby(rows, key=itemgetter(0)):
        revisions = [None, None]
        for _, side, revision in group:
            revisions[side] = revision
        old, new = revisions
        if old != new:
            yield {
                "resource_id": key,
                "representation_id": rep,
                "before_revision_id": old,
                "after_revision_id": new,
                "change": "added" if old is None else "removed" if new is None else "modified",
            }


WORK_ACTIONS = ("import", "work", "capture", "publish", "build", "executable")


def _workflow(a, root):
    from ._delta import ozmapack_build as builder, ozmapack_git as bridge

    if os.environ.get("OZAGIA_EDIT_TICKET") or authority.policy(root):
        raise ValueError("unrestricted operator required")
    if a.action in ("import", "work", "build", "executable"):
        if not a.output or a.output.resolve().is_relative_to(root) or a.output.exists():
            raise ValueError("choose an absent --output outside --root")
    if a.action == "import":
        if a.package != Path("git"):
            raise ValueError("use import git --root LOCAL_REPOSITORY")
        return bridge.snapshot(root, a.output, a.ref)
    if a.action == "capture" and a.package.resolve().is_relative_to(root):
        raise ValueError("keep the package outside the workspace")
    with Package.open(a.package, writable=a.action == "capture") as p:
        point = a.at or p.head
        if a.action == "executable":
            return builder.executable(p, point, a.output)
        if a.action == "build":
            if not a.recipe or not a.at or not a.trusted_build:
                raise ValueError("build needs --recipe, --at and --trusted-build (unsandboxed)")
            return builder.build(p, point, a.output, json.loads(a.recipe.read_text()))
        if a.action == "publish":
            if not all([a.expected, a.at, a.message]):
                raise ValueError("publish needs --expected Git commit, --at and --message")
            return bridge.publish(
                p, point, root, a.remote, a.branch, a.expected, a.message, a.review
            )
        if a.action == "capture":
            if not a.at:
                raise ValueError("capture requires --at")
            return bridge.capture(
                p, point, a.file, a.remove, lambda name: open_regular(root, root / name), a.review
            )
        if a.goal and not (
            a.live and os.getenv("OZAGIA_EVAL_LIVE") == "1" and a.model and a.base_url
        ):
            raise ValueError("a goal needs --live, OZAGIA_EVAL_LIVE=1, --model and --base-url")
        p.verify()
        bridge.checkout(p, point, a.output)
    result = {"base": point, "workspace": str(a.output)}
    if a.goal:
        with tempfile.TemporaryDirectory() as tmp:
            prompt = Path(tmp) / "prompt"
            prompt.write_text(a.goal)
            command = [
                sys.executable,
                "-m",
                "ozagia.harness.native",
                "run",
                "--mode",
                "graph",
                "--workdir",
                str(a.output.resolve()),
                "--prompt-file",
                str(prompt),
                "--model",
                a.model,
                "--base-url",
                a.base_url,
                "--timeout",
                "300",
            ]
            if a.api_key_env:
                command.extend(["--api-key-env", a.api_key_env])
            subprocess.run(command, check=True, stdout=sys.stderr)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "create",
            "verify",
            "list",
            "history",
            "diff",
            "read",
            "page",
            "replace",
            "restore",
            "backup",
            "recover",
            "squashfs",
            "readonly",
            "widget",
            "widget-inspect",
            "ro-read",
            "ro-verify",
            "send",
            "receive",
            "standalone",
            "snapshot",
            "zfs-import",
            "zfs-export",
            "zfs-record",
            *WORK_ACTIONS,
        ],
    )
    parser.add_argument("--alignment", type=int, help="Optional volume extent alignment in bytes")
    parser.add_argument("--mode", choices=["shared", "independent"], default="independent")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--base-guid")
    parser.add_argument(
        "--layout",
        choices=["backup", "binary", "pack"],
        default="backup",
        help="SquashFS directory, target programs or embedded compact pack",
    )
    parser.add_argument("--target", help="Binary layout ELF target, e.g. aarch64-linux")
    parser.add_argument(
        "--sd", action="store_true", help="Wrap SquashFS in a one-partition MBR disk image"
    )
    parser.add_argument(
        "--block-size", type=int, help="Block bytes: native default 16384, SquashFS default 131072"
    )
    parser.add_argument(
        "--compression", choices=["gzip", "xz", "lz4", "zstd", "lzo", "none", "zlib"]
    )
    parser.add_argument("--pin", help="Trusted SHA-256 header pin for native read-only images")
    parser.add_argument(
        "--direct", action="append", default=[], help="Store this resource as aligned raw blocks"
    )
    parser.add_argument(
        "--base-image", type=Path, help="Reuse encoded blocks from this image with --pin"
    )
    parser.add_argument(
        "--links", action="store_true", help="Recreate safe relative symlinks during recovery"
    )
    parser.add_argument(
        "--hardlinks", action="store_true", help="Recreate original hard link groups"
    )
    parser.add_argument("--max-bytes", type=int, help="Maximum incoming transfer size")
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--remove", action="append", default=[])
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--expected", help="Exact upstream Git commit")
    parser.add_argument("--message")
    parser.add_argument("--recipe", type=Path)
    parser.add_argument(
        "--trusted-build",
        action="store_true",
        help="Run trusted host build commands without a sandbox",
    )
    parser.add_argument("--goal")
    parser.add_argument("--model")
    parser.add_argument("--base-url")
    parser.add_argument("--api-key-env")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("package", type=Path)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    for name in ("file", "seed", "graph"):
        parser.add_argument("--" + name, action="append", default=[])
    parser.add_argument(
        "--tracked", action="store_true", help="export current bytes of Git-tracked files"
    )
    parser.add_argument("--events", action="store_true", help="include local edit ledger events")
    parser.add_argument("--key")
    parser.add_argument("--rep", default="native")
    parser.add_argument("--at")
    parser.add_argument(
        "--from",
        dest="from_generation",
        help="Base generation for diff; --at defaults to the current head",
    )
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=16)
    parser.add_argument("--section", default="nodes")
    parser.add_argument("--source")
    parser.add_argument("--review")
    parser.add_argument("--approvals", type=json.loads)
    a = parser.parse_args(argv)
    root = a.root.resolve()
    try:
        from ._delta import ozmapack_zfs as zfs

        if a.action in ("restore", "standalone", "snapshot", "zfs-import"):
            if os.environ.get("OZAGIA_EDIT_TICKET") or authority.policy(root):
                raise ValueError("unrestricted operator required")
            target = a.package if a.action == "zfs-import" else a.output
            if not target or target.resolve().is_relative_to(root):
                raise ValueError("select destination outside source checkout")
        if a.action in ("widget", "widget-inspect"):
            from ._delta import ozmapack_widget

            if a.action == "widget":
                if (
                    not a.source
                    or os.environ.get("OZAGIA_EDIT_TICKET")
                    or authority.policy(root)
                    or a.package.resolve().is_relative_to(root)
                ):
                    raise ValueError(
                        "use --source under --root and a new destination outside it as unrestricted operator"
                    )
                with open_regular(root, root / governed.relative(a.source)) as src:
                    result = ozmapack_widget.create(a.package, src.read())
            else:
                result = ozmapack_widget.inspect(a.package, at=a.at)
        elif a.action in ("ro-read", "ro-verify"):
            from ._delta.ozmapack_ro import Image

            if not a.pin:
                raise ValueError("provide trusted --pin")
            with Image(a.package, pin=a.pin) as image:
                if a.action == "ro-verify":
                    result = image.verify()
                else:
                    if not a.key or not 0 <= a.offset or not 1 <= a.limit <= 1048576:
                        raise ValueError("expected key and valid range")
                    r = image.resolve(a.key, a.rep, at=a.at)
                    result = {
                        "revision": r.revision,
                        "size": r.size,
                        "kind": r.kind,
                        "base64": base64.b64encode(
                            r.read(a.offset, min(a.limit, r.size - a.offset))
                        ).decode(),
                    }
        elif a.action in ("backup", "recover", "send", "receive", "squashfs", "readonly"):
            from ._delta import ozmapack_backup as archive

            if os.environ.get("OZAGIA_EDIT_TICKET") or authority.policy(root):
                raise ValueError("unrestricted operator required")
            if a.action != "backup" and not a.at:
                raise ValueError("provide trusted head with --at")
            if a.action == "backup":
                result = archive.backup(
                    root, a.package, alignment=a.alignment, shared=a.mode == "shared"
                )
            elif a.action == "receive":
                if not a.max_bytes or a.package.resolve().is_relative_to(root):
                    raise ValueError("provide --max-bytes and a destination outside --root")
                result = archive.receive(
                    sys.stdin.buffer, a.package, expected=a.at, max_bytes=a.max_bytes
                )
            else:
                with Package.open(a.package) as p:
                    if a.action == "send":
                        archive.send(p, sys.stdout.buffer, expected=a.at)
                        return 0
                    if not a.output or a.output.resolve().is_relative_to(root):
                        raise ValueError("choose a new --output outside --root")
                    if a.action == "readonly":
                        from ._delta import ozmapack_ro

                        from contextlib import ExitStack

                        if a.compression not in (None, "zlib", "none", "lz4", "zstd"):
                            raise ValueError("native format supports zlib, lz4, zstd or none")
                        with ExitStack() as stack:
                            if a.base_image and not a.pin:
                                raise ValueError("provide --pin for base image")
                            base = (
                                stack.enter_context(ozmapack_ro.Image(a.base_image, pin=a.pin))
                                if a.base_image
                                else None
                            )
                            result = ozmapack_ro.export(
                                p,
                                a.output,
                                expected=a.at,
                                block_size=16384 if a.block_size is None else a.block_size,
                                codec=a.compression,
                                direct=a.direct,
                                alignment=4096 if a.alignment is None else a.alignment,
                                base=base,
                            )
                        print(json.dumps(result, sort_keys=True))
                        return 0
                    if a.action == "squashfs":
                        from ._delta import ozmapack_squashfs

                        result = ozmapack_squashfs.export(
                            p,
                            a.output,
                            expected=a.at,
                            layout=a.layout,
                            target=a.target,
                            sd=a.sd,
                            compression=a.compression or "gzip",
                            block_size=131072 if a.block_size is None else a.block_size,
                            alignment=4096 if a.alignment is None else a.alignment,
                            max_bytes=a.max_bytes,
                            links=a.links,
                        )
                        print(json.dumps(result, sort_keys=True))
                        return 0
                    result = archive.recover(
                        p,
                        a.output,
                        expected=a.at,
                        mode=a.mode,
                        links=a.links,
                        hardlinks=a.hardlinks,
                    )
        elif a.action in WORK_ACTIONS:
            result = _workflow(a, root)
        elif a.action == "create":
            result = create(
                a.package,
                root,
                a.file,
                a.seed,
                a.graph,
                a.tracked,
                a.events,
                alignment=a.alignment,
                shared=a.mode == "shared",
            )
        elif a.action == "zfs-import":
            if a.mode == "shared":
                raise ValueError("a pipe cannot share physical allocations")
            if a.package.exists():
                if not a.at:
                    raise ValueError("append needs --at with expected package head")
                with Package.open(a.package, writable=True) as p:
                    result = zfs.ingest(
                        p, sys.stdin.buffer, expected=a.at, key=a.key, expected_base=a.base_guid
                    )
            else:
                if a.at:
                    raise ValueError("missing base package")
                with tempfile.TemporaryDirectory(dir=a.package.parent) as tmp:
                    staged = Path(tmp) / "new"
                    with Package.create(staged, alignment=a.alignment) as p:
                        result = zfs.ingest(
                            p,
                            sys.stdin.buffer,
                            expected=p.head,
                            key=a.key,
                            expected_base=a.base_guid,
                        )
                    os.chmod(staged, 0o600)
                    os.link(staged, a.package)
        elif a.action == "replace":
            if not a.source or not a.key or a.rep != "native" or a.at:
                parser.error(
                    "replace needs --key and --source on the current native representation"
                )
            result = replace(
                a.package, root, a.key, a.source, review=a.review, approvals=a.approvals
            )
        else:
            from itertools import islice

            if not 0 <= a.offset or not 1 <= a.limit <= 1048576:
                raise ValueError("invalid aperture")
            with Package.open(a.package) as p:
                at = a.at or p.head
                if a.action == "verify":
                    result = p.verify(expected=a.at)
                elif a.action == "zfs-export":
                    zfs.export(p, a.key, sys.stdout.buffer, at=at, expected_base=a.base_guid)
                    return 0
                elif a.action == "zfs-record":
                    result = zfs.record(p, a.key, a.offset, at=at)
                elif a.action == "restore":
                    resource = p.resolve(a.key, a.rep, at=at)
                    resource.restore(a.output, mode=a.mode)
                    result = {
                        "revision": resource.revision,
                        "mode": a.mode,
                        "output": str(a.output),
                    }
                elif a.action in ("standalone", "snapshot"):
                    if a.at and p.head != a.at:
                        raise ValueError("snapshot requires current head")
                    if a.action == "standalone":
                        if a.mode == "shared":
                            raise ValueError("standalone requires independent writes")
                        p.standalone(a.output)
                    else:
                        p.snapshot(a.output, alignment=a.alignment, reflink=a.mode == "shared")
                    result = {"head": p.head, "output": str(a.output)}
                elif a.action == "diff":
                    if not a.from_generation:
                        raise ValueError("diff requires --from generation")
                    changes = _diff(p, a.from_generation, at)
                    result = {
                        "from": a.from_generation,
                        "at": at,
                        "items": list(islice(changes, a.offset, a.offset + min(256, a.limit))),
                    }
                elif a.action == "list":
                    result = {
                        "head": at,
                        "items": [
                            {
                                "key": r.resource_id,
                                "rep": r.representation_id,
                                "kind": r.kind,
                                "revision": r.revision,
                                "size": r.size,
                            }
                            for r in islice(
                                p.resources(at=at), a.offset, a.offset + min(256, a.limit)
                            )
                        ],
                    }
                elif a.action == "history":
                    result = list(
                        islice(p.history(a.key, a.rep), a.offset, a.offset + min(256, a.limit))
                    )
                else:
                    r = p.resolve(a.key, a.rep, at=at)
                    if a.action == "page":
                        result = r.page(a.section, a.offset, a.limit, at=at)
                    else:
                        result = {
                            "revision": r.revision,
                            "base64": base64.b64encode(r.pinned().read(a.offset, a.limit)).decode(),
                        }
        print(json.dumps(result, sort_keys=True))
        return 0
    except (
        ImportError,
        ValueError,
        KeyError,
        TypeError,
        OSError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
