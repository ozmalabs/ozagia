"""Prepare reviewed media test changes in a private Git index. Never update member refs."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys

from ozagia.core import suite_selection as suites
from ozagia.core.connected_fixture import V76, V77, V78, V79, V80, V81, V82
from ozagia.core.plan_evidence import MEDIA as CONTRACT, TEST, PINS
from ozagia.core.proposal_reconciliation import FILES, MEDIA, replay
from ozagia.core.work_generation import digest
from ozagia.edit import txn

SNAPSHOT = "969625aa59ceaa5d96a290ace73caa0496a9a743c78b266db2dea887de2ee711"
REVIEWED_SNAPSHOTS = frozenset({SNAPSHOT, V76, V77, V78, V79, V80, V81, V82})
BASE = "74ecd54ca63182e8124352dd22a2689365e53ea3"
REVIEW_TREE = "264ec3bc1c919f4b3ecfd9bf9fd4a23134768ab8"
# Canonical sorted pytest node IDs from BASE and the additions in REVIEW_TREE.
BASELINE_IDS = "87cf5740d0f64b8e779ff0db67ea8ab611c44f3fcb045c41a121b81103c8e8d5"
ADDED_IDS = "c1fae8d7c7f08b5741f4a809d548b81419c762046dedae7b6a2dfa99af198b01"
PROJECT = "ozma-media"
TARGETS = {MEDIA + phase: "tests/unit/" + path for phase, path in FILES.items()}
KIND = "media-review-index-v1"
CHECK = "media-combined-tests-v1"
LIMITS = dict(
    approval=None, acceptance=None, integrated=False, dispatch_authorized=False, live_handover=False
)


def require(ok):
    if not ok:
        raise ValueError("unbound media review change")


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", root, "-c", "core.hooksPath=/dev/null", *args],
        env=dict(
            PATH=os.environ["PATH"],
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL="/dev/null",
            GIT_TERMINAL_PROMPT="0",
            GIT_NO_REPLACE_OBJECTS="1",
            GIT_ALLOW_PROTOCOL="",
        ),
        timeout=60,
    )


def prepare(member, reconciliation, results, *, snapshot=SNAPSHOT):
    require(
        snapshot in REVIEWED_SNAPSHOTS
        and member["id"] == PROJECT
        and member["revision"] == PINS[PROJECT][1]
        and reconciliation["verified"] is True
        and reconciliation["approval"] is None
        and reconciliation["acceptance"] is None
        and reconciliation["dispatch_authorized"] is False
    )
    source = Path(member["root"])
    files = {}
    edits = {}
    for task, path in TARGETS.items():
        link = reconciliation["links"][task]
        proposal, check = (results[link[k]] for k in ("proposal", "verification"))
        require(
            link["revision"] == proposal["revision"] == member["revision"]
            and proposal["task"] == task
            and proposal["snapshot"] == snapshot
            and proposal["file"] == path
            and proposal["status"] == "review_required"
            and check["verified"] is True
            and all(
                x["approval"] is None and x["dispatch_authorized"] is False
                for x in (proposal, check)
            )
        )
        if path == TEST:
            inputs = {
                name: git(source, "show", member["revision"] + ":" + name)
                for name in (TEST, CONTRACT)
            }
        else:
            name, inputs = suites.projection(member, int(task[-1]), git)
            require(name == path)
        files.update(inputs)
        raw = inputs[path]
        candidate = proposal["candidate"]
        require(
            sha256(raw).hexdigest() == proposal["base"]
            and replay(raw.decode(), proposal["diff"], path) == candidate
            and sha256(candidate.encode()).hexdigest()
            == reconciliation["files"][path]
            == proposal["attempts"][-1]["sha256"]
        )
        edits[path] = candidate
    for name, data in files.items():
        require(git(source, "show", BASE + ":" + name) == data)
    for name in ("tests/conftest.py", "tests/unit/conftest.py"):
        files[name] = git(source, "show", BASE + ":" + name)
    return files, edits


def stage(root, source, files, edits):
    require(
        not os.environ.get("OZAGIA_STATE_DIR")
        and root.resolve() == root
        and set(edits) == set(TARGETS.values())
    )
    root.mkdir(mode=0o700)
    git(root, "init", "-q", "--template=", "-b", "dev/ozagia-media-boundaries")
    objects = (
        git(source, "rev-parse", "--path-format=absolute", "--git-path", "objects").decode().strip()
    )
    require(Path(objects).is_absolute() and "\n" not in objects)
    (root / ".git/objects/info/alternates").write_text(objects + "\n")
    git(root, "read-tree", "-m", "-u", BASE)
    git(root, "update-ref", "HEAD", BASE, "0" * 40)
    for path, text in edits.items():
        src = txn.read_source(root, path, suffixes=(".py",), max_bytes=262144, error_cls=ValueError)
        txn.check_base(src, sha256(files[path]).hexdigest(), ValueError)
        backup = txn.write_source(root, src, text, error_cls=ValueError)
        require(Path(backup).read_bytes() == files[path])
    git(root, "add", "--", *sorted(edits))
    return inspect_index(root, files, edits, git(root, "write-tree").decode().strip())


def inspect_index(root, files, edits, tree):
    require(len(tree) == 40 and all(c in "0123456789abcdef" for c in tree))
    require(
        root.resolve() == root
        and root.stat().st_mode & 0o777 == 0o700
        and (root / ".git").is_dir()
        and not (root / ".git").is_symlink()
        and git(root, "rev-parse", "HEAD").decode().strip() == BASE
        and git(root, "cat-file", "-t", tree) == b"tree\n"
        and not git(root, "diff", "--cached", "--name-only", tree)
        and git(root, "diff", "--cached", "--name-only").decode().splitlines() == sorted(edits)
        and not git(root, "diff", "--name-only")
    )
    git(root, "diff", "--cached", "--check")
    for name, raw in files.items():
        path = root / name
        expected = edits[name].encode() if name in edits else raw
        require(
            path.resolve() == path
            and path.read_bytes() == git(root, "show", ":" + name) == expected
        )
    patch = git(root, "diff", "--cached", "--binary", "--no-ext-diff", "--no-textconv")
    return dict(
        base=BASE,
        tree=tree,
        patch=sha256(patch).hexdigest(),
        files={k: sha256(v.encode()).hexdigest() for k, v in edits.items()},
        **LIMITS,
    )


def compare(before, after):
    for run in (before, after):
        require(
            type(run["code"]) is int and run["code"] == 0
            and run["failed"] == []
            and sorted(run["collected"]) == sorted(run["passed"])
            and len(set(run["passed"])) == len(run["passed"])
        )
    old, new = set(before["passed"]), set(after["passed"])
    require(len(old) == 139 and old < new and len(new) == 148)
    require(digest(sorted(old)) == BASELINE_IDS and digest(sorted(new - old)) == ADDED_IDS)
    for path, count in zip(TARGETS.values(), (2, 1, 2, 1, 3), strict=True):
        require(sum(x.startswith(path + "::") for x in new - old) == count)
    return dict(
        verified=True, baseline=len(old), passed=len(new), added=sorted(new - old), **LIMITS
    )


def verify(root, files, edits, record):
    require(record["tree"] == REVIEW_TREE)
    require(inspect_index(root, files, edits, record["tree"]) == record)
    packages = (
        Path(sys.prefix)
        / f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages"
    )
    tests = sorted(edits)
    before = suites.run_files(files, tests, packages, root.parent)
    after = suites.run_files(
        {p: git(root, "show", ":" + p) for p in files}, tests, packages, root.parent
    )
    require(inspect_index(root, files, edits, record["tree"]) == record)
    return dict(compare(before, after), tree=record["tree"], patch=record["patch"])


def register(work, stages, member):
    key = stages.get("proposal_reconciliation")
    if work.snapshot not in REVIEWED_SNAPSHOTS or key not in work.results:
        return
    proof = work.results[key]
    refs = [
        proof["links"][task][field] for task in TARGETS for field in ("proposal", "verification")
    ]
    scope = [BASE, digest(Path(__file__).read_text()), digest(Path(suites.__file__).read_text())]

    def inputs():
        return prepare(member, proof, work.results, snapshot=work.snapshot)

    job = work.add(
        PROJECT,
        KIND,
        scope,
        lambda: stage(root, Path(member["root"]), *inputs()),
        heavy=True,
        parents=[key, *refs],
    )
    root = work.state / ("media-review-" + job)
    if job in work.results:
        check = work.add(
            PROJECT,
            CHECK,
            scope,
            lambda: verify(root, *inputs(), work.results[job]),
            heavy=True,
            parents=[job, key],
        )
        if check in work.results:
            require(work.results[check]["verified"] is True)
            stages["media_change"] = dict(index=job, verification=check, **LIMITS)


def check_combined(result, index):
    require(index['tree'] == REVIEW_TREE and digest(result['added']) == ADDED_IDS)
    expected = dict(verified=True, baseline=139, passed=148, added=result['added'],
                    tree=index['tree'], patch=index['patch'], **LIMITS)
    require(digest(result) == digest(expected))


def audit(state, graph, impl, queue, read):
    link = queue.get("media_change")
    require(link == impl.get("media_change"))
    if graph["snapshot_digest"] not in REVIEWED_SNAPSHOTS:
        require(link is None)
        return
    require(isinstance(link, dict))
    job, check = link["index"], link["verification"]
    require(link == dict(index=job, verification=check, **LIMITS))
    key = impl["proposal_reconciliation"]
    proof = read(key, "proposal-reconciliation-v1")
    staged = read(job, KIND)
    tested = read(check, CHECK)
    require(tested["scope"]["parents"] == {job: staged["digest"], key: proof["digest"]})
    expected = {key: proof["digest"]}
    results = {}
    for task in TARGETS:
        refs = proof["result"]["links"][task]
        kinds = {
            "Phase2": ("media-minimum-test-v1", "media-counterexamples-v1"),
            "Phase8": ("endpoint-repair-v1", "endpoint-verifier-v1"),
        }.get(task.split(":")[-1], ("numeric-repair-v1", "numeric-verifier-v1"))
        for field, kind in zip(("proposal", "verification"), kinds, strict=True):
            ref = refs[field]
            require(impl["requirements"][task][field] == ref)
            record = read(ref, kind)
            expected[ref] = record["digest"]
            results[ref] = record["result"]
        require(record["scope"]["parents"][refs["proposal"]] == expected[refs["proposal"]])
    require(staged["scope"]["parents"] == expected)
    (member,) = [m for m in graph["members"] if m["id"] == PROJECT]
    files, edits = prepare(member, proof["result"], results, snapshot=graph["snapshot_digest"])
    index = inspect_index(state / ("media-review-" + job), files, edits, staged["result"]["tree"])
    require(digest(index) == digest(staged["result"]))
    check_combined(tested["result"], index)
