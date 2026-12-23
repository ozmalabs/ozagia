"""Read and validate a complete OzmaOS StatusRead development matrix."""

from hashlib import sha256
import io
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import zipfile

from ozagia.core.consumer_intake import parse
from ozagia.core.media_delivery import git
from .os_ci import CASES, inspect, require

PREFIX = "ozmaos-2b-status-read-"
VALIDATOR = "scripts/validate-qemu-status-read-matrix.py"
FILES = {
    VALIDATOR: "b4c51a83173776e8961466495151a9f0a8a9d49d",
    "scripts/validate_cabi_private_settings_report.py": "ee288048a7794097edf9037e944735520d79ec0f",
    "scripts/dashboard_portable_manifest.py": "22fa2b3a157cc17f73a4a4c0cf9bbae48ec8291a",
    "apps/core-dashboard-cli/app-manifest.json": "cb76a1f72e46b0621b4ad7b5172fc58f4a8d450e",
    "apps/core-dashboard-cli/deployment-v1.json": "fe7cb2d7c5b0b31046db90654397024f6c23eb41",
}


def inventory(data, number, revision):
    rows = data["artifacts"]
    require(len(rows) == data["total_count"] <= 100)
    selected = {}
    ids = set()
    for row in rows:
        name = row["name"]
        if not name.startswith(PREFIX):
            continue
        key = row["id"]
        size = row["size_in_bytes"]
        require(
            name not in selected
            and type(key) is int
            and key > 0
            and key not in ids
            and row["expired"] is False
            and type(size) is int
            and 0 < size < 80_000_000
            and re.fullmatch("sha256:[0-9a-f]{64}", row["digest"])
        )
        require(row["workflow_run"]["id"] == number and row["workflow_run"]["head_sha"] == revision)
        ids.add(key)
        selected[name] = (key, size, row["digest"])
    require(set(selected) == {PREFIX + case for case in CASES})
    return selected


def extract(raw, folder, size, checksum):
    require(len(raw) == size and "sha256:" + sha256(raw).hexdigest() == checksum)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        require(0 < len(entries) < 100 and sum(f.file_size for f in entries) < 500_000_000)
        seen = set()
        for entry in entries:
            path = Path(entry.filename)
            require(
                path.parts
                and not path.is_absolute()
                and ".." not in path.parts
                and path not in seen
                and not stat.S_ISLNK(entry.external_attr >> 16)
            )
            seen.add(path)
        archive.extractall(folder)


def validate(checkout, row, **coordinates):
    ci = inspect(row, **coordinates)
    require(ci["verified"])
    root = Path(checkout).resolve(strict=True)
    revision = ci["revision"]
    number = ci["run"]

    def guard():
        require(
            not any(
                os.path.lexists(d / n) for d in (root, root / ".ozagia") for n in ("STOP", "PAUSE")
            )
            and git(root, "rev-parse", "HEAD").decode().strip() == revision
        )

    guard()
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        reports = stage / "reports"
        for path, blob in FILES.items():
            guard()
            require(git(root, "rev-parse", revision + ":" + path).decode().strip() == blob)
            (stage / path).parent.mkdir(parents=True, exist_ok=True)
            (stage / path).write_bytes(git(root, "show", revision + ":" + path))

        def api(path, limit=2_000_000):
            guard()
            with tempfile.TemporaryFile(dir=stage) as response:
                subprocess.run(
                    [
                        "prlimit",
                        f"--fsize={limit + 1}:{limit + 1}",
                        "--",
                        "gh",
                        "api",
                        "--hostname",
                        "github.com",
                        "repos/ozmalabs/ozmaos/actions/" + path,
                    ],
                    cwd=stage,
                    stdout=response,
                    check=True,
                    timeout=120,
                    env=dict(os.environ, GH_PROMPT_DISABLED="1"),
                )
                require(response.tell() <= limit)
                response.seek(0)
                return response.read(limit)

        def listing():
            return inventory(parse(api(f"runs/{number}/artifacts?per_page=100")), number, revision)

        artifacts = listing()
        for name, (key, size, checksum) in artifacts.items():
            raw = api(f"artifacts/{key}/zip", size)
            guard()
            extract(raw, reports / name, size, checksum)
            del raw
        require(artifacts == listing())
        guard()
        output = subprocess.check_output(
            [sys.executable, "-IB", VALIDATOR, str(reports)],
            cwd=stage,
            timeout=150,
            env=dict(PATH="/usr/bin:/bin", HOME=tmp, LC_ALL="C.UTF-8", PYTHONDONTWRITEBYTECODE="1"),
        )
        guard()
        require(
            output.splitlines()[-2:]
            == [
                ("validated_status_read_cases=" + ",".join(sorted(CASES))).encode(),
                b"case_count=9 duplicates=0 missing=0 qualification=none",
            ]
        )
        return dict(
            ci=ci,
            artifacts=artifacts,
            cases=sorted(CASES),
            qualification=None,
            approval=None,
            dispatch_authorized=False,
        )
