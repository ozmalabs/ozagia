"""Compare externally supplied G07 observations. No owner or issuer trust is inferred."""

from hashlib import sha256
import json
import os
import re
from pathlib import Path
import stat
import subprocess
import time

from ozagia.core.sdk_evidence import CONSUMERS, CURRENT, FIELDS
from ozagia.core.work_generation import digest

TASK = "ozma-sdk:meta:G07"
KIND = "consumer-comparison-v1"
CHECKER = "454f7b62cf2ace96494db4c8a799ad7373850325c54c210e6b74007d35a119b9"
NAMES = ("g07-expectations.json", "g07-observations.json")
FORMAT = "org.ozma.sdk-consumer-observations/1"
LIMIT = 65536


class InputChanged(RuntimeError):
    """An input notification or freshness deadline raced the completed round."""


RUN = """import sys,json
sys.path.insert(0,'/work')
from sdk_consumer_attestation import compare
expected,document,now=json.load(sys.stdin)
try: result=compare(document,expected,now_ms=now)
except ValueError: result=None
print(json.dumps(result))"""


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def stamp(path):
    try:
        return identity(path.lstat())
    except FileNotFoundError:
        return None


def load(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT or info.st_nlink != 1:
        raise ValueError("invalid input file")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        if identity(info) != identity(os.fstat(f.fileno())):
            raise ValueError("changed input")
        raw = f.read(LIMIT + 1)
        if len(raw) != info.st_size or identity(info) != identity(os.fstat(f.fileno())):
            raise ValueError("changed input during read")
    if stamp(path) != identity(info):
        raise ValueError("replaced input")
    return raw


def parse(raw):
    def invalid(_):
        raise ValueError("invalid number")

    return json.loads(
        raw.decode(), object_pairs_hook=unique, parse_constant=invalid, parse_float=invalid
    )


def context(state, graph, now):
    pins = {m["id"]: m["revision"] for m in graph["members"]}
    consumers = {name: pins[project] for name, project in CONSUMERS.items()}
    report = dict(
        snapshot=graph["snapshot_digest"],
        sdk_revision=pins["ozma-sdk"],
        consumers=consumers,
        files={},
        next_ms=None,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        owner_authenticated=False,
        live_handover=False,
    )
    try:
        paths = [state / name for name in NAMES]
        before = [stamp(path) for path in paths]
        inputs = [load(path) for path in paths]
        # Same-size rewrites may share the filesystem timestamp tick.
        if inputs != [load(path) for path in paths] or before != [stamp(path) for path in paths] or any(
            (info is None) != (raw is None) for info, raw in zip(before, inputs, strict=True)
        ):
            raise ValueError("changed consumer input pair")
        report["files"] = {
            n: sha256(raw).hexdigest()
            for n, raw in zip(NAMES, inputs, strict=True)
            if raw is not None
        }
        if None in inputs:
            return dict(
                report,
                status="awaiting_inputs",
                missing=[n for n in NAMES if n not in report["files"]],
            ), None
        envelope, document = map(parse, inputs)
        if (
            not isinstance(envelope, dict)
            or set(envelope) != {"snapshot", "expected"}
            or envelope["snapshot"] != report["snapshot"]
            or pins["ozma-sdk"] != CURRENT
            or not isinstance(document, dict)
            or set(document) != {"format", "observations"}
            or document["format"] != FORMAT
        ):
            raise ValueError("wrong envelope")
        expected = envelope["expected"]
        observed = document["observations"]
        if (
            not isinstance(expected, list)
            or len(expected) != 4
            or not isinstance(observed, list)
            or len(observed) > 4
        ):
            raise ValueError("wrong inventory")
        rows = {}
        for item in expected:
            name = item["consumer"]
            if (
                name in rows
                or item["consumer_revision"] != consumers[name]
                or item["sdk_revision"] != CURRENT
                or set(item) != FIELDS - {"observed_at_ms", "status"}
            ):
                raise ValueError("wrong binding")
            rows[name] = item
        # Change job identity only at actual freshness boundaries, never on every wake.
        deadlines = set()
        for item in observed:
            binding = rows[item["consumer"]]
            if set(item) != FIELDS:
                raise ValueError("wrong observation fields")
            at = item["observed_at_ms"]
            values = [
                at,
                item["expires_at_ms"],
                binding["expires_at_ms"],
                item["max_age_ms"],
                binding["max_age_ms"],
            ]
            if any(type(v) is not int or not 0 <= v <= 9007199254740991 for v in values):
                raise ValueError("time")
            if at > now:
                raise ValueError("future observation; resubmit after review")
            if item['status'] == 'observed':
                deadlines.add(min(values[1], values[2], at + min(values[3:]) + 1))
        # Invalid comparisons and skipped rows need new input, not a timer.
        # Still submit the original document to the pinned checker for review.
        if independent_result((expected, document), now)['status'] == 'review_required':
            report["next_ms"] = min((v for v in deadlines if v > now), default=None)
        return dict(report, status="comparison_pending"), (expected, document)
    except (ValueError, TypeError, KeyError, RecursionError, OSError, UnicodeError):
        return dict(report, status="invalid_inputs"), None


def compare(root, inputs, now):
    import fcntl

    tool = root / "tools/sdk_consumer_attestation.py"
    source = load(tool) if tool.resolve() == tool else None
    if source is None or sha256(source).hexdigest() != CHECKER:
        raise ValueError("changed checker")
    # Give the sandbox only the bytes we verified, even if the checkout changes.
    flags = os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING
    with os.fdopen(os.memfd_create('g07-checker', flags), 'w+b') as script:
        script.write(source)
        script.seek(0)
        # Linux UAPI linux/fcntl.h; some Python builds omit the seal constants.
        seals = (getattr(fcntl, 'F_SEAL_WRITE', 8) | getattr(fcntl, 'F_SEAL_SHRINK', 2)
                 | getattr(fcntl, 'F_SEAL_GROW', 4) | getattr(fcntl, 'F_SEAL_SEAL', 1))
        fcntl.fcntl(script, getattr(fcntl, 'F_ADD_SEALS', 1033), seals)
        return _run_checker(script.fileno(), inputs, now)


def _run_checker(fd, inputs, now):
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
            "--clearenv",
            "--ro-bind-data",
            str(fd),
            "/work/sdk_consumer_attestation.py",
            "--chdir",
            "/work",
            "/usr/bin/python3",
            "-IB",
            "-c",
            RUN,
        ],
        input=json.dumps([*inputs, now]).encode(),
        pass_fds=(fd,),
        timeout=10,
    )
    result = json.loads(raw)
    if result is None:
        return dict(status="invalid_inputs", states={})
    return dict(
        status="review_required", states={r["consumer"]: r["state"] for r in result["results"]}
    )


