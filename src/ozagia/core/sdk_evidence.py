"""Read-only SDK compatibility evidence. Never issue or infer an owner observation."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

from ozagia.core.offline_suite import run_suite

BASE = "242034eb4d636fc86539c0997740609d0d868a83"
CURRENT = "05ebf951180f7b2a18e675c0b0fb3ca76ee49441"
CONSUMERS = {
    "studio": "ozmastudio",
    "ozagia": "ozagia",
    "ozmaos": "ozmaos",
    "controller": "ozma-controller",
}
FIELDS = {
    "consumer",
    "owner",
    "owner_revision",
    "sdk_revision",
    "consumer_revision",
    "operation",
    "direction",
    "scope",
    "target",
    "artifact_digest",
    "expires_at_ms",
    "max_age_ms",
    "status",
    "observed_at_ms",
}
RUN = """import sys,json
from pathlib import Path
sys.path.insert(0,'/work/tools')
if sys.argv[1]=='fields':
    import sdk_consumer_attestation as a
    print(json.dumps(dict(consumers=list(a.CONSUMERS),fields=sorted(a.OBSERVATION_FIELDS),format=a.FORMAT)))
else:
    import sdk_graph,sdk_snapshot_diff
    old,new=[sdk_graph.build(Path(p)) for p in ('/baseline','/work')]
    def diff(x,y):
        return sdk_snapshot_diff.diff_json(json.dumps(x,sort_keys=True),json.dumps(y,sort_keys=True))
    print(json.dumps(dict(old=old,new=new,forward=diff(old,new),reverse=diff(new,old))))"""


def inspect_sdk(mounts, mode, baseline=None):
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
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--clearenv",
        "--dir",
        "/work",
    ]
    for name in ("tools", "spec", "conformance"):
        cmd.extend(["--ro-bind", mounts[name], "/work/" + name])
    if baseline:
        cmd.extend(["--ro-bind", baseline, "/baseline"])
    return json.loads(
        subprocess.check_output(
            [*cmd, "--chdir", "/work", "/usr/bin/python3", "-IB", "-c", RUN, mode], timeout=40
        )
    )


def requests(graph, contract):
    if (
        set(contract["fields"]) != FIELDS
        or set(contract["consumers"]) != CONSUMERS.keys()
        or contract["format"] != "org.ozma.sdk-consumer-observations/1"
    ):
        raise ValueError("changed attestation contract")
    pins = {m["id"]: m["revision"] for m in graph["members"]}
    return dict(
        contract=contract,
        requests=[
            dict(
                consumer=name,
                consumer_revision=pins[project],
                sdk_revision=pins["ozma-sdk"],
                state="unknown",
                reason="owner evidence not supplied",
            )
            for name, project in CONSUMERS.items()
        ],
        owner_attestations=[],
        approval=None,
        dispatch_authorized=False,
    )


def diff_report(data):
    old, new = data["old"], data["new"]
    for before, after, key in ((old, new, "forward"), (new, old, "reverse")):
        result = data[key]
        pins = {
            k: sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()
            for k, v in [("old", before), ("new", after)]
        }
        if result["input_utf8_sha256"] != pins or result["compatibility"] != "not assessed":
            raise ValueError("unbound graph comparison")
        for section, field in [("nodes", "id"), ("sources", "path")]:
            left, right = before[section], after[section]
            for label, expected in [
                ("removed", left.keys() - right.keys()),
                ("added", right.keys() - left.keys()),
                ("changed", {n for n in left.keys() & right.keys() if left[n] != right[n]}),
            ]:
                actual = [v[field] for v in result[section][label]]
                if sorted(actual) != sorted(expected):
                    raise ValueError("directional diff mismatch")

        def edge(row):
            return json.dumps(row, sort_keys=True)

        for change in result["sources"]["changed"]:
            if (
                change["old"] != before["sources"][change["path"]]
                or change["new"] != after["sources"][change["path"]]
            ):
                raise ValueError("source digest mismatch")
        left, right = [set(map(edge, g["edges"])) for g in (before, after)]
        for label, expected in [("removed", left - right), ("added", right - left)]:
            if sorted(map(edge, result["edges"][label])) != sorted(expected):
                raise ValueError("edge mismatch")
        for removed in result["nodes"]["removed"]:
            incoming = [e for e in before["edges"] if e["target"] == removed["id"]]
            if removed["node"] != before["nodes"][removed["id"]] or sorted(
                map(edge, incoming)
            ) != sorted(map(edge, removed["incoming_edges"])):
                raise ValueError("lost consumer impact")
        if before != after and result["review_required"] is not True:
            raise ValueError("unreviewed change")
    return dict(
        baseline=BASE,
        candidate=CURRENT,
        forward=data["forward"],
        reverse=data["reverse"],
        remaining="field, wire and semantic compatibility require independent counterexamples",
        approval=None,
        dispatch_authorized=False,
    )


def snapshots(sdk, git, mounts, scratch):
    # Only materialize data. The pinned current tool reads both revisions in the same sandbox.
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        root = Path(tmp)
        for name in ("spec", "conformance/suites/core"):
            tree = git(sdk, "ls-tree", "-r", "-z", BASE, "--", name)
            entries = [row.split(b"\t", 1) for row in tree.split(b"\0") if row]
            if len(entries) > 5000 or any(
                meta.split()[0] not in (b"100644", b"100755") for meta, _ in entries
            ):
                raise ValueError("unsupported source tree")
            for meta, raw in entries:
                path = raw.decode()
                if not path.startswith(name + "/") or ".." in Path(path).parts:
                    raise ValueError("unexpected source path")
                target = root / path
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_bytes(git(sdk, "cat-file", "blob", meta.split()[2].decode()))
        return diff_report(inspect_sdk(mounts, "diff", root))


def adapters(graph, queue, sdk, git, mounts, scratch, inputs):
    revisions = {m["id"]: m["revision"] for m in graph["members"]}
    if revisions.get("ozma-sdk") != CURRENT or graph["snapshot_digest"] != queue["snapshot_digest"]:
        return {}
    allowed = {
        r["id"]
        for r in queue["candidates"]
        if not r["blockers"] and r["source_revision_state"] == "current"
    }

    def verify(proposal, module, count):
        result = run_suite(mounts, [module], [], scratch)
        ok = (
            result["count"] == count
            and not result["errors"]
            and not result["failures"]
            and proposal["approval"] is None
            and proposal["dispatch_authorized"] is False
        )
        if module == "test_sdk_consumer_attestation":
            ok = (
                ok
                and not proposal["owner_attestations"]
                and len(proposal["requests"]) == 4
                and all(
                    r["state"] == "unknown"
                    and revisions[CONSUMERS[r["consumer"]]] == r["consumer_revision"]
                    for r in proposal["requests"]
                )
            )
        else:
            ok = (
                ok
                and proposal["forward"]["input_utf8_sha256"]["old"]
                == proposal["reverse"]["input_utf8_sha256"]["new"]
            )
        return dict(
            verified=ok, result=result, scope="offline comparison only", qualification="unknown"
        )

    jobs = {
        "ozma-sdk:meta:G07": (
            ["owner-requests-v1", inputs],
            lambda _: requests(graph, inspect_sdk(mounts, "fields")),
            lambda p: verify(p, "test_sdk_consumer_attestation", 11),
        ),
        "ozma-sdk:meta:G08": (
            ["structural-diff-v1", BASE, inputs],
            lambda _: snapshots(sdk, git, mounts, scratch),
            lambda p: verify(p, "test_sdk_snapshot_diff", 9),
        ),
    }
    return {key: value for key, value in jobs.items() if key in allowed}
