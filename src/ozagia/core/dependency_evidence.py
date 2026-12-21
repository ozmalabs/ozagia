"""Read-only evidence for qualified prerequisite phrases and unresolved impact endpoints."""

from hashlib import sha256
from pathlib import Path
import re

from ozagia.core.round_loop import save
import json
from ozagia.core.work_generation import digest


def review_suites(work, result, inputs):
    """Link completed offline checks to their requirement without declaring acceptance."""
    stages = json.loads((work.state / "implementation.json").read_bytes())
    if stages["snapshot"] != work.snapshot or result["snapshot"] != work.snapshot:
        raise ValueError("changed requirement snapshot")
    for task, row in result["candidates"].items():
        if (
            row["disposition"] not in ("suite_passed", "suite_reused")
            or task not in stages["requirements"]
        ):
            continue
        entry = stages["requirements"][task]
        if entry["check"] not in work.results:
            continue
        checked = work.results[entry["check"]]
        if not re.fullmatch("[a-f0-9]{64}\\.json", row["record"]):
            raise ValueError("invalid suite record")
        raw = (work.state / row["record"]).read_bytes()
        parent = json.loads(raw)
        evidence = parent["evidence"]
        suite = evidence["result"]
        if (
            any(
                item["snapshot"] != work.snapshot
                or item["task"] != task
                or item["status"] != row["disposition"]
                or item["dispatch_authorized"] is not False
                for item in (parent, evidence)
            )
            or evidence["approval"] is not None
            or checked["task"] != task
            or evidence["revision"] != checked["revision"]
            or suite["errors"]
            or suite["failures"]
            or type(suite["count"]) is not int
            or suite["count"] <= 0
            or evidence["executed"] is not (row["disposition"] == "suite_passed")
        ):
            raise ValueError("unbound suite result")
        if "tests" in suite:
            if (
                evidence["inputs"] != inputs
                or len(set(suite["tests"])) != suite["count"]
                or len(suite["tests"]) != suite["count"]
                or sorted(t.rsplit(".", 1)[-1] for t in suite["excluded"])
                != sorted(row["plan"]["exclude"])
            ):
                raise ValueError("changed SDK inventory")
        elif not evidence.get("scope_digest") or not evidence.get("source_sha256"):
            raise ValueError("unbound fixture result")
        entry["suite_evidence"] = dict(
            record=row["record"],
            sha256=sha256(raw).hexdigest(),
            inputs=digest(evidence["inputs"]),
            executed=evidence["executed"],
            tests=suite["count"],
            excluded=suite.get("excluded", []),
            coverage=row.get("coverage"),
            remaining=row["plan"]["gaps"],
            acceptance=None,
        )
        if entry["stage"] == "adapter_required":
            entry["stage"] = "evidence_review"
    save(work.state / "implementation.json", stages)


def candidates(task, token, tasks):
    qualified = re.fullmatch(r"([A-Z]+\d+(?:/[A-Z]+\d+)*) (candidate|pilot|readers)", token)
    if not qualified:
        return []
    result = []
    for local_id in qualified[1].split("/"):
        matches = [
            t
            for t in tasks
            if t["project"] == task["project"]
            and t["local_id"] == local_id
            and t["id"] != task["id"]
        ]
        if len(matches) != 1:
            return []
        (row,) = matches
        result.append(
            dict(
                target=row["id"],
                owner=row["owner"],
                qualifier=qualified[2],
                status=row["status"],
                readiness=row["readiness"],
                blockers=row["blockers"],
                ci=row["ci"]["state"],
                source=row["source"],
                line=row["line"],
            )
        )
    return result


def trace(member, graph, git):
    tables = {}
    for plan in member["plans"]:
        rows = [
            t for t in graph["tasks"] if t["project"] == member["id"] and t["plan"] == plan["id"]
        ]
        if not rows:
            continue
        (source,) = {t["source"] for t in rows}
        raw = git(Path(member["root"]), "show", member["revision"] + ":" + source)
        if sha256(raw).hexdigest() != plan["digest"]:
            raise ValueError("stale dependency source")
        tables[plan["id"]] = raw.decode().splitlines()
    rows = []
    for task in graph["tasks"]:
        if task["project"] != member["id"]:
            continue
        for token in task.get("unknown_dependencies", []):
            matches = candidates(task, token, graph["tasks"])
            if matches:
                if token not in tables[task["plan"]][task["line"] - 1]:
                    raise ValueError("missing prerequisite anchor")
                for match in matches:
                    _, plan, local = match["target"].split(":")
                    if local not in tables[plan][match["line"] - 1]:
                        raise ValueError("missing target anchor")
            rows.append(dict(task=task["id"], token=token, candidates=matches, resolved=False))
    impacts = []
    for edge in graph["edges"]:
        if (
            edge["kind"] != "impacts"
            or edge.get("state") != "unresolved"
            or not edge["to"].startswith(member["id"] + ":")
        ):
            continue
        _, plan, local = edge["to"].split(":")
        citations = [
            i for i, line in enumerate(tables.get(plan, []), 1) if "`" + local + "`" in line
        ]
        impacts.append(dict(edge=edge, citations=citations, declared_task=False, blocking=False))
    return dict(
        project=member["id"],
        revision=member["revision"],
        prerequisites=rows,
        impacts=impacts,
        approval=None,
        dispatch_authorized=False,
    )


