"""Offline, named Rust reference tests against the same vectors as Python."""

import ast
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core.plan_evidence import PINS, SQLITE, project_files

RUST = "core/ozmad/src/sqlite_item_store.rs"
TESTS = (
    "sqlite_provider_matches_shared_storage_vector_across_reopen",
    "changed_request_id_body_conflicts_after_reopen_across_rust_providers",
    "file_entry_move_matches_shared_vector_across_rust_stores_and_reopen",
)
PREFIX = "sqlite_item_store::tests::"
ORIGIN = "core/ozmad/src/ozmafs_remote_origin.rs"
ORIGIN_PREFIX = "ozmafs_remote_origin::tests::"
ORIGIN_TESTS = {
    "accepts_only_exact_content_addressed_bytes": ("DigestMismatch",),
    "rejects_malformed_addresses_and_bounds_streaming_reads": ("InvalidDigest", "TooLarge"),
    "reports_missing_object": ("NotFound",),
}
FILES = [RUST, ORIGIN, "Cargo.lock", "core/ozmad/Cargo.toml", *SQLITE]
PYTHON = (
    "test_shared_storage_vector_matches_sqlite_provider_observables",
    "test_shared_request_id_conflict_vector_survives_reopen",
    "test_shared_file_entry_move_vector_matches_after_reopen",
)


EXTRA = {
    "D3": (
        "sqlite_leases_pin_follow_observe_replay_and_scope_identity",
        "sqlite_leases_renew_expire_revoke_and_invalidate_after_reopen",
    ),
    "D5": ("sqlite_provider_bounds_inputs_and_scopes_receipts",),
    "D8": (
        "file_entry_snapshot_matches_shared_vector_across_rust_stores_and_reopen",
        "file_entry_feed_matches_shared_vector_across_rust_stores_and_reopen",
        "sqlite_snapshot_and_feed_match_local_with_owner_scoped_sequences_and_reopen",
    ),
}
VECTORS = [
    "docs/test-vectors/file-entry-snapshot-v1.json",
    "docs/test-vectors/file-entry-feed-v1.json",
]
OPEN = {
    "D3": ["ODS admission and policy changes", "brokered provider lifecycle"],
    "D5": ["relational binding", "bounded paging and cancellation", "grant-scoped cursors"],
    "D8": ["incremental recomputation", "partition gaps and revocation", "ODS resume semantics"],
}


def inventory():
    return tuple(PREFIX + t for t in TESTS + sum(EXTRA.values(), ())) + tuple(
        ORIGIN_PREFIX + t for t in ORIGIN_TESTS
    )


def origin_anchors(raw):
    source = raw.decode()
    anchors = {}
    for name, errors in ORIGIN_TESTS.items():
        before, after = source.split("    fn " + name + "() {")
        body, sep, _ = after.partition("\n    }")
        if (
            not sep
            or not before.rstrip().endswith("#[test]")
            or "MemoryOrigin(" not in body
            or "fetch_verified_object" not in body
            or any(x in body for x in ("http", "Tcp", "Socket"))
            or tuple(re.findall(r"Err\(OriginError::(\w+)\)", body)) != errors
        ):
            raise ValueError("unexpected origin test")
        anchors[ORIGIN_PREFIX + name] = dict(
            line=before.count("\n") + 1, errors=list(errors), body=sha256(body.encode()).hexdigest()
        )
    return anchors


