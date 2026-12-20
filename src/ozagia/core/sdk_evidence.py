"""Read-only SDK compatibility evidence. Never issue or infer an owner observation."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

from ozagia.core.offline_suite import run_suite
from ozagia.core.work_generation import digest

G07 = "ozma-sdk:meta:G07"
G08 = "ozma-sdk:meta:G08"
# Sorted unittest identities from the pinned SDK, independent of suite output.
SUITES = {
    G07: (
        "test_sdk_consumer_attestation",
        11,
        "09117d42c6ca6456fab247fe1dc477a2573f62e9a61e1b2bebf3fb94bbfd4667",
    ),
    G08: (
        "test_sdk_snapshot_diff",
        9,
        "51c8e11162dcbeabfba86986caee31d432e0626912966dc6b3539167a2a01d21",
    ),
}
# Exact reviewed BASE -> CURRENT and reverse report, including invariant and source inventories.
REPORT = "b50f5a805b5edaeff498bcb20f921e4bd1f31a80569ddd01b1ddc7643632d297"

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
        contract["fields"] != sorted(FIELDS)
        or contract["consumers"] != list(CONSUMERS)
        or set(contract) != {"consumers", "fields", "format"}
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


def matches(graph, task, proposal, result):
    if [m["revision"] for m in graph["members"] if m["id"] == "ozma-sdk"] != [CURRENT]:
        return False
    _, count, inventory = SUITES[task]
    tests = result.get("tests")
    if not (
        isinstance(tests, list)
        and all(isinstance(t, str) for t in tests)
        and len(tests) == count
        and digest(sorted(tests)) == inventory
        and digest(result)
        == digest(
            dict(count=count, tests=tests, excluded=[], failed_tests=[], failures=0, errors=[])
        )
    ):
        return False
    if task == G08:
        return digest(proposal) == REPORT
    contract = dict(
        consumers=list(CONSUMERS),
        fields=sorted(FIELDS),
        format="org.ozma.sdk-consumer-observations/1",
    )
    return digest(proposal) == digest(requests(graph, contract))


def audit(graph, impl, read):
    for task in SUITES:
        row = impl["requirements"].get(task, {})
        if row.get("stage") != "review_required":
            continue
        proposal = read(row["proposal"], "implementation-v1")
        check = read(row["verification"], "independent-check-v1")
        verified = check["result"]
        if not (
            check["scope"]["parents"] == {row["proposal"]: proposal["digest"]}
            and check["scope"]["inputs"] == proposal["scope"]["inputs"]
            and verified["verified"] is True
            and verified["qualification"] == "unknown"
            and verified["scope"] == "offline comparison only"
            and matches(graph, task, proposal["result"], verified["result"])
        ):
            raise ValueError("unbound SDK comparison")


def adapters(graph, queue, sdk, git, mounts, scratch, inputs):
    revisions = {m["id"]: m["revision"] for m in graph["members"]}
    if revisions.get("ozma-sdk") != CURRENT or graph["snapshot_digest"] != queue["snapshot_digest"]:
        return {}
    allowed = {
        r["id"]
        for r in queue["candidates"]
        if not r["blockers"] and r["source_revision_state"] == "current"
    }

    def verify(proposal, task):
        module = SUITES[task][0]
        result = run_suite(mounts, [module], [], scratch)
        ok = matches(graph, task, proposal, result)
        if ok:
            rebuilt = (
                requests(graph, inspect_sdk(mounts, "fields"))
                if task == G07
                else snapshots(sdk, git, mounts, scratch)
            )
            ok = digest(rebuilt) == digest(proposal)
        return dict(
            verified=ok, result=result, scope="offline comparison only", qualification="unknown"
        )

    jobs = {
        G07: (
            ["owner-requests-v2", inputs, SUITES[G07]],
            lambda _: requests(graph, inspect_sdk(mounts, "fields")),
            lambda p: verify(p, G07),
        ),
        G08: (
            ["structural-diff-v2", BASE, inputs, SUITES[G08], REPORT],
            lambda _: snapshots(sdk, git, mounts, scratch),
            lambda p: verify(p, G08),
        ),
    }
    return {key: value for key, value in jobs.items() if key in allowed}