def prerequisite_review(graph, report):
    """Separate plan-local proposals from qualified hints and unresolved owner text."""
    from collections import Counter
    from ozagia.core.implementation import prerequisite

    tasks = {t['id']: t for t in graph['tasks']}
    edges = {}
    for edge in graph['edges']:
        if edge['kind'] == 'depends_on':
            edges.setdefault(edge['from'], []).append(edge['to'])
    expected = Counter((t['id'], token) for t in tasks.values() for token in t.get('unknown_dependencies', []))
    actual = Counter((r['task'], r['token']) for r in report['prerequisites'])
    if (len(tasks) != len(graph['tasks']) or report['snapshot'] != graph['snapshot_digest']
            or expected != actual or report['approval'] is not None or report['dispatch_authorized'] is not False):
        raise ValueError('changed prerequisite inventory')
    rows = []
    for row in report['prerequisites']:
        key, token = row['task'], row['token']
        task = tasks[key]
        hints = candidates(task, token, graph['tasks'])
        if row['resolved'] is not False or digest(row['candidates']) != digest(hints):
            raise ValueError('changed qualified prerequisite')
        decision = prerequisite(token, key, tasks, edges)
        kind = decision['status']
        targets = decision.get('depends_on', [])
        if hints:
            kind = 'qualified_reference'
            targets = [hint['target'] for hint in hints]
        elif condition := re.fullmatch(r'([A-Z]+\d+) for (writes|adaptive UI|web services|Ozma-host cutover)', token):
            local = prerequisite(condition[1], key, tasks, edges)
            if local['status'] == 'proposed':
                kind = 'conditional_reference'
                targets = local['depends_on']
        rows.append(dict(task=key, token=token, source=task['source'], line=task['line'],
                         category=kind, targets=targets, resolved=False))
    return dict(snapshot=report['snapshot'], evidence=digest(report), rows=rows,
                counts=dict(Counter(row['category'] for row in rows)), approval=None,
                acceptance=None, dispatch_authorized=False, live_handover=False)


def audit_review(state, graph, impl, evidence):
    from ozagia.core.renewal_review import _read, _unique

    report = json.loads(_read(state, 'dependency-evidence.json'), object_pairs_hook=_unique)
    review = json.loads(_read(state, 'prerequisite-review.json'), object_pairs_hook=_unique)
    if digest(report) != evidence or digest(review) != digest(prerequisite_review(graph, report)):
        raise ValueError('changed prerequisite review')
    for row in review['rows']:
        decision = impl['requirements'][row['task']]['dependencies'][row['token']]
        if decision['status'] == 'proposed' or row['category'] == 'proposed':
            if row['category'] != decision['status'] or row['targets'] != decision['depends_on']:
                raise ValueError('changed prerequisite proposal')
    from ozagia.core.media_delivery import git
    from ozagia.core.prerequisite_sources import inspect
    sources = json.loads(_read(state, 'prerequisite-sources.json'), object_pairs_hook=_unique)
    if digest(sources) != digest(inspect(graph, review, git)):
        raise ValueError('changed prerequisite source locations')
    return digest([report, review, sources])


def register(work, graph, git):
    ids = []
    for member in graph["members"]:
        project = member["id"]
        if not (
            any(t.get("unknown_dependencies") and t["project"] == project for t in graph["tasks"])
            or any(
                e["kind"] == "impacts"
                and e.get("state") == "unresolved"
                and e["to"].startswith(project + ":")
                for e in graph["edges"]
            )
        ):
            continue
        ids.append(
            work.add(
                project,
                "dependency-evidence-v1",
                member["revision"],
                lambda m=member: trace(m, graph, git),
            )
        )
    if not all(k in work.results for k in ids):
        return
    rows = [row for k in ids for row in work.results[k]["prerequisites"]]
    expected = sorted(
        (t["id"], token) for t in graph["tasks"] for token in t.get("unknown_dependencies", [])
    )
    if sorted((row["task"], row["token"]) for row in rows) != expected:
        raise ValueError("missing prerequisite report")
    report = dict(
        snapshot=work.snapshot,
        records=ids,
        prerequisites=rows,
        impacts=[item for k in ids for item in work.results[k]["impacts"]],
        approval=None,
        dispatch_authorized=False,
    )
    save(work.state / 'dependency-evidence.json', report)
    from ozagia.core.connected_fixture import HANDOVER
    if work.snapshot in HANDOVER:
        from ozagia.core.prerequisite_sources import inspect
        review = prerequisite_review(graph, report)
        save(work.state / 'prerequisite-review.json', review)
        save(work.state / 'prerequisite-sources.json', inspect(graph, review, git))