def register(work, stages, graph):
    row = stages["requirements"].get(TASK, {})
    if row.get("stage") != "review_required":
        return
    now = time.time_ns() // 1000000
    report, inputs = context(work.state, graph, now)
    if inputs is not None:
        root = Path(next(m["root"] for m in graph["members"] if m["id"] == "ozma-sdk"))
        scope = [report, CHECKER, digest(Path(__file__).read_text())]
        key = work.add(
            "ozma-sdk",
            KIND,
            scope,
            lambda: compare(root, inputs, now),
            heavy=True,
            parents=[row["proposal"], row["verification"]],
        )
        if key in work.results:
            report = dict(report, record=key, **work.results[key])
    stages["consumer_intake"] = report


def validate_binding(row, *, observation):
    times = {"expires_at_ms", "max_age_ms"}
    if observation:
        times.add("observed_at_ms")
    fields = FIELDS if observation else FIELDS - {"observed_at_ms", "status"}
    if not isinstance(row, dict) or set(row) != fields:
        raise ValueError("invalid consumer fields")
    for key in fields - times:
        if not isinstance(row[key], str) or not row[key].strip():
            raise ValueError("invalid consumer string")
    if row["consumer"] not in CONSUMERS or not re.fullmatch("[0-9a-f]{64}", row["artifact_digest"]):
        raise ValueError("invalid consumer or artifact")
    if any(type(row[k]) is not int or not 0 <= row[k] <= 9007199254740991 for k in times):
        raise ValueError("invalid consumer time")
    if observation and (
        row["status"] not in ("observed", "skipped")
        or row["observed_at_ms"] >= row["expires_at_ms"]
    ):
        raise ValueError("invalid observation")


