"""Cross-process lost-reply exercise for a pinned disposable reference store."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

from ozagia.core.plan_evidence import SQLITE, project_files
from ozagia.core.work_generation import digest

TASK = "ozmaos:ozmads:D4"
SOURCE, VECTOR = SQLITE[0], SQLITE[2]
WORKER = """import sys,os,json
sys.path.insert(0,'/work/providers')
from sqlite_reference import SqliteItemStore,Conflict
v=json.load(open('/work/docs/test-vectors/storage-provider-v1.json'))
owner,item=v['scope']['owner'],v['scope']['item']
def write(store,key):
    op=v[key]
    return store.put(owner,item,op['request_id'],op['expected_revision'],bytes.fromhex(op['payload_hex']))
with SqliteItemStore('/tmp/db') as store:
    if sys.argv[1]=='commit':
        write(store,'put')
        os._exit(73)
    replay=write(store,'replay')
    try: write(store,'stale_put')
    except Conflict as exc: conflict=exc.current_revision
    else: raise RuntimeError('stale write succeeded')
    second=store.put(owner,item,'next',replay.revision,b'next')
    first=store.get(owner,item,replay.revision)
    head=store.get(owner,item)
    print(json.dumps(dict(replayed=replay.replayed,revision=replay.revision,conflict=conflict,
        next=second.revision,pinned=first[1].hex(),head=head[1].hex())))"""

READER = """import sqlite3,json
db=sqlite3.connect('file:/tmp/db?mode=ro',uri=True)
def rows(query): return db.execute(query).fetchall()
print(json.dumps(dict(revisions=rows('SELECT owner,item,revision,hex(payload),digest FROM revisions ORDER BY revision'),
    heads=rows('SELECT owner,item,revision FROM heads'),
    receipts=rows('SELECT owner,item,request_id,expected_revision,result_revision,digest,payload_bytes FROM receipts ORDER BY result_revision'),
    integrity=rows('PRAGMA integrity_check'))))"""

INVOKE = """import subprocess,sys,json
def invoke(code,mode,expected=0):
    p=subprocess.run([sys.executable,'-IB','-c',code,mode],stdout=subprocess.PIPE,timeout=5)
    if p.returncode!=expected or (expected and p.stdout): raise ValueError('unexpected child result')
    return p.returncode if expected else json.loads(p.stdout)
"""
DRIVER = (
    INVOKE
    + """lost=invoke(sys.argv[1],'commit',73)
before=invoke(sys.argv[2],'before')
retry=invoke(sys.argv[1],'retry')
after=invoke(sys.argv[2],'after')
print(json.dumps(dict(lost=lost,before=before,retry=retry,after=after)))"""
)


PRECOMMIT = """import sys,os,json
sys.path.insert(0,'/work/providers')
from sqlite_reference import SqliteItemStore
mode=sys.argv[1]
with SqliteItemStore('/tmp/db') as store:
    if mode in ('insert','commit'):
        store.put('vector-owner','vector-note','vector-put-1',0,b'alpha')
        seen=[]
        def trace(sql):
            if sql.startswith('INSERT INTO revisions'):
                if mode=='insert': os._exit(74)
                seen.append('revision')
            if sql.startswith('INSERT INTO heads'): seen.append('head')
            if sql.startswith('INSERT INTO receipts'): seen.append('receipt')
            if sql=='COMMIT' and mode=='commit' and seen==['revision','head','receipt']:
                os._exit(75)
        store.db.set_trace_callback(trace)
    result=store.put('vector-owner','vector-note','next',1,b'next')
    print(json.dumps(dict(replayed=result.replayed,revision=result.revision)))"""


def precommit_driver(cut):
    exit_code = {"insert": 74, "commit": 75}[cut]
    return (
        INVOKE
        + f"""cut=invoke(sys.argv[1],{cut!r},{exit_code})
