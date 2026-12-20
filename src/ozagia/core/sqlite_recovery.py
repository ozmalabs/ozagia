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

DRIVER = """import subprocess,sys,json
def invoke(code,mode,expected=0):
    p=subprocess.run([sys.executable,'-IB','-c',code,mode],stdout=subprocess.PIPE,timeout=5)
    if p.returncode!=expected or (expected and p.stdout): raise ValueError('unexpected child result')
    return p.returncode if expected else json.loads(p.stdout)
lost=invoke(sys.argv[1],'commit',73)
before=invoke(sys.argv[2],'before')
retry=invoke(sys.argv[1],'retry')
after=invoke(sys.argv[2],'after')
print(json.dumps(dict(lost=lost,before=before,retry=retry,after=after)))"""


def exercise(member, git, state):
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
                DRIVER,
                WORKER,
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


def verify(member, git, record, baseline):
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
    ok = digest(record["evidence"]) == digest(expected())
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
