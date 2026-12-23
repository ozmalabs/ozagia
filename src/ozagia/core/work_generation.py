"""Derive bounded follow-up work from observations. Only host callbacks can run."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core.round_loop import save
from ozagia.core.stream_host import job, LIGHT_SLOTS


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def trace(graph, queue, project):
    """Find the earliest outstanding requirements, retaining missing and cyclic branches."""
    if graph["snapshot_digest"] != queue["snapshot_digest"]:
        raise ValueError("stale queue")
    tasks = {t["id"]: t for t in graph["tasks"]}
    done = {t["id"] for t in queue["verified_done"]}
    if len(tasks) != len(graph["tasks"]) or not done <= tasks.keys():
        raise ValueError("invalid task identities")
    needs = defaultdict(set)
    for edge in graph["edges"]:
        if edge["kind"] == "depends_on":
            needs[edge["from"]].add(edge["to"])
    roots, affected = {}, defaultdict(set)
    for key, task in tasks.items():
        if task["project"] != project or key in done:
            continue
        agenda, seen, gaps = [key], set(), set()
        while agenda:
            node = agenda.pop()
            if node in seen or node in done:
                continue
            seen.add(node)
            if node not in tasks:
                gaps.add(node)
                continue
            row = tasks[node]
            deps = (needs[node] | (set(row.get("blockers", [])) & tasks.keys())) - done
            if not deps or row.get("unknown_dependencies"):
                gaps.add(node)
            agenda.extend(deps)
        if not gaps:
            gaps = seen
        roots[key] = sorted(gaps)
        for node in gaps:
            affected[node].add(key)
    return dict(roots=roots, affected={k: sorted(v) for k, v in affected.items()})


def evidence_requests(graph, project, report):
    """Extract cited paths and prerequisite candidates. Suggestions never change the graph."""
    (member,) = [m for m in graph["members"] if m["id"] == project]
    root = Path(member["root"]).resolve()
    plans = {}
    for plan in member["plans"]:
        path = Path(plan["path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("outside reviewed source")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != plan["digest"]:
            raise ValueError("changed plan")
        plans[plan["id"]] = raw.decode().splitlines()
    aliases = defaultdict(list)
    tasks = {t["id"]: t for t in graph["tasks"]}
    for task in tasks.values():
        aliases[task["local_id"]].append(task["id"])
    outputs = []
    for key, dependents in report["affected"].items():
        row = tasks.get(key)
        if not row or row["project"] != project:
            continue
        lines = plans[row["plan"]]
        offset = row["line"] - 1
        if not 0 <= offset < len(lines):
            raise ValueError("invalid plan anchor")
        section = [lines[offset]]
        if section[0].startswith("#"):
            for line in lines[offset + 1 : offset + 81]:
                if line.startswith("#"):
                    break
                section.append(line)
        text = "\n".join(section)
        refs = sorted(
            set(re.findall(r"`([a-zA-Z0-9_./-]+\.(?:md|py|rs|json|jsonl|toml|ts))`", text))
        )
        suggestions = {}
        for token in row.get("unknown_dependencies", []):
            names = re.findall(r"\b[A-Z]+\d+(?:\.\d+)?\b", token)
            suggestions[token] = sorted(
                {candidate for n in names for candidate in aliases[n] if candidate != key}
            )
        outputs.append(
            dict(
                task=key,
                source=row["source"],
                line=row["line"],
                owner=row.get("owner"),
                requirement=row["summary"],
                references=refs,
                possible_prerequisites=suggestions,
                blockers=row.get("blockers", []),
                affected=dependents,
                revision=member["revision"],
                disposition="dependency_review" if suggestions else "evidence_required",
            )
        )
    return dict(requests=sorted(outputs, key=lambda x: (-len(x["affected"]), x["task"])))


def reconcile(requests, tracked):
    """Match project-relative references only against the host's pinned path list."""
    by_name = defaultdict(list)
    for path in tracked:
        by_name[Path(path).name].append(path)
    rows = []
    for request in requests:
        refs = []
        for ref in request["references"]:
            matches = [ref] if ref in tracked else sorted(by_name[ref]) if "/" not in ref else []
            refs.append(
                dict(
                    reference=ref,
                    matches=matches,
                    status="missing"
                    if not matches
                    else "ambiguous"
                    if len(matches) > 1
                    else "located",
                )
            )
        rows.append(
            dict(
                task=request["task"],
                references=refs,
                executed=False,
                affected=len(request["affected"]),
                needs_review=True,
            )
        )
    return dict(rows=rows)


