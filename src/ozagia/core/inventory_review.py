"""Keep historical working-tree observations separate from Git reconstruction."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess

from ozagia.core.work_generation import digest

TASK = "ozma-controller:parity:INV-1"
REPORT = "6d2439debef92f9b39bf86d269aa6cf56e3ae45d37bbd1dd27f358eac76bcfe9"


PIN = "853bd0e8f3357160cf5a8becd131046bb67aa4cf"
LEFT = "d6e7d653728b6174a34d6c07e556f8682bbe3425"
RIGHT = "23080e616df39108e5491197ecf867587a68c975"
C0 = "5b504329d0912e4873310925a8513af1de88dab55656b89b7a00d068fad3839e"
A3 = "f1c5021806f7c2fcc98ee5a10deddd07df59c7c36042c3ae66db1ac95d483b07"
CURRENT = "bcecde27f3d37781f5e2215dec55c800812df06b3e7fe475571c2edfa5795006"


def files_at(root, revision, git):
    entries = {}
    for entry in git(root, "ls-tree", "-rz", revision, "--", "controller").split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        if path.endswith(b".py") and not set(path.split(b"/")) & {
            b"tests",
            b"__pycache__",
            b"node_modules",
        }:
            if meta.split()[0] not in (b"100644", b"100755") or b"\n" in path or b"\t" in path:
                raise ValueError("ambiguous source inventory")
            entries[path] = meta.split()[2]
    return entries


def fingerprint(root, entries):
    raw = subprocess.check_output(
        ["git", "-C", root, "cat-file", "--batch"],
        input=b"".join(v + b"\n" for v in entries.values()),
        timeout=30,
    )
    cursor = 0
    lines = []
    for path, oid in entries.items():
        pos = raw.index(b"\n", cursor)
        seen, kind, size = raw[cursor:pos].split()
        cursor = pos + int(size) + 2
        if seen != oid or kind != b"blob" or raw[cursor - 1 : cursor] != b"\n":
            raise ValueError("object mismatch")
        lines.append(path + b"\t" + sha256(raw[pos + 1 : cursor - 1]).hexdigest().encode() + b"\n")
    if cursor != len(raw):
        raise ValueError("unconsumed inventory")
    return sha256(b"".join(sorted(lines))).hexdigest()


def historical(read):
    base = read("docs/controller-migration/core-replay/baseline/provenance.json")
    if base["controller_files"] != 369 or any(
        base[k] != C0
        for k in (
            "controller_inventory_sha256",
            "a3_inventory_sha256",
            "capability_map_inventory_sha256",
        )
    ):
        raise ValueError("historical C0 mismatch")
    for name in ("ownership-map", "callback-graph", "capability-map"):
        data = read("docs/controller-migration/" + name + ".json")["inventory"]
        if (data["ozma_head"], data["controller_files"], data["controller_inventory_sha256"]) != (
            LEFT,
            370,
            A3,
        ):
            raise ValueError("historical A3 mismatch")
    for prefix in ("", "ozma-controller/"):
        if read(prefix + "capabilities/core/core.json")["a3_inventory_sha256"] != A3:
            raise ValueError("capability digest mismatch")
    return dict(C0=dict(count=369, digest=C0), A3=dict(count=370, digest=A3), reconstructed=False)


def compare(root, git):
    pins = {}

    def read(name):
        raw = git(root, "show", PIN + ":" + name)
        pins[name] = sha256(raw).hexdigest()
        return json.loads(raw)

    history = historical(read)
    left = files_at(root, LEFT, git)
    right = files_at(root, RIGHT, git)
    if files_at(root, PIN, git) != right:
        raise ValueError("controller sources changed")
    return dict(
        history=history,
        inputs=pins,
        revision=PIN,
        committed={
            rev: dict(count=len(files), digest=fingerprint(root, files))
            for rev, files in [(LEFT, left), (RIGHT, right)]
        },
        added=sorted(k.decode() for k in right.keys() - left.keys()),
        removed=sorted(k.decode() for k in left.keys() - right.keys()),
        changed=sorted(k.decode() for k in left.keys() & right.keys() if left[k] != right[k]),
        approval=None,
        dispatch_authorized=False,
        g_core_accepted=False,
    )


def evidence_matches(proposal):
    return digest(proposal) == REPORT


def verdict(ok):
    return dict(
        verified=ok,
        scope="committed comparison only",
        historical_working_tree_reconstructed=False,
        remaining="C0 and A3 original working trees unavailable; retain historical observations",
        approval=None,
    )


def verify(root, git, proposal):
    if not evidence_matches(proposal):
        return verdict(False)
    inputs = {}

    def read(name):
        raw = git(root, "--no-replace-objects", "cat-file", "blob", PIN + ":" + name)
        inputs[name] = sha256(raw).hexdigest()
        return json.loads(raw)

    history = historical(read)
    paths = {status: [] for status in ("A", "M", "D")}
    for line in (
        git(
            root,
            "--no-replace-objects",
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--name-status",
            LEFT,
            RIGHT,
            "--",
            "controller",
        )
        .decode()
        .splitlines()
    ):
        status, path = line.split("\t")
        if path.endswith(".py") and not set(Path(path).parts) & {
            "tests",
            "node_modules",
            "__pycache__",
        }:
            paths[status].append(path)
    expected = {
        LEFT: dict(
            count=347, digest="df0b107838e501567b5bdab307ac2f2fd442326f818f44235b53234f3ccba618"
        ),
        RIGHT: dict(count=372, digest=CURRENT),
    }
    ok = (
        proposal["revision"] == PIN
        and proposal["inputs"] == inputs
        and proposal["history"] == history
        and proposal["committed"] == expected
        and proposal["history"]["reconstructed"] is False
        and proposal["g_core_accepted"] is False
        and proposal["approval"] is None
        and proposal["dispatch_authorized"] is False
        and [len(paths[k]) for k in ("A", "M", "D")] == [25, 45, 0]
        and all(
            sorted(paths[k]) == proposal[name]
            for k, name in [("A", "added"), ("M", "changed"), ("D", "removed")]
        )
    )
    return verdict(ok)


VERSION = ["controller-comparison-v2", PIN, REPORT]


def audit(graph, impl, read):
    row = impl["requirements"].get(TASK, {})
    if row.get("stage") != "review_required":
        return
    proposal = read(row["proposal"], "implementation-v1")
    check = read(row["verification"], "independent-check-v1")
    if not (
        [m["revision"] for m in graph["members"] if m["id"] == "ozma-controller"] == [PIN]
        and proposal["scope"]["inputs"] == check["scope"]["inputs"] == digest([TASK, VERSION])
        and check["scope"]["parents"] == {row["proposal"]: REPORT}
        and evidence_matches(proposal["result"])
        and digest(check["result"]) == digest(verdict(True))
    ):
        raise ValueError("unbound controller inventory")


def adapter(graph, queue, git):
    task = TASK
    if graph["snapshot_digest"] != queue["snapshot_digest"] or not any(
        t["id"] == task and not t["blockers"] and t["source_revision_state"] == "current"
        for t in queue["candidates"]
    ):
        return {}
    (member,) = [m for m in graph["members"] if m["id"] == "ozma-controller"]
    if member["revision"] != PIN:
        return {}
    root = Path(member["root"])
    return {
        task: (
            VERSION,
            lambda _: compare(root, git),
            lambda p: verify(root, git, p),
        )
    }
