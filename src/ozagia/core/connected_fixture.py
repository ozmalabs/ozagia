"""Schedule the historical G07/G09 fixture; never admit either portfolio task."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

from ozagia.core.bootstrap_review import read_record
from ozagia.core.work_generation import digest

SNAP = "3eb5cd8c7d2353f6616b7cf831496b4b0b2ade84f44c01198a3c7efed22ddfb1"
GRAPH = "aeeb3c8b6f388fa63a784dee3480c050469a04803c33cc6012dab3ad9a8ab2e7"
QUEUE = "fb6a5769dc88d44f8dbf9900965842d5bfe2f37328ceb06a70db888e6415e5de"
# Reviewed receipt-only refresh. The disposable journal still uses v74 exclusively.
REFRESH = "969625aa59ceaa5d96a290ace73caa0496a9a743c78b266db2dea887de2ee711"
V76 = "e81e53e171089675cbd3cd95220cc6c25b8565173fc596ffc08471331fd1757f"
V77 = 'c520ac1001970fbdafe92acc02f46c20b0166407017cb710c2271b8df7b44083'
V78 = '65b307d959fc0392db9c644e9b1a13a0c0fc0ec5072ba821b1816934d47c6604'
V79 = 'd532a84c07245413c5defe5184cf205081e5b4f0f6be6b6a1b58108f66e0c31a'
V80 = '9f30a795f897aaf2bc84e188ef7670b4bd70bff00c2b7cf95f7784c393a8fd12'
V81 = '39a417f7abfd93b0a2f8706e87d33be733415bdc592aa9e55c59e728169ec642'
V82 = '9de983880dca8c026d79a2f90de16150fd7394eaa428c2507f22f838b4a2ab6e'
HANDOVER = frozenset({V76, V77, V78, V79, V80, V81, V82})
TRACKING_VERSIONS = {78: V78, 79: V79, 80: V80, 81: V81, 82: V82}
TRACKING_SNAPSHOTS = frozenset(TRACKING_VERSIONS.values())
DELIVERY_SNAPSHOTS = frozenset({V76, V78, V79, V80, V81, V82})
BINDINGS = {
    V82: ('c506a4ae5d2b4d03390085a7ce18157b42fd85d96102401ea226436ed7ee7a0b',
          '70fa1edc636a8689bf17da1a9620f6197a69389432adf3fa41be99d875318d19'),
    V81: ('b265579d1b1abd5dece39a2a33b74af0d9b56d7d1afc058b2f684d10f18119cd',
          'f0b3d9e714d5a3ad02bd08df637b68a7f87fedfca3dd40c748d4f52bd2512aec'),
    V80: ('2aec040f04f7b5a1adfcba80b7f71eef5eb650f5e7df6951e9d0d58c7441d496',
          '5b6b3d46105bb777acf8ff5d0923a98dfaca9219e1898a7570af05e63cecf874'),
    V79: ('fe3a3ff682b83785feafe454dc21fdd8ca8166b04c44a5606298d0fd375a30fd',
          'b80842071db15157c27e7d50b69025f1f1eeb0d42831ef30a19141e5b5337220'),
    V78: ('c9daa80a7e324d0df71ea22047db08b2a716a365757f70ac1fe2e29e299b6793',
          'f21a4e727c758f2bbac596264df34e2f1239677e4c56747d626658b2579af6ec'),
    V77: ('436438809a8f72b27f0945cfc7d85c536a39eee808e5e470af80b905f8cc90b2',
          '21ac090472abae31421d8da51ee111b9c3b4e17c1f0216717616a28a1ecd6e2e'),
    V76: (
        "7c37a79fe2643cc725fff0065958c149405222921fe2f707458cf27756a5385f",
        "a85d7509ee15eaf66288ef156944c2c87260d78acee114d0e3bd4c97cd722d12",
    ),
    SNAP: (GRAPH, QUEUE),
    REFRESH: (
        "4a75ee5279c06d715bff85480d4d9e18eb4373f6e4c93a6a43d90786a17cf373",
        "00bfd2f93f80dc172e7f6d69c8db380a82752c031c4f9a64b7b058cebbe7e573",
    ),
}
PRODUCT = "7bea854a27c326a79bb081818f02edbbf3682c9cf19d5424b0b88f14398d6a1c"
RUBRIC = "fdedf7efbb580fc2db7426affe2755d1c12924caa5d3202d2a790fa80cb8a1c6"
SDK = "05ebf951180f7b2a18e675c0b0fb3ca76ee49441"
TASK = "ozma-sdk:meta:G07"
LABEL = "historical fixture only"


def require(ok):
    if not ok:
        raise ValueError("unbound connected fixture")


def file_hash(path):
    require(path.is_file() and not path.is_symlink())
    return sha256(path.read_bytes()).hexdigest()


def inspect(root):
    product = root / "consumer.json"
    journal = root / "g07-fixture.jsonl"
    require(file_hash(product) == PRODUCT and journal.stat().st_size < 65536)
    checksum = file_hash(journal)
    rows = [json.loads(line) for line in journal.read_bytes().splitlines()]
    require(len(rows) == 6)
    head = None
    for i, row in enumerate(rows, 1):
        expected = row.pop("hash")
        require(row["seq"] == i and row["prev_hash"] == head and digest(row) == expected)
        head = expected
    claim, decision, start, finish, verdict, commit = [r["event"] for r in rows]
    require(
        claim["kind"] == "qualified_claim"
        and claim["address"]
        == dict(
            portfolio_id="offline-fixture", project_id="ozma-sdk", plan_id="meta", task_id="G07"
        )
        and claim["source_revisions"]["ozma-sdk"] == SDK
        and claim["snapshot_digest"] == SNAP
    )
    for event, kind in zip(
        (decision, start, finish, verdict), ("decision", "start", "finish", "verdict"), strict=True
    ):
        evidence = event["evidence"]
        require(
            event["kind"] == "route_outcome_evidence"
            and event["task"] == claim["task"]
            and evidence["kind"] == kind
            and evidence["scope"] == GRAPH
            and evidence["task_revision"] == SNAP
            and digest(evidence) == event["receipt"]
        )
    trace = decision["evidence"]["data"]["route"]["trace"]
    require(
        trace["real_admission"] == "InvalidApprovalReference"
        and trace["real_dependent"] == "blocked"
        and trace["G06_at_import"] == "verified_done"
        and trace["fixture_prerequisites"] == ["G06", "G07"]
    )
    result = verdict["evidence"]["data"]
    require(
        finish["evidence"]["acknowledgement"] == "lost"
        and finish["evidence"]["data"]["workspace"] == PRODUCT
        and result["workspace"] == PRODUCT
        and result["rubric"] == RUBRIC
        and result["result"] == "accepted"
        and result["dimensions"]["fixture"] is True
        and commit["kind"] == "commit"
        and commit["task"] == claim["task"]
        and commit["receipt"] == verdict["receipt"]
    )
    return dict(
        head=head,
        journal=checksum,
        receipt=commit["receipt"],
        runner=claim["receipt"],
        vector=PRODUCT,
        scope=LABEL,
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def environment(root, target):
    return dict(
        PATH=os.environ["PATH"],
        HOME=str(root.parent),
        TMPDIR=str(root.parent),
        CARGO_HOME=os.environ.get("CARGO_HOME", str(Path.home() / ".cargo")),
        RUSTUP_HOME=os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup")),
        CARGO_TARGET_DIR=str(target),
        CARGO_BUILD_JOBS="1",
        CARGO_NET_OFFLINE="true",
        G07_BRIDGE=str(target / "debug/examples/g07_fixture"),
        LANG="C.UTF-8",
    )


def client(root, runtime, target, action, *args, code=0, refusal="changed effect"):
    # Only the private fixture directory is mounted at the namespace's /tmp.
    require(root.resolve() == root and root.stat().st_mode & 0o777 == 0o700)
    cmd = [
        "/usr/bin/unshare",
        "-Ur",
        "-m",
        "-n",
        "--propagation",
        "private",
        "/bin/sh",
        "-ec",
        '/usr/bin/mount --bind "$1" /tmp\nshift\ncd /tmp\nexport TMPDIR=/tmp HOME=/tmp\nexec "$@"',
        "fixture",
        root,
        runtime / ".venv/bin/python",
        "-IB",
        runtime / "tests/g07_lifecycle.py",
        action,
        *args,
    ]
    proc = subprocess.run(cmd, env=environment(root, target), capture_output=True, timeout=55)
    require(proc.returncode == code)
    if not code:
        return json.loads(proc.stdout)
    if code == 1:
        require(
            not proc.stdout and proc.stderr.rstrip().endswith(("ValueError: " + refusal).encode())
        )


def historical_input(portfolio, snapshot):
    require(snapshot in BINDINGS)
    require(
        tuple(file_hash(portfolio / name) for name in ("graph.json", "queue.json"))
        == BINDINGS[snapshot]
    )
    return portfolio if snapshot == SNAP else portfolio.parent / "portfolio-v74"


def produce(root, runtime, target, portfolio):
    require(
        file_hash(portfolio / "graph.json") == GRAPH
        and file_hash(portfolio / "queue.json") == QUEUE
    )
    root.mkdir(mode=0o700)
    subprocess.run(
        [
            "cargo",
            "build",
            "--locked",
            "--offline",
            "--manifest-path",
            "rust/noncore/project-task-journal/Cargo.toml",
            "--example",
            "g07_fixture",
        ],
        cwd=runtime,
        env=environment(root, target),
        check=True,
        timeout=120,
    )
    client(root, runtime, target, "begin", portfolio, code=73)
    before = (root / "consumer.json").stat()
    pending = client(root, runtime, target, "read")
    require(pending["cursor"] == 3 and pending["status"] == "uncertain" and pending["ready"] == [])
    done = client(root, runtime, target, "resume")
    record = inspect(root)
    require(
        done["cursor"] == 6
        and done["head"] == record["head"]
        and done["ready"] == ["G09"]
        and done["owner_acceptance"] is None
        and done["integrated"] is False
        and done["dispatch_authorized"] is False
    )
    require(client(root, runtime, target, "resume") == done and inspect(root) == record)
    after = (root / "consumer.json").stat()
    require((before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns))
    return record


def consume(work, key, runtime, target):
    row = read_record(work.folder, key, work.snapshot)
    root = work.state / ("connected-" + key)
    require(
        row["scope"]["kind"] == "connected-producer-v1"
        and row["result"] == work.results[key] == inspect(root)
    )
    projection = client(root, runtime, target, "consume")
    result = projection["consumer"]
    expected = consumer_result(key, row['result'])
    require(projection['head'] == row['result']['head'] and digest(inspect(root)) == row['digest']
            and digest(result) == digest(expected['projection']))
    return expected


def consumer_result(key, proof):
    result = dict(task='G09', scope=LABEL, revision=SDK, vector=PRODUCT, check=RUBRIC,
                  receipt=proof['receipt'], invariant='missing owner attestations stay unknown',
                  fixture_result='passed', owner_evidence='unobservable', real_dependent='blocked',
                  dispatch_authorized=False, acceptance=None, live_handover=False)
    return dict(
        verified=True,
        producer=key,
        projection=result,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


ORIGINAL = sha256(b"{}\n").hexdigest()


def only_backup(root, expected):
    folder = root / ".ozagia/edits/backups"
    require(folder.resolve() == folder and folder.is_dir())
    files = list(folder.iterdir())
    require(
        len(files) == 1
        and files[0].name.endswith("_consumer.json")
        and file_hash(files[0]) == expected
    )
    return files[0]


def restored(root, proof):
    require(root.resolve() == root and root.stat().st_mode & 0o777 == 0o700)
    require(
        file_hash(root / "g07-fixture.jsonl") == proof["journal"]
        and file_hash(root / "fixture-original.bin") == ORIGINAL
        and file_hash(root / "consumer.json") == ORIGINAL
    )
    only_backup(root, PRODUCT)
    return dict(
        verified=True,
        original=ORIGINAL,
        restored=ORIGINAL,
        prior=PRODUCT,
        journal=proof["journal"],
        stale_consumption="refused",
        scope=LABEL,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def rollback(work, key, check, runtime, target):
    source = work.state / ("connected-" + key)
    proof = inspect(source)
    require(
        work.results[key] == proof
        and work.results[check]["producer"] == key
        and work.results[check]["verified"] is True
    )
    original = only_backup(source, ORIGINAL)
    root = work.state / ("rollback-" + check)
    root.mkdir(mode=0o700)
    for name, path in [
        ("consumer.json", source / "consumer.json"),
        ("g07-fixture.jsonl", source / "g07-fixture.jsonl"),
        ("fixture-original.bin", original),
    ]:
        with os.fdopen(
            os.open(root / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
        ) as out:
            out.write(path.read_bytes())
            out.flush()
            os.fsync(out.fileno())
    require(inspect(root) == proof)
    client(root, runtime, target, "restore-copy", code=74)
    product = (root / "consumer.json").stat()
    for action in ("consume", "resume"):
        client(root, runtime, target, action, code=1)
    current = (root / "consumer.json").stat()
    require((product.st_ino, product.st_mtime_ns) == (current.st_ino, current.st_mtime_ns))
    require(inspect(source) == proof)
    return restored(root, proof)


def inspect_controls(source, root):
    require(root.resolve() == root and file_hash(root / "consumer.json") == PRODUCT)
    journal = root / "g07-fixture.jsonl"
    require(journal.is_file() and not journal.is_symlink() and journal.stat().st_size < 65536)
    raw = journal.read_bytes()
    original = (source / "g07-fixture.jsonl").read_bytes().splitlines(keepends=True)
    require(len(original) == 6 and raw.startswith(b"".join(original[:3])))
    require(root.stat().st_mode & 0o777 == 0o700 and journal.stat().st_mode & 0o777 == 0o600)
    rows = [json.loads(line) for line in raw.splitlines()]
    require(len(rows) == 9)
    head = None
    for i, row in enumerate(rows, 1):
        expected = row.pop("hash")
        require(row["seq"] == i and row["prev_hash"] == head and digest(row) == expected)
        head = expected
    events = [r["event"] for r in rows]
    claim = events[0]
    actions = ["pause", "steer", "resume", "revoke"]
    for epoch, (action, event) in enumerate(zip(actions, events[3:6] + events[8:], strict=True), 1):
        op = {"steer": "verify-only", "resume": "continue"}.get(action, action)
        require(
            event["kind"] == "coordinator_control"
            and event["approval_ref"] == f"fixture:{op}"
            and event["receipt"] == event["idempotency"] == f"control:{op}"
            and event["action"] == action
            and event["expected_epoch"] == epoch - 1
            and event["epoch"] == epoch
            and event["expected_revision"] == 0
            and event["snapshot_digest"] == SNAP
            and event["task"] == claim["task"]
            and event["address"] == claim["address"]
            and event["source_revisions"] == claim["source_revisions"]
            and event["directive"] == ("verify-only" if action == "steer" else None)
        )
    for index, (kind, event) in enumerate(zip(("finish", "verdict"), events[6:8], strict=True), 3):
        prior = json.loads(original[index])["event"]
        expected = dict(prior["evidence"], recorded_at=index + 4)
        require(event == dict(prior, evidence=expected, receipt=digest(expected)))
        ev = event["evidence"]
        require(
            event["kind"] == "route_outcome_evidence"
            and event["task"] == claim["task"]
            and ev["kind"] == kind
            and ev["data"]["workspace"] == PRODUCT
            and ev["task_revision"] == SNAP
            and digest(ev) == event["receipt"]
        )
    verdict = events[7]["evidence"]["data"]
    require(
        verdict["result"] == "accepted"
        and verdict["rubric"] == RUBRIC
        and verdict["dimensions"]["fixture"] is True
    )
    return dict(
        verified=True,
        actions=actions,
        head=head,
        revision=0,
        commit=None,
        ready=[],
        scope=LABEL,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def controls(work, key, runtime, target):
    source = work.state / ("connected-" + key)
    require(inspect(source) == work.results[key])
    root = work.state / ("steer-" + key)
    root.mkdir(mode=0o700)
    for name in ("consumer.json", "g07-fixture.jsonl"):
        raw = (source / name).read_bytes()
        if name.endswith(".jsonl"):
            raw = b"".join(raw.splitlines(keepends=True)[:3])
        with os.fdopen(
            os.open(root / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
        ) as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
    before = (root / "consumer.json").stat()

    def run(action, refusal=None):
        return client(root, runtime, target, action, code=1 if refusal else 0, refusal=refusal)

    paused = run("pause")
    run("resume", "paused")
    require(run("read")["head"] == paused["head"])
    run("verify-only")
    run("consume", "paused")
    run("continue")
    verified = run("resume")
    require(
        verified["verified_fixture"] is True
        and verified["commit"] is None
        and verified["ready"] == []
        and verified["revision"] == 0
        and verified == run("replay") == run("resume")
    )
    run("consume", "dependent blocked")
    require(run("revoke")["cancelled"] is True)
    run("resume", "revoked")
    after = (root / "consumer.json").stat()
    require(
        (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)
        and inspect(source) == work.results[key]
    )
    return inspect_controls(source, root)


def audit_link(state, snapshot, impl, queue, read, bootstrap=None):
    link = queue.get("connected_fixture")
    require(digest(link) == digest(impl.get("connected_fixture")))
    if snapshot not in BINDINGS:
        require(link is None)
        return
    require(isinstance(link, dict) and set(link) == {'scope', 'producer', 'consumer', 'controls', 'rollback'}
            and link['scope'] == LABEL)
    key = link["producer"]
    producer = read(key, "connected-producer-v1")
    review = queue["candidate_review"]["verification"]
    if bootstrap is None:
        from ozagia.core.renewal_review import _read, _unique
        bootstrap = json.loads(_read(state, 'bootstrap.json'), object_pairs_hook=_unique)
    require(bootstrap['snapshot'] == snapshot and bootstrap['pins'] == queue['pins'])
    scope = [queue['pins'], GRAPH, QUEUE, PRODUCT, RUBRIC, list(BINDINGS[snapshot])]
    task = impl['requirements'][TASK]
    require(task['stage'] == 'review_required')
    refs = [(bootstrap['checks'][n]['record'], 'bootstrap-' + n)
            for n in ('journal', 'admission', 'recovery', 'coordination')]
    refs.extend([(task['check'], 'requirement-check-v1'), (task['proposal'], 'implementation-v1'),
                 (task['verification'], 'independent-check-v1'), (review, 'candidate-edge-check-v1')])
    parents = {k: read(k, kind)['digest'] for k, kind in refs}
    require(len(parents) == len(refs))
    consumer = read(link["consumer"], "connected-consumer-v1")
    proof = inspect(state / ("connected-" + key))
    control = read(link["controls"], "connected-controls-v1")
    only_backup(state / ("connected-" + key), ORIGINAL)
    drill = read(link["rollback"], "connected-rollback-v1")
    def check(label, row, inputs, sources, expected):
        kind = 'connected-' + label + '-v1'
        expected_scope = dict(project='ozagia-bootstrap', kind=kind, snapshot=snapshot,
                              inputs=digest(inputs), parents=sources)
        require(digest(row['scope']) == digest(expected_scope) == link[label]
                and digest(row['result']) == row['digest'] == digest(expected))

    check('producer', producer, scope, parents, proof)
    source = {key: digest(proof)}
    check('consumer', consumer, scope, source, consumer_result(key, proof))
    check('controls', control, scope, source,
          inspect_controls(state / ('connected-' + key), state / ('steer-' + key)))
    check('rollback', drill, [scope, ORIGINAL], {**source, link['consumer']: consumer['digest']},
          restored(state / ('rollback-' + link['consumer']), proof))


def register(work, impl, checks, pins, runtime, target, portfolio):
    if work.snapshot not in BINDINGS:
        return
    task = impl["requirements"].get(TASK, {})
    review = impl.get("candidate_review", {}).get("verification")
    if review not in work.results:
        return
    evidence = work.results[review]
    require(
        evidence["verified"] is True
        and evidence["snapshot"] == work.snapshot
        and evidence["candidates"][TASK]
        == dict(prerequisites=["ozma-sdk:meta:G03"], revision=SDK, mode="review_only")
        and evidence["dependents"]["ozma-sdk:meta:G09"]
        == dict(candidates=[TASK], other_blockers=[], verified_at_import=["ozma-sdk:meta:G06"])
    )
    parents = [checks[name] for name in ("journal", "admission", "recovery", "coordination")]
    parents.extend(task.get(field) for field in ("check", "proposal", "verification"))
    if not all(key in work.results for key in parents):
        return
    require(
        all(work.results[key]["verified"] is True for key in parents[:4] + parents[-1:])
        and work.results[parents[4]]["task"] == TASK
        and task["stage"] == "review_required"
    )
    scope = [pins, GRAPH, QUEUE, PRODUCT, RUBRIC, list(BINDINGS[work.snapshot])]
    key = work.add(
        "ozagia-bootstrap",
        "connected-producer-v1",
        scope,
        lambda: produce(
            work.state / ("connected-" + key),
            runtime,
            target,
            historical_input(portfolio, work.snapshot),
        ),
        heavy=True,
        parents=[*parents, review],
    )
    if key not in work.results:
        return
    check = work.add(
        "ozagia-bootstrap",
        "connected-consumer-v1",
        scope,
        lambda: consume(work, key, runtime, target),
        heavy=True,
        parents=[key],
    )
    if check in work.results:
        require(work.results[check]["verified"] is True)
        drill = work.add(
            "ozagia-bootstrap",
            "connected-rollback-v1",
            [scope, ORIGINAL],
            lambda: rollback(work, key, check, runtime, target),
            heavy=True,
            parents=[key, check],
        )
        control = work.add(
            "ozagia-bootstrap",
            "connected-controls-v1",
            scope,
            lambda: controls(work, key, runtime, target),
            heavy=True,
            parents=[key],
        )
        if drill in work.results and control in work.results:
            require(
                work.results[drill]["verified"] is True
                and work.results[control]["verified"] is True
            )
            return dict(producer=key, consumer=check, rollback=drill, controls=control, scope=LABEL)