def frontier(reports, requests, matches):
    """Combine observed work across projects without treating a reference as completion."""
    affected = defaultdict(set)
    for report in reports:
        for task, downstream in report["affected"].items():
            affected[task].update(downstream)
    evidence = {x["task"]: x for result in matches for x in result["rows"]}
    ranked = []
    for output in requests:
        for row in output["requests"]:
            task = row["task"]
            refs = evidence[task]["references"]
            unresolved = [item for item in refs if item["status"] != "located"]
            action = (
                "resolve_prerequisite"
                if row["possible_prerequisites"]
                else "locate_reference"
                if unresolved
                else "verify_reference"
                if refs
                else "obtain_evidence"
            )
            ranked.append(
                dict(
                    task=task,
                    action=action,
                    owner=row["owner"],
                    source=row["source"],
                    line=row["line"],
                    affected=sorted(affected[task]),
                    references=refs,
                    requirement=row["requirement"],
                    suggestions=row["possible_prerequisites"],
                )
            )
    return dict(
        ranked=sorted(ranked, key=lambda x: (-len(x["affected"]), x["task"])),
        unmatched=sorted(set(affected) - set(evidence)),
        approval=None,
        dispatch_authorized=False,
    )


def prior_selections(state, snapshot):
    """A selection is evidence of a possible start, never evidence of success."""
    path = state / "stream-events.jsonl"
    selected = Counter()
    if not path.exists():
        return selected
    with path.open("rb") as events:
        for line in events:
            if not line.endswith(b"\n"):
                raise ValueError("incomplete scheduler history")
            event = json.loads(line)
            if event["snapshot"] != snapshot:
                continue
            ids = event["selected"]
            if (
                event["dispatch_authorized"] is not False
                or not isinstance(ids, list)
                or not all(isinstance(k, str) for k in ids)
            ):
                raise ValueError("invalid scheduler history")
            selected.update(k for k in ids if re.fullmatch("[a-f0-9]{64}", k))
    return selected


