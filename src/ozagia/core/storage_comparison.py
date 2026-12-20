"""Offline D6 reference comparison, with no inference of deployment capabilities."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess

from ozagia.core.qualification_review import PREFIX
from ozagia.core.work_generation import digest

TASK = PREFIX + "D6"
ENVIRONMENT = dict(
    sqlite="3.45.1",
    python="3.12.3",
    gdbm="fd4cfafba8307a1dabd0543400d94c875e08e7d2a4b795620ae86c6f041c7d28",
)
RUNNER = """import dbm.gnu as kv, sqlite3, json, sys, _gdbm
from hashlib import sha256
from pathlib import Path
items=[(b'a',b'\\x00k',None),(b'b',b'\\x00k',b'other'),(b'a',b'\\xff',b''),(b'a',b'k',b'alpha')]
def key(part,item): return len(part).to_bytes(2,'big')+part+item
def encode(value): return b'N' if value is None else b'B'+value
def show(value): return 'null' if value is None else 'bytes:'+value.hex()
sql=sqlite3.connect('/tmp/data.sqlite')
sql.execute('CREATE TABLE sample(p BLOB,k BLOB,v BLOB,rev INTEGER,PRIMARY KEY(p,k))')
with sql,kv.open('/tmp/data.gdbm','n') as db:
    for p,k,v in items:
        sql.execute('INSERT INTO sample VALUES(?,?,?,1)',(p,k,v))
        db[key(p,k)]=encode(v)
sql.close()
sql=sqlite3.connect('/tmp/data.sqlite')
def scan():
    left=[];right=[]
    with kv.open('/tmp/data.gdbm','r') as db:
        for p,k,_ in items+[(b'a',b'absent',None),(b'b',b'k',None)]:
            row=sql.execute('SELECT v FROM sample WHERE p=? AND k=?',(p,k)).fetchone()
            left.append('missing' if row is None else show(row[0]))
            value=db.get(key(p,k))
            right.append('missing' if value is None else 'null' if value==b'N' else 'bytes:'+value[1:].hex())
    return dict(sql=left,kv=right)
before=scan()
with sql:
    def update(expected,payload):
        return sql.execute('UPDATE sample SET v=?,rev=rev+1 WHERE p=? AND k=? AND rev=?',
                           (payload,b'a',b'k',expected)).rowcount
    applied=update(1,b'beta')
    stale=update(1,b'stale')
sql.close()
sql=sqlite3.connect('file:/tmp/data.sqlite?mode=ro',uri=True)
after=scan()
revision=sql.execute('SELECT rev FROM sample WHERE p=? AND k=?',(b'a',b'k')).fetchone()[0]
sql.close()
print(json.dumps(dict(before=before,after=after,applied=applied,stale=stale,revision=revision,
    sqlite=sqlite3.sqlite_version,python=sys.version.split()[0],gdbm=sha256(Path(_gdbm.__file__).read_bytes()).hexdigest())))"""


def observe():
    raw = subprocess.check_output(
        [
            "/usr/bin/bwrap",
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
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--tmpfs",
            "/tmp",
            "--chdir",
            "/tmp",
            "--clearenv",
            "/usr/bin/python3",
            "-IB",
            "-c",
            RUNNER,
        ],
        timeout=15,
    )
    return dict(
        task=TASK,
        runner=sha256(RUNNER.encode()).hexdigest(),
        result=json.loads(raw),
        scope="disposable SQLite and GNU dbm only",
        approval=None,
        dispatch_authorized=False,
    )


def verify(record):
    if (
        record["task"] != TASK
        or record["runner"] != sha256(RUNNER.encode()).hexdigest()
        or record["scope"] != "disposable SQLite and GNU dbm only"
        or record["approval"] is not None
        or record["dispatch_authorized"] is not False
    ):
        raise ValueError("unbound storage observation")
    initial = ["null", "bytes:6f74686572", "bytes:", "bytes:616c706861", "missing", "missing"]
    changed = initial.copy()
    changed[3] = "bytes:62657461"
    expected = dict(
        before=dict(sql=initial, kv=initial),
        after=dict(sql=changed, kv=initial),
        applied=1,
        stale=0,
        revision=2,
    )
    data = record["result"]
    if digest(data) != digest(dict(expected, **ENVIRONMENT)):
        raise ValueError("unexpected reference behavior")
    return dict(
        verified=True,
        read_pairs=6,
        sql_stale_rejected=True,
        kv_native_cas="unassessed",
        receipt_coupling="unassessed",
        ods_qualified=False,
        retry_authorized=False,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )


def register(work, entries):
    row = entries.get(TASK, {})
    if row.get("stage") != "adapter_required" or "disposition_review" not in row:
        return
    scope = [
        TASK,
        ENVIRONMENT,
        sha256(Path(__file__).read_bytes()).hexdigest(),
        sha256(Path("/usr/bin/python3").read_bytes()).hexdigest(),
    ]
    key = work.add(
        "ozmaos",
        "storage-reference-v1",
        scope,
        observe,
        heavy=True,
        parents=[row["check"], row["criteria"], row["disposition_review"]["verification"]],
    )
    row.update(observation=key, stage="storage_" + work.records[key]["status"])
    if key not in work.results:
        return
    check = work.add(
        "ozmaos",
        "storage-reference-check-v1",
        scope,
        lambda: verify(work.results[key]),
        parents=[key],
    )
    row.update(verification=check, stage="verification_" + work.records[check]["status"])
    if check in work.results and work.results[check]["verified"] is True:
        row.update(
            stage="evidence_review",
            scope="disposable comparison only",
            ods_qualified=False,
            outstanding=[
                "pinned PostgreSQL",
                "etcd or approved equivalent",
                "native KV CAS and receipt coupling",
                "Q06",
            ],
        )