def independent_states(inputs, now):
    expected, document = inputs
    if (
        type(now) is not int
        or not 0 <= now <= 9007199254740991
        or not isinstance(expected, list)
        or not isinstance(document, dict)
        or set(document) != {"format", "observations"}
        or document["format"] != FORMAT
        or not isinstance(document["observations"], list)
    ):
        raise ValueError("invalid comparison envelope")
    for binding in expected:
        validate_binding(binding, observation=False)
    if len(expected) != len(CONSUMERS) or {r["consumer"] for r in expected} != CONSUMERS.keys():
        raise ValueError("invalid expected consumers")
    for row in document["observations"]:
        validate_binding(row, observation=True)
    observations = {r["consumer"]: r for r in document["observations"]}
    if len(observations) != len(document["observations"]):
        raise ValueError("ambiguous observations")
    states = {}
    for binding in expected:
        name = binding["consumer"]
        item = observations.get(name)
        if item is None:
            state = "missing"
        elif item["status"] == "skipped":
            state = "skipped"
        elif item["status"] != "observed":
            raise ValueError("unexpected observation")
        elif now < item["observed_at_ms"] or any(
            now >= row["expires_at_ms"] or now - item["observed_at_ms"] > row["max_age_ms"]
            for row in (item, binding)
        ):
            state = "stale"
        elif any(
            item[k] != binding[k] for k in binding if k not in ("expires_at_ms", "max_age_ms")
        ):
            state = "mismatch"
        else:
            state = "matched"
        states[name] = state
    return states


def independent_result(inputs, now):
    try:
        return dict(status="review_required", states=independent_states(inputs, now))
    except ValueError:
        return dict(status="invalid_inputs", states={})


def audit(state, graph, impl, queue, read):
    row = impl["requirements"].get(TASK, {})
    if row.get("stage") != "review_required":
        return
    report = queue.get("consumer_intake")
    if not report or digest(report) != digest(impl.get("consumer_intake")):
        raise ValueError("missing consumer intake")
    now = time.time_ns() // 1000000
    expected, inputs = context(state, graph, now)
    if (
        report["files"] != expected["files"]
        or report["next_ms"] != expected["next_ms"]
        or (inputs is None and report["status"] != expected["status"])
    ):
        raise InputChanged("reassess changed consumer inputs")
    if inputs is not None:
        key = report["record"]
        record = read(key, KIND)
        parents = {
            row[k]: read(row[k], kind)["digest"]
            for k, kind in [
                ("proposal", "implementation-v1"),
                ("verification", "independent-check-v1"),
            ]
        }
        if record["scope"]["parents"] != parents or record["scope"]["inputs"] != digest(
            [expected, CHECKER, digest(Path(__file__).read_text())]
        ):
            raise ValueError("consumer input changed")
        result = record["result"]
        if digest(result) != digest(independent_result(inputs, now)):
            raise ValueError("consumer comparison disagreement")
        expected = dict(expected, record=key, **result)
    if (
        digest(report) != digest(expected)
        or queue["missing_consumer_evidence"] != expected["consumers"]
    ):
        raise ValueError("changed consumer evidence or authority")