def run(member, git, scratch):
    if member["id"] != "ozmaos" or member["revision"] != PINS["ozmaos"][1]:
        raise ValueError("unreviewed provider")
    root = Path(member["root"])
    home = Path.home()
    tools = home / ".rustup/toolchains/stable-x86_64-unknown-linux-gnu"
    files = project_files(member, FILES + VECTORS, git)
    origin_anchors(files[ORIGIN])
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        work = Path(tmp) / "src"
        work.mkdir()
        target = Path(tmp) / "target"
        target.mkdir()
        with subprocess.Popen(
            ["git", "-C", root, "archive", "--format=tar", member["revision"]],
            stdout=subprocess.PIPE,
        ) as proc:
            subprocess.run(
                ["tar", "-xf", "-", "-C", work], stdin=proc.stdout, check=True, timeout=30
            )
            if proc.wait(timeout=5):
                raise ValueError("projection failed")
        if any((work / p).read_bytes() != raw for p, raw in files.items()):
            raise ValueError("changed projection")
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
            "--symlink",
            "usr/bin",
            "/bin",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--ro-bind",
            work,
            "/work",
            "--bind",
            target,
            "/target",
            "--ro-bind",
            tools,
            "/tools",
            "--ro-bind",
            home / ".cargo/registry",
            "/cargo/registry",
            "--chdir",
            "/work",
            "--clearenv",
        ]
        for k, v in dict(
            PATH="/tools/bin:/usr/bin",
            HOME="/tmp",
            CARGO_HOME="/cargo",
            CARGO_NET_OFFLINE="true",
            CC="/usr/bin/gcc",
            CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER="/usr/bin/gcc",
            CARGO_BUILD_JOBS="1",
            CARGO_INCREMENTAL="0",
            CARGO_PROFILE_TEST_DEBUG="0",
            CARGO_TARGET_DIR="/target",
            TMPDIR="/tmp",
        ).items():
            cmd += ["--setenv", k, v]
        raw = subprocess.check_output(
            [
                *cmd,
                "/tools/bin/cargo",
                "test",
                "--quiet",
                "--locked",
                "--offline",
                "-j1",
                "-p",
                "ozmad",
                "--features",
                "sqlite-provider",
                "--lib",
                "--",
                "--format=pretty",
                "--exact",
                "--test-threads=1",
                *inventory(),
            ],
            timeout=190,
        )
        python = subprocess.check_output(
            [
                *cmd[: cmd.index("--bind")],
                "--chdir",
                "/work/providers",
                "--clearenv",
                "/usr/bin/python3",
                "-IB",
                "-c",
                "import sys,unittest;sys.path.insert(0,'/work/providers');unittest.main(module=None,verbosity=2)",
                *["test_sqlite_reference.SqliteReferenceTests." + n for n in PYTHON],
            ],
            stderr=subprocess.STDOUT,
            timeout=20,
        )
    return dict(
        revision=member["revision"],
        inputs={k: sha256(v).hexdigest() for k, v in files.items()},
        log=raw.decode(),
        python=python.decode(),
        approval=None,
        dispatch_authorized=False,
    )


def check_logs(rust, python, tests=TESTS, *, qualified=False):
    expected = [
        f"running {len(tests)} tests",
        *[f"test {'' if qualified else PREFIX}{name} ... ok" for name in sorted(tests)],
        "",
    ]
    lines = rust.strip().splitlines()
    if lines[:-1] != expected or not re.fullmatch(
        rf"test result: ok\. {len(tests)} passed; 0 failed; 0 ignored; 0 measured; \d+ filtered out; finished in [0-9.]+s",
        lines[-1],
    ):
        raise ValueError("unexpected Rust inventory")
    lines = python.strip().splitlines()
    names = [
        f"{name} (test_sqlite_reference.SqliteReferenceTests.{name}) ... ok" for name in PYTHON
    ]
    if (
        lines[:3] != names
        or len(lines) != 8
        or lines[3] != ""
        or lines[4] != "-" * 70
        or not re.fullmatch(r"Ran 3 tests in [0-9.]+s", lines[5])
        or lines[6:] != ["", "OK"]
    ):
        raise ValueError("unexpected Python inventory")


def verify(member, git, record, base):
    files = project_files(member, FILES + VECTORS, git)
    pins = {k: sha256(v).hexdigest() for k, v in files.items()}
    if (
        record["inputs"] != pins
        or record["revision"] != member["revision"]
        or base["revision"] != member["revision"]
        or base["digests"] != {p: pins[p] for p in SQLITE}
        or record["approval"] is not None
        or record["dispatch_authorized"] is not False
    ):
        raise ValueError("unbound vector comparison")
    check_logs(record["log"], record["python"], inventory(), qualified=True)
    tree = ast.parse(files[SQLITE[1]])
    rust = files[RUST].decode()
    pairs = []
    for path, rs, py in zip(SQLITE[2:], TESTS, PYTHON, strict=True):
        (fn,) = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == py]
        refs = [
            n.value
            for n in ast.walk(fn)
            if isinstance(n, ast.Constant)
            and isinstance(n.value, str)
            and n.value.startswith("docs/test-vectors/")
        ]
        block = rust.split("    fn " + rs + "() {", 1)[1].split("\n    }", 1)[0]
        if refs != [path] or re.findall(r'include_str!\(\s*"([^"]+)"\s*\)', block) != [
            "../../../" + path
        ]:
            raise ValueError("changed vector reference")
        pairs.append(dict(vector=path, sha256=pins[path], rust=PREFIX + rs, python=py))
    return dict(
        verified=True,
        pairs=pairs,
        scope="shared reference vectors only",
        bridge_qualified=False,
        database_interchange="unassessed",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )


