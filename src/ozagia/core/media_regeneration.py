"""Reproduce the pinned media generator failure and compare disposable outputs."""

from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

from ozagia.core import media_impact
from ozagia.core.inventory_review import PIN
from ozagia.core.migration_delivery import original
from ozagia.core.renewal_review import _unique
from ozagia.core.renewal_review import _read
from ozagia.core.work_generation import digest

KIND = "media-regeneration-v1"
ARCHIVE = "75a9a829409bbaf3d656cc7f61d29f42da5bf8bb915543bdb284892feba29f19"
TOOL = "tools/controller_migration/manifest_gen.py"
VIDEO = "org.ozma.controller.video-streams"
OLD = "cc6873d6e9391121caacfb010fef59c8c9a12f2c"
INDEXED = "5080881ef6ad3c62ae483940f92f88dda15d36cb"
INDEX = "capabilities/index.json"
MANIFEST = "capabilities/media/manifest.json"
OVERRIDES = "capabilities/media/overrides.json"
OUTPUTS = {
    "index.json": "712ada9fc17460c40fac1d958b7c252d30267da404f2ac911a66bc45bb917b53",
    "local-policy.json": "4466bdf758d0abfc92f819382cc563f3a957067ede6c6c99775ea82555a14784",
    "media/contract.md": "8222f9f09c0debb25de7bbeaae7753562e2a0c5fea1752d4d502b4c7dde21581",
    "media/contract.schema.json": "7239416e570ba007cf2ad5a2b4efa14ce6285ee3f8f48e68273c453338fd0ff3",
    "media/inventory.json": "ef34802d740909b3701568947c75480beace2821d2b2266ec8195d879baf8d29",
    "media/manifest.json": "58d57ea1c5a013801ba5eec79e05f9eeef904726484eb1dab830fd7522351588",
}
STALE = [
    "stale: controller tree changed since A3 (live bcecde27f3d3 != A3 f1c5021806f7); rerun the A3 generators, then this one",
    "stale: media: manifest.json is stale",
    "stale: media: contract.md is stale",
    "stale: media: index.json entry is stale",
]


def require(ok):
    if not ok:
        raise ValueError("unexpected media regeneration evidence")


def parse(raw):
    return json.loads(raw, object_pairs_hook=_unique)


def compare(before, after):
    removed = [item for item in before["manifest"]["requires"] if item["contract"] == VIDEO]
    require(removed == [dict(contract=VIDEO, major=1, min_minor=0)])
    remaining = [item for item in before["manifest"]["requires"] if item["contract"] != VIDEO]
    expected = dict(before, manifest=dict(before["manifest"], requires=remaining))
    require(digest(expected) == digest(after))
    return removed


def reproduce(root, state):
    raw = original(
        root,
        "archive",
        PIN,
        "--",
        "controller",
        "capabilities",
        "docs/controller-migration",
        "docs/media-migration",
        TOOL,
    )
    require(sha256(raw).hexdigest() == ARCHIVE)
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        src = Path(tmp) / "source"
        out = Path(tmp) / "output"
        out.mkdir()
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            require(all(m.isfile() or m.isdir() for m in archive))
            archive.extractall(src, filter="data")
        cmd = [
            "bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib64",
            "/lib64",
            "--clearenv",
            "--ro-bind",
            src,
            "/work",
            "--chdir",
            "/work",
        ]
        tool = ["/usr/bin/python3", "-IB", TOOL, "--cap", "media"]
        checked = subprocess.run([*cmd, *tool, "--check"], capture_output=True, timeout=45)
        require(
            checked.returncode == 1
            and not checked.stderr
            and checked.stdout.decode().splitlines() == STALE
        )
        subprocess.run(
            [*cmd, "--bind", out, "/out", *tool, "--out", "/out"],
            capture_output=True,
            timeout=45,
            check=True,
        )
        require({str(f.relative_to(out)) for f in out.rglob("*")} == set(OUTPUTS) | {"media"})
        files = {}
        for name in OUTPUTS:
            path = out / name
            require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1)
            files[name] = path.read_bytes()
        return files