def _sync_directory(folder):
    fd = os.open(folder, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _publish(path, row):
    # A killed writer must not leave a temporary file in the marker inventory.
    with tempfile.NamedTemporaryFile(dir=path.parent.parent, delete=False) as stream:
        try:
            stream.write(json.dumps(row, indent=2, allow_nan=False).encode())
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(stream.name, path)
        finally:
            Path(stream.name).unlink(missing_ok=True)
    _sync_directory(path.parent)
    _sync_directory(path.parent.parent)


_ACTIONS = {
    'FileNotFoundError': 'inspect_missing_input',
    'PermissionError': 'inspect_access_boundary',
    'TimeoutExpired': 'inspect_execution_limit',
    'TimeoutError': 'inspect_execution_limit',
    'CalledProcessError': 'inspect_offline_check',
    'ValueError': 'inspect_validation',
    'TypeError': 'inspect_result_shape',
    'Exception': 'inspect_callback',
}


def _diagnostic(exc):
    # Never retain exception text, subprocess arguments, locals or absolute paths.
    known = (FileNotFoundError, PermissionError, subprocess.TimeoutExpired, TimeoutError,
             subprocess.CalledProcessError, ValueError, TypeError, Exception)
    error = next(t.__name__ for t in known if isinstance(exc, t))
    site = None
    frame = exc.__traceback__
    while frame is not None:
        code = frame.tb_frame.f_code
        path = Path(code.co_filename)
        if (path.parent == Path(__file__).parent and re.fullmatch(r'[a-zA-Z0-9_]{1,252}\.py', path.name)
                and frame.tb_frame.f_globals.get('__file__') == code.co_filename
                and code.co_name != 'require' and 0 < frame.tb_lineno <= 1_000_000):
            try:
                site = dict(module=path.name, line=frame.tb_lineno,
                            sha256=sha256(path.read_bytes()).hexdigest())
            except OSError:
                pass
        frame = frame.tb_next
    return dict(error=error, diagnostic=dict(action=_ACTIONS[error], site=site))


def _blocked_fields(row):
    error = row.get('error')
    if not isinstance(error, str):
        raise ValueError('invalid blocked error')
    if 'diagnostic' not in row:
        return dict(error=error)  # Historical records contain only the class name.
    info = row['diagnostic']
    if (error not in _ACTIONS or not isinstance(info, dict) or set(info) != {'action', 'site'}
            or info['action'] != _ACTIONS[error]):
        raise ValueError('invalid blocked diagnostic')
    site = info['site']
    if site is not None and (
        not isinstance(site, dict) or set(site) != {'module', 'line', 'sha256'}
        or type(site['line']) is not int or not 0 < site['line'] <= 1_000_000
        or not isinstance(site['module'], str) or not re.fullmatch(r'[a-zA-Z0-9_]{1,252}\.py', site['module'])
        or not isinstance(site['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', site['sha256'])
    ):
        raise ValueError('invalid blocked diagnostic site')
    return dict(error=error, diagnostic=info)


class StartHistory:
    """Single-host start fences independent of the replaceable worklist summary."""

    def __init__(self, state, snapshot, *, readonly=False):
        self.folder = state / ("starts-" + snapshot)
        if self.folder.with_suffix(".initialized").exists() and not self.folder.is_dir():
            raise ValueError("missing start inventory")
        if readonly:
            if not self.folder.is_dir() or self.folder.is_symlink():
                raise ValueError('missing or indirect start inventory')
        else:
            self.folder.mkdir(exist_ok=True)
        self.snapshot = snapshot

    def reserve(self, key):
        path = self.folder / key
        with path.open("x") as f:
            json.dump(dict(snapshot=self.snapshot, job=key), f)
            f.flush()
            os.fsync(f.fileno())
        _sync_directory(self.folder)

    def complete(self, key, row):
        identity = dict(snapshot=self.snapshot, job=key)
        marker = self.folder / key
        if json.loads(marker.read_bytes()) != identity:
            raise ValueError("changed start history: " + key)
        # Persist the callback's actual output before replacing the running row.
        _publish(marker, dict(identity, prepared=row, record=digest(row)))
        return self.check(key, self.running(row["scope"]))

    @staticmethod
    def running(scope):
        return dict(scope=scope, status="running", approval=None, dispatch_authorized=False)

    def check(self, key, row, *, readonly=False, check_owner=None):
        path = self.folder / key
        if not path.exists():
            if row is None and not readonly:
                return
            raise ValueError("missing start marker: " + key)
        saved = json.loads(path.read_bytes())
        identity = dict(snapshot=self.snapshot, job=key)
        if row is None:
            raise ValueError("missing previously started record: " + key)
        if "prepared" in saved:
            prepared = saved["prepared"]
            status = prepared["status"]
            expected = self.running(row["scope"])
            if status == "observed" and isinstance(prepared.get("result"), dict) and prepared["result"]:
                expected.update(status=status, result=prepared["result"], digest=digest(prepared["result"]))
            elif status == "blocked" and isinstance(prepared.get("error"), str):
                expected.update(status=status, **_blocked_fields(prepared))
            else:
                raise ValueError("invalid prepared completion: " + key)
            if (digest(row["scope"]) != key or row["scope"]["snapshot"] != self.snapshot
                    or digest(saved) != digest(dict(identity, prepared=expected, record=digest(expected)))
                    or digest(row) not in (digest(self.running(row["scope"])), digest(expected))):
                raise ValueError("changed prepared completion: " + key)
            if readonly:
                return row
            if check_owner is not None:
                check_owner()
            record = self.folder.parent / ("generated-" + self.snapshot) / (key + ".json")
            if digest(json.loads(record.read_bytes())) != digest(row):
                raise ValueError("changed running record: " + key)
            if row != expected:
                _publish(record, expected)
            _publish(path, dict(identity, status=status, record=digest(expected)))
            return expected
        if row["status"] == "running":
            if saved != identity:
                raise ValueError("changed start history: " + key)
            return row
        final = dict(identity, status=row["status"], record=digest(row))
        if saved != final:
            raise ValueError("changed terminal record: " + key)
        if row['status'] == 'blocked':
            expected = dict(self.running(row['scope']), status='blocked', **_blocked_fields(row))
            if digest(expected) != digest(row):
                raise ValueError('invalid blocked record: ' + key)
        return row

    def audit(self, folder, *, enroll=False):
        keys = {p.name for p in self.folder.iterdir()}
        keys.update(p.stem for p in folder.glob("*.json"))
        for key in sorted(keys):
            if not re.fullmatch("[0-9a-f]{64}", key):
                raise ValueError("invalid start inventory entry")
            record = folder / (key + ".json")
            row = json.loads(record.read_bytes()) if record.exists() else None
            if row is not None and (
                digest(row["scope"]) != key
                or row["scope"]["snapshot"] != self.snapshot
                or row["approval"] is not None
                or row["dispatch_authorized"] is not False
                or row["status"] not in ("running", "observed", "blocked")
                or (row["status"] == "observed" and digest(row["result"]) != row["digest"])
            ):
                raise ValueError("unbound started record: " + key)
            if enroll and row is not None and not (self.folder / key).exists():
                if row["status"] == "running":
                    self.reserve(key)
                else:
                    _publish(self.folder / key, dict(snapshot=self.snapshot, job=key,
                             status=row["status"], record=digest(row)))
            self.check(key, row, readonly=True)

    def initialize(self, folder, *, allow_legacy=True):
        marker = self.folder.with_suffix(".initialized")
        if marker.exists():
            if marker.read_text() != self.snapshot:
                raise ValueError("changed start inventory")
            return
        if not allow_legacy and (any(self.folder.iterdir()) or any(folder.glob("*.json"))):
            raise ValueError("missing start inventory initialization")
        self.audit(folder, enroll=allow_legacy)
        with marker.open("x") as f:
            f.write(self.snapshot)
            f.flush()
            os.fsync(f.fileno())
        _sync_directory(marker.parent)


class Worklist:
    """One immutable record per snapshot, operation, input and prerequisite result."""

    def __init__(self, state, snapshot, allocate, *, require_journal=False, check_owner=None):
        if not re.fullmatch("[a-f0-9]{64}", snapshot):
            raise ValueError("invalid snapshot")
        self.state, self.snapshot, self.allocate = state, snapshot, allocate
        self.folder = state / ("generated-" + snapshot)
        self.folder.mkdir(mode=0o700, exist_ok=True)
        self.history = StartHistory(state, snapshot)
        self.history.initialize(self.folder, allow_legacy=not require_journal)
        self.prior = prior_selections(state, snapshot)
        self.require_journal = require_journal
        self.check_owner = check_owner
        if require_journal:
            if not (state / "stream-events.jsonl").is_file():
                raise ValueError("missing scheduler journal")
            for marker in self.history.folder.iterdir():
                if self.prior[marker.name] != 1:
                    raise ValueError("inconsistent scheduler history: " + marker.name)
        self.pending, self.results, self.records = {}, {}, {}

    def add(self, project, kind, inputs, callback, *, heavy=False, parents=()):
        if any(key not in self.results for key in parents):
            raise ValueError("unobserved prerequisite")
        scope = dict(
            project=project,
            kind=kind,
            snapshot=self.snapshot,
            inputs=digest(inputs),
            parents={k: digest(self.results[k]) for k in parents},
        )
        key = digest(scope)
        path = self.folder / (key + ".json")
        if key in self.records:
            return key
        if self.prior[key] > 1:
            raise ValueError("duplicate generated selection: " + key)
        if path.exists():
            row = json.loads(path.read_bytes())
            if (
                row["scope"] != scope
                or row["approval"] is not None
                or row["dispatch_authorized"] is not False
                or row["status"] not in ("running", "observed", "blocked")
            ):
                raise ValueError("unbound work history")
            row = self.history.check(key, row, check_owner=self.check_owner)
            if row["status"] == "observed":
                if row["digest"] != digest(row["result"]):
                    raise ValueError("changed work history")
                self.results[key] = row["result"]
            self.records[key] = dict(
                project=project,
                kind=kind,
                status="interrupted" if row["status"] == "running" else row["status"],
            )
            if row['status'] == 'blocked':
                self.records[key].update(_blocked_fields(row))
        else:
            self.history.check(key, None)
            if self.prior[key]:
                raise ValueError("unreconciled scheduler selection: " + key)
            self.records[key] = dict(project=project, kind=kind, status="pending")
            self.pending[key] = (
                job(
                    key,
                    project,
                    "suite" if heavy else "review",
                    parents,
                    heavy=heavy,
                    pools=(
                        ["offline", "sdk"]
                        if project in ("ozma-sdk", "ozma-sdk-coherence")
                        else ["offline"]
                    )
                    if heavy
                    else ["inventory"],
                ),
                scope,
                callback,
            )
        return key

    def execute(self):
        if self.check_owner is not None:
            self.check_owner()
        selection = self.allocate([v[0] for v in self.pending.values()], set(self.results))
        selected = selection["selected"]
        if (
            selection["dispatch_authorized"] is not False
            or len(set(selected)) != len(selected)
            or len(selected) > LIGHT_SLOTS
            or not set(selected) <= self.pending.keys()
            or sum(self.pending[k][0]["demand"].get("heavy", 0) for k in selected) > 1
        ):
            raise ValueError("invalid allocation")
        if self.require_journal and selected:
            current = prior_selections(self.state, self.snapshot)
            if current != self.prior + Counter(selected):
                raise ValueError("selection was not durably journaled")
            self.prior = current

        def work(key):
            if self.check_owner is not None:
                self.check_owner()
            _, scope, callback = self.pending[key]
            path = self.folder / (key + ".json")
            row = self.history.running(scope)
            self.history.reserve(key)
            _publish(path, row)
            try:
                if self.check_owner is not None:
                    self.check_owner()
                observed = callback()
                if not isinstance(observed, dict) or not observed:
                    raise ValueError("missing observation")
                # Check the durable JSON representation before preparing a terminal record.
                encoded = json.dumps(observed, allow_nan=False, sort_keys=True)
                result = json.loads(encoded)
                if digest(result) != digest(observed):
                    raise ValueError('unstable observation')
                row.update(status="observed", result=result, digest=digest(result))
            except Exception as exc:
                row.update(status="blocked", **_diagnostic(exc))
            return key, self.history.complete(key, row)

        with ThreadPoolExecutor(max_workers=LIGHT_SLOTS) as pool:
            for key, row in pool.map(work, selected):
                self.records[key]["status"] = row["status"]
                if row['status'] == 'blocked':
                    self.records[key].update(_blocked_fields(row))
                del self.pending[key]
                if row["status"] == "observed":
                    self.results[key] = row["result"]
        counts = Counter(x["status"] for x in self.records.values())
        summary = dict(
            snapshot=self.snapshot,
            counts=dict(counts),
            jobs=self.records,
            deferred=selection["deferred"],
            approval=None,
            dispatch_authorized=False,
        )
        if not selected and self.pending and selection["next_ms"] is None:
            summary["attention"] = "ready work has no allocation; inspect limits and dependencies"
        save(self.state / "worklist.json", summary)
        from ozagia.core.failure_events import blocked_reviews
        save(self.state / 'failure-reviews.json', blocked_reviews(summary))
        if not selected:
            _publish(self.state / 'worklist-drain.json', dict(snapshot=self.snapshot,
                     summary=digest(summary), approval=None, dispatch_authorized=False))
        return bool(selected)


def portfolio(work, graph, queue, inventory):
    stages = [[], [], []]
    for member in graph["members"]:
        project = member["id"]
        first = work.add(
            project, "trace-v1", queue["verified_done"], lambda p=project: trace(graph, queue, p)
        )
        stages[0].append(first)
        if first not in work.results:
            continue
        request = work.add(
            project,
            "requirements-v1",
            member["revision"],
            lambda p=project, k=first: evidence_requests(graph, p, work.results[k]),
            parents=[first],
        )
        stages[1].append(request)
        if request not in work.results:
            continue
        match = work.add(
            project,
            "references-v1",
            member["revision"],
            lambda m=member, k=request: reconcile(work.results[k]["requests"], inventory(m)),
            parents=[request],
        )
        stages[2].append(match)
    parents = sum(stages, [])
    if len(parents) == 3 * len(graph["members"]) and all(k in work.results for k in parents):
        key = work.add(
            "ozagia",
            "frontier-v1",
            {},
            lambda: frontier(*[[work.results[k] for k in stage] for stage in stages]),
            parents=parents,
        )
        if key in work.results:
            save(
                work.state / "frontier.json",
                dict(work.results[key], snapshot=work.snapshot, record=key),
            )
            return work.results[key]