def check_slice(member, git, record, phase):
    files = project_files(member, [RUST, *VECTORS], git)
    if (
        record["revision"] != member["revision"]
        or record["approval"] is not None
        or record["dispatch_authorized"] is not False
        or any(record["inputs"][p] != sha256(raw).hexdigest() for p, raw in files.items())
    ):
        raise ValueError("unbound slice")
    check_logs(record["log"], record["python"], inventory(), qualified=True)
    rust = files[RUST].decode()
    anchors = {}
    for name in EXTRA[phase]:
        before, after = rust.split("    fn " + name + "() {")
        if not before.rstrip().endswith("#[test]"):
            raise ValueError("unregistered test")
        body = after.split("\n    }", 1)[0]
        anchors[PREFIX + name] = dict(
            line=before.count("\n") + 1, body=sha256(body.encode()).hexdigest()
        )
        if phase == "D8" and name in EXTRA["D8"][:2]:
            path = VECTORS[EXTRA["D8"].index(name)]
            if '"../../../' + path + '"' not in body:
                raise ValueError("unexpected snapshot or feed fixture")
            anchors[PREFIX + name].update(vector=path, sha256=record["inputs"][path])
    return dict(
        verified=True,
        scope="legacy Rust SQLite reference only",
        tests=anchors,
        outstanding=OPEN[phase],
        ods_qualified=False,
        acceptance=None,
        approval=None,
        dispatch_authorized=False,
    )


def check_origin(member, git, record):
    raw = project_files(member, [ORIGIN], git)[ORIGIN]
    if (
        record["revision"] != member["revision"]
        or record["inputs"][ORIGIN] != sha256(raw).hexdigest()
        or record["approval"] is not None
        or record["dispatch_authorized"] is not False
    ):
        raise ValueError("unbound origin input")
    check_logs(record["log"], record["python"], inventory(), qualified=True)
    return dict(
        verified=True,
        tests=origin_anchors(raw),
        scope="in-memory OzmaFS origin only",
        remote_tested=False,
        ods_qualified=False,
        approval=None,
        dispatch_authorized=False,
        acceptance=None,
    )


def register_slices(work, member, git, stages):
    rows = stages["requirements"]
    shared = rows.get("ozmaos:ozmads:D4", {}).get("shared_vectors", {})
    if shared.get("status") != "verified":
        return
    key = shared["observation"]
    origin = rows.get("ozmaos:ozmads:D9", {})
    if origin.get("stage") == "adapter_required" and "criteria" in origin:
        check = work.add(
            "ozmaos",
            "origin-check-v1",
            [ORIGIN, ORIGIN_TESTS],
            lambda: check_origin(member, git, work.results[key]),
            parents=[key, shared["verification"], origin["criteria"], origin["check"]],
        )
        origin.update(
            observation=key,
            verification=check,
            stage="verification_" + work.records[check]["status"],
        )
        if check in work.results and work.results[check]["verified"] is True:
            origin.update(
                stage="evidence_review",
                ods_qualified=False,
                remote_tested=False,
                outstanding=[
                    "peer transport and isolation",
                    "expiry in transit",
                    "remote mutation reconciliation",
                ],
            )
    for phase, names in EXTRA.items():
        task = "ozmaos:ozmads:" + phase
        entry = rows.get(task)
        if not entry or entry["stage"] != "adapter_required" or "criteria" not in entry:
            continue
        check = work.add(
            "ozmaos",
            "rust-slice-check-v1",
            [task, names, OPEN[phase]],
            lambda p=phase: check_slice(member, git, work.results[key], p),
            parents=[key, shared["verification"], entry["criteria"], entry["check"]],
        )
        entry.update(
            observation=key,
            verification=check,
            stage="verification_" + work.records[check]["status"],
        )
        if check in work.results and work.results[check]["verified"] is True:
            entry.update(
                stage="evidence_review",
                ods_qualified=False,
                outstanding=work.results[check]["outstanding"],
            )


def register(work, member, git, row, base, parents):
    scope = [member["revision"], TESTS, PYTHON, sha256(Path(__file__).read_bytes()).hexdigest()]
    key = work.add(
        "ozmaos",
        "rust-storage-v1",
        scope,
        lambda: run(member, git, work.state),
        heavy=True,
        parents=[base, *parents],
    )
    row["shared_vectors"] = dict(observation=key, status=work.records[key]["status"])
    if key not in work.results:
        return
    check = work.add(
        "ozmaos",
        "rust-storage-check-v1",
        scope,
        lambda: verify(member, git, work.results[key], work.results[base]),
        parents=[key, base],
    )
    row["shared_vectors"].update(verification=check, status=work.records[check]["status"])
    if check in work.results and work.results[check]["verified"] is True:
        row["shared_vectors"]["status"] = "verified"
        row["outstanding"] = [
            "ODS reader and CAS",
            "Rust/Python database interchange",
            "bridge failure cuts",
        ]