before=invoke(sys.argv[2],'before')
retry=invoke(sys.argv[1],'retry')
replay=invoke(sys.argv[1],'replay')
after=invoke(sys.argv[2],'after')
print(json.dumps(dict(cut=cut,before=before,retry=retry,replay=replay,after=after)))"""
    )


def exercise(member, git, state, *, cut=None):
    files = project_files(member, [SOURCE, VECTOR], git)
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        for name, data in files.items():
            path = Path(tmp) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        raw = subprocess.check_output(
            [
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
                "--tmpfs",
                "/tmp",
                "--ro-bind",
                tmp,
                "/work",
                "--chdir",
                "/work",
                "--clearenv",
                "/usr/bin/python3",
                "-IB",
                "-c",
                DRIVER if cut is None else precommit_driver(cut),
                WORKER if cut is None else PRECOMMIT,
                READER,
            ],
            timeout=25,
        )
    return dict(
        task=TASK,
        revision=member["revision"],
        inputs={p: sha256(b).hexdigest() for p, b in files.items()},
        evidence=json.loads(raw),
        approval=None,
        dispatch_authorized=False,
    )


def expected():
    owner, item = "vector-owner", "vector-note"

    def snapshot(count):
        revisions = []
        receipts = []
        for i, (key, data) in enumerate([("vector-put-1", b"alpha"), ("next", b"next")][:count], 1):
            checksum = sha256(data).hexdigest()
            revisions.append([owner, item, i, data.hex().upper(), checksum])
            receipts.append([owner, item, key, i - 1, i, checksum, len(data)])
        return dict(
            revisions=revisions, receipts=receipts, heads=[[owner, item, count]], integrity=[["ok"]]
        )

    return dict(
        lost=73,
        before=snapshot(1),
        after=snapshot(2),
        retry=dict(
            replayed=True, revision=1, conflict=1, next=2, pinned=b"alpha".hex(), head=b"next".hex()
        ),
    )


def expected_cut(cut):
    original = expected()
    return dict(
        cut={"insert": 74, "commit": 75}[cut],
        before=original["before"],
        after=original["after"],
        retry=dict(replayed=False, revision=2),
        replay=dict(replayed=True, revision=2),
    )


def verify(member, git, record, baseline, *, cut=None):
    files = project_files(member, [SOURCE, VECTOR], git)
    pins = {k: sha256(v).hexdigest() for k, v in files.items()}
    if (
        record["task"] != TASK
        or record["revision"] != member["revision"]
        or record["inputs"] != pins
        or baseline["revision"] != member["revision"]
        or baseline["baseline"] != {"passed": 6}
        or any(baseline["digests"][p] != value for p, value in pins.items())
        or record["approval"] is not None
        or record["dispatch_authorized"] is not False
    ):
        raise ValueError("unbound recovery evidence")
    ok = digest(record["evidence"]) == digest(expected() if cut is None else expected_cut(cut))
    if cut is not None:
        return dict(
            verified=ok,
            cut=cut,
            scope="SQLite item store only",
            bridge_qualified=False,
            approval=None,
            acceptance=None,
            dispatch_authorized=False,
        )
    return dict(
        verified=ok,
        scope="SQLite item store only",
        bridge_qualified=False,
        outstanding=["ODS reader and CAS", "Rust interoperability", "pre-commit failure cuts"],
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )


def register(work, member, git, job, stages):
    row = stages["requirements"].get(TASK)
    base = job.get("observation")
    if not row or row.get("stage") != "adapter_required" or base not in work.results:
        return
    scope = [TASK, member["revision"], digest([WORKER, READER, DRIVER])]
    key = work.add(
        "ozmaos",
        "sqlite-reopen-v1",
        scope,
        lambda: exercise(member, git, work.state),
        heavy=True,
        parents=[base, row["check"], job["criteria"]],
    )
    row.update(observation=key, stage="recovery_" + work.records[key]["status"])
    if key not in work.results:
        return
    check = work.add(
        "ozmaos",
        "sqlite-reopen-check-v1",
        [scope, expected()],
        lambda: verify(member, git, work.results[key], work.results[base]),
        parents=[key, base],
    )
    row.update(verification=check, stage="verification_" + work.records[check]["status"])
    if check in work.results:
        result = work.results[check]
        row.update(
            stage="evidence_review" if result["verified"] else "verification_failed",
            outstanding=result["outstanding"],
            bridge_qualified=False,
        )
        if result["verified"]:
            register_cuts(work, member, git, row, base, check)


def register_cuts(work, member, git, row, base, check):
    cuts = {}
    for cut in ("insert", "commit"):
        scope = [TASK, member["revision"], cut, digest([PRECOMMIT, READER, precommit_driver(cut)])]
        key = work.add(
            "ozmaos",
            "sqlite-cut-v1",
            scope,
            lambda c=cut: exercise(member, git, work.state, cut=c),
            heavy=True,
            parents=[base, check],
        )
        entry = cuts[cut] = dict(observation=key, status=work.records[key]["status"])
        if key not in work.results:
            continue
        review = work.add(
            "ozmaos",
            "sqlite-cut-check-v1",
            [scope, expected_cut(cut)],
            lambda c=cut, k=key: verify(member, git, work.results[k], work.results[base], cut=c),
            parents=[key, base],
        )
        entry.update(verification=review, status=work.records[review]["status"])
        if review in work.results:
            entry["status"] = (
                "verified" if work.results[review]["verified"] is True else "verification_failed"
            )
    row["sqlite_cuts"] = cuts
    statuses = {entry["status"] for entry in cuts.values()}
    if statuses == {"verified"}:
        from ozagia.core import rust_storage_review

        row["outstanding"] = ["ODS reader and CAS", "Rust interoperability", "bridge failure cuts"]
        rust_storage_review.register(
            work, member, git, row, base, [v["verification"] for v in cuts.values()]
        )
    else:
        row["stage"] = next(
            s for s in ("verification_failed", "interrupted", "blocked", "pending") if s in statuses
        )