def inspect(root, impact, files):
    require(
        impact["revision"] == PIN
        and impact["comparison"]["video_streams_conflict"] is True
        and impact["comparison"]["provenance_matches"] is False
        and impact["acceptance"] is None
    )
    require({name: sha256(raw).hexdigest() for name, raw in files.items()} == OUTPUTS)

    def blob(rev, name):
        return original(root, "cat-file", "blob", rev + ":" + name)

    def index(rev):
        return parse(blob(rev, INDEX))["capabilities"]["media"]

    old, current = index(OLD), index(PIN)
    fresh = parse(files["index.json"])["capabilities"]["media"]
    require(
        current == index(INDEXED)
        and old["a3_inventory_sha256"] == impact["comparison"]["signoff_digest"]
        and current["a3_inventory_sha256"]
        == fresh["a3_inventory_sha256"]
        == impact["comparison"]["inventory_digest"]
        and blob(OLD, MANIFEST) == files["media/manifest.json"]
    )
    for entry, dropped in ((old, True), (current, False), (fresh, True)):
        (edge,) = entry["library_edges"]
        require(
            edge["library"] == "ozma-media-probe"
            and edge["replaces_requirement"] == "video-streams"
            and edge["contract_requirement_dropped"] is dropped
        )
    for key, name in [("generator_sha256", TOOL), ("overrides_sha256", OVERRIDES)]:
        require(
            current[key] == sha256(blob(INDEXED, name)).hexdigest() != fresh[key]
            and fresh[key] == sha256(blob(PIN, name)).hexdigest()
        )
    for name, value in current["outputs_sha256"].items():
        require(value == sha256(blob(PIN, "capabilities/media/" + name)).hexdigest())
    for name, value in fresh["outputs_sha256"].items():
        require(value == OUTPUTS["media/" + name])
    removed = compare(parse(blob(PIN, MANIFEST)), parse(files["media/manifest.json"]))
    return dict(
        archive=ARCHIVE,
        revision=PIN,
        historical_manifest=OLD,
        index_revision=INDEXED,
        check_exit=1,
        findings=STALE,
        outputs=OUTPUTS,
        removed_requirements=removed,
        operations=fresh["operations"],
        issues_before=current["issues"],
        issues_after=fresh["issues"],
        status="stale_inventory_review_required",
        scope="disposable media-only generation",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def collected(folder):
    require(folder.is_dir() and not folder.is_symlink() and not folder.stat().st_mode & 0o077)
    require({str(f.relative_to(folder)) for f in folder.rglob("*")} == set(OUTPUTS) | {"media"})
    return {name: _read(folder, name) for name in OUTPUTS}


def generate(root, folder, impact):
    files = reproduce(root, folder.parent)
    require({name: sha256(raw).hexdigest() for name, raw in files.items()} == OUTPUTS)
    folder.mkdir(mode=0o700)
    (folder / "media").mkdir(mode=0o700)
    for name, raw in files.items():
        with (folder / name).open("xb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
    for path in (folder / "media", folder, folder.parent):
        fd = os.open(path, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return inspect(root, impact, collected(folder))


def scope():
    return [ARCHIVE, OUTPUTS, digest(Path(__file__).read_text())]


def register(work, stages, member):
    if work.snapshot not in media_impact.DELIVERY_SNAPSHOTS or "media_impact" not in stages:
        return
    parent = stages["media_impact"]["record"]
    key = work.add(
        "ozma-media",
        KIND,
        scope(),
        lambda: generate(
            Path(member["root"]), work.state / ("regeneration-" + key), work.results[parent]
        ),
        heavy=True,
        parents=[parent],
    )
    if key in work.results:
        stages["media_regeneration"] = dict(record=key, **work.results[key])


def audit(state, graph, impl, queue, read):
    link = queue.get("media_regeneration")
    if graph["snapshot_digest"] not in media_impact.DELIVERY_SNAPSHOTS:
        require(link is None)
        return
    require(isinstance(link, dict) and digest(link) == digest(impl.get("media_regeneration")))
    key = link["record"]
    parent = queue["media_impact"]["record"]
    impact = read(parent, media_impact.KIND)
    record = read(key, KIND)
    require(
        record["scope"]["parents"] == {parent: impact["digest"]}
        and record["scope"]["inputs"] == digest(scope())
        and record["scope"]["project"] == "ozma-media"
    )
    (member,) = [m for m in graph["members"] if m["id"] == "ozma-media"]
    expected = inspect(
        Path(member["root"]), impact["result"], collected(state / ("regeneration-" + key))
    )
    require(
        record["digest"] == digest(expected)
        and digest(link) == digest(dict(record=key, **expected))
    )
