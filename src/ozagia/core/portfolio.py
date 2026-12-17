"""Read-only portfolio planning graph over explicitly authorized local plans.

This is a projection, not a task writer or substitute for repository graphs. Every
member and plan path must be named by the local manifest; missing or invalid
inputs remain visible and never imply readiness.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ozagia.core import bounded_read

MAX_MANIFEST_BYTES = 256 * 1024
MAX_PLAN_BYTES = 2 * 1024 * 1024
_NAMESPACE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}\Z")


def _valid_namespace_id(value: Any) -> bool:
    return isinstance(value, str) and _NAMESPACE_ID.fullmatch(value) is not None


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(root: Path, path: Path, limit: int) -> bytes:
    return bounded_read.read_bytes(root, path, limit)


def _table_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _parse_plan(project: str, plan: dict[str, Any], content: str
                ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    lines = content.splitlines()
    index = 0
    heading_section: str | None = None
    while index < len(lines):
        line = lines[index]
        heading = re.fullmatch(r"#{2,3}\s+(.+?)\s*#*\s*", line.strip())
        if heading:
            title = heading.group(1).strip()
            local_id = summary = declaration = None
            if len(line) - len(line.lstrip()) <= 3 and line.lstrip().startswith("## "):
                heading_section = ("work_packages" if title.casefold() in {
                                       "agent work packages", "work packages"}
                                   else "delivery_phases" if title.casefold() == "8. delivery phases"
                                   else None)
            elif heading_section == "work_packages" and line.lstrip().startswith("### "):
                match = re.fullmatch(r"([A-Za-z][A-Za-z0-9._/-]*(?:–[A-Za-z][A-Za-z0-9._/-]*)?)\s+—\s+(.+)", title)
                if match:
                    local_id, summary = match.groups()
                    declaration = "work_package_heading"
                else:
                    local_id = summary = declaration = None
            elif heading_section == "delivery_phases" and line.lstrip().startswith("### "):
                match = re.fullmatch(r"Phase\s+(\d+)\s+—\s+(.+)", title, re.IGNORECASE)
                if match:
                    local_id, summary = f"Phase{match.group(1)}", match.group(2)
                    declaration = "delivery_phase_heading"
                else:
                    local_id = summary = declaration = None
            else:
                local_id = summary = declaration = None
            if local_id is not None and summary.strip():
                rows.append({"id": f"{project}:{plan['id']}:{local_id}",
                             "project": project, "plan": plan["id"], "local_id": local_id,
                             "status": "unknown", "needs": [], "owner": "unknown",
                             "summary": summary.strip(), "source": plan["path"], "line": index + 1,
                             "declaration": declaration})
        if index + 1 >= len(lines) or not line.lstrip().startswith("|"):
            index += 1
            continue
        headers = _table_cells(lines[index])
        separator = (_table_cells(lines[index + 1])
                     if lines[index + 1].lstrip().startswith("|") else [])
        normalized = [re.sub(r"[^a-z]", "", header.casefold()) for header in headers]
        task_column = next((column for column in ("id", "task", "node", "workpackage")
                            if column in normalized), None)
        compact_delivery_table = (len(normalized) == 3 and "id" in normalized
                                  and "needs" in normalized
                                  and "ownerandproofrequired" in normalized)
        has_dependency_column = any(key in normalized for key in (
            "needs", "depends", "dependencies", "blockingdependencies", "blockers"))
        has_work_column = any(key in normalized for key in (
            "deliverableandacceptance", "deliverableandexitcheck", "deliverable",
            "workanddeliverable", "work", "milestone", "task"))
        if (task_column is None
                or (len(headers) < 4 and not compact_delivery_table)
                or (not compact_delivery_table and not (has_dependency_column and has_work_column))):
            index += 1
            continue
        semantic_header_groups = (
            {"id", "task", "node", "workpackage"},
            {"needs", "depends", "dependencies", "blockingdependencies", "blockers"},
            {"state", "status"},
            {"owner", "lead", "accountable"},
            {"deliverableandacceptance", "deliverableandexitcheck", "deliverable",
             "workanddeliverable", "work", "milestone", "ownerandproofrequired"},
        )
        if (len(set(normalized)) != len(normalized)
                or any(len(group.intersection(normalized)) > 1
                       for group in semantic_header_groups)):
            index += 2
            while index < len(lines) and lines[index].lstrip().startswith("|"):
                line = lines[index]
                rejected.append({"project": project, "plan": plan["id"], "source": plan["path"],
                                 "line": index + 1, "row_digest": _digest(line.encode("utf-8")),
                                 "reason": "ambiguous_table_header"})
                index += 1
            continue
        valid_separator = (len(separator) == len(headers)
                           and all(re.fullmatch(r":?-{3,}:?", value) for value in separator))
        if not valid_separator:
            index += 2
            while index < len(lines) and lines[index].lstrip().startswith("|"):
                line = lines[index]
                rejected.append({"project": project, "plan": plan["id"], "source": plan["path"],
                                 "line": index + 1, "row_digest": _digest(line.encode("utf-8")),
                                 "reason": "invalid_table_separator"})
                index += 1
            continue
        index += 2
        while index < len(lines) and lines[index].lstrip().startswith("|"):
            line = lines[index]
            cells = _table_cells(line)
            reason = None
            if len(cells) != len(headers):
                reason = "column_count_mismatch"
            else:
                fields = dict(zip(normalized, cells))
                task_id = fields[task_column].strip("*` ")
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}", task_id):
                    reason = "invalid_task_id"
                else:
                    needs = next((fields[key] for key in ("needs", "depends", "dependencies",
                                                           "blockingdependencies", "blockers")
                                  if key in fields), "—")
                    owner = next((fields[key] for key in ("owner", "lead", "accountable")
                                  if key in fields), "unknown")
                    status = next((fields[key] for key in ("state", "status") if key in fields), "unknown")
                    detail = next((fields[key] for key in ("deliverableandacceptance",
                                                           "deliverableandexitcheck", "deliverable",
                                                           "workanddeliverable", "work", "milestone", "task",
                                                           "ownerandproofrequired")
                                   if key in fields), " | ".join(cells[1:]))
                    deps = [] if needs.strip() in {"—", "-", ""} else [
                        value.strip() for value in re.split(r"[,;]", needs) if value.strip()]
                    rows.append({"id": f"{project}:{plan['id']}:{task_id}", "project": project,
                                 "plan": plan["id"], "local_id": task_id, "status": status,
                                 "needs": deps, "owner": owner, "summary": detail,
                                 "source": plan["path"], "line": index + 1})
            if reason:
                rejected.append({"project": project, "plan": plan["id"], "source": plan["path"],
                                 "line": index + 1, "row_digest": _digest(line.encode("utf-8")),
                                 "reason": reason})
            index += 1
    return rows, rejected


def load(manifest_path: str | Path, *, allowed_projects: set[str] | None = None) -> dict[str, Any]:
    """Load a deterministic graph, restricting project scope before member reads."""
    path = Path(manifest_path).expanduser().resolve()
    try:
        raw = json.loads(_read(path.parent, path, MAX_MANIFEST_BYTES),
                         object_pairs_hook=_unique_json_object)
    except (OSError, ValueError, UnicodeError) as exc:
        return {"ok": False, "error": f"cannot read portfolio manifest: {type(exc).__name__}: {exc}",
                "members": [], "tasks": [], "edges": []}
    if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("members"), list):
        return {"ok": False, "error": "expected version 1 manifest with members array",
                "members": [], "tasks": [], "edges": []}

    members: list[dict[str, Any]] = []
    tasks: list[dict[str, Any]] = []
    rejected_rows: list[dict[str, Any]] = []
    selected_members = [entry for entry in raw["members"]
                        if allowed_projects is None or
                        (isinstance(entry, dict) and entry.get("id") in allowed_projects)]
    member_id_counts: dict[str, int] = {}
    for entry in selected_members:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            member_id_counts[entry["id"]] = member_id_counts.get(entry["id"], 0) + 1
    duplicate_member_ids = {member_id for member_id, count in member_id_counts.items() if count > 1}
    authorized_ids = {entry.get("id") for entry in selected_members if isinstance(entry, dict)}
    for entry in selected_members:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"].strip():
            members.append({"id": None, "state": "invalid", "reason": "member requires a non-empty id"})
            continue
        member_id = entry["id"]
        if not _valid_namespace_id(member_id):
            members.append({"id": member_id, "root": None, "revision": entry.get("revision"),
                            "observed": {"state": "unavailable"}, "state": "invalid",
                            "plans": [], "omissions": [],
                            "reason": "member id is not a safe qualified namespace component"})
            continue
        if member_id in duplicate_member_ids:
            members.append({"id": member_id, "root": None, "revision": entry.get("revision"),
                            "observed": {"state": "ambiguous"}, "state": "invalid",
                            "plans": [], "omissions": [], "reason": "duplicate member id"})
            continue
        root_value = entry.get("root")
        root = Path(root_value).expanduser() if isinstance(root_value, str) else None
        if root is not None and not root.is_absolute():
            root = path.parent / root
        root = root.resolve() if root is not None else None
        plans = entry.get("plans", [])
        observed = _git_state(root, entry.get("revision")) if root is not None else {"state": "unavailable"}
        member = {"id": member_id, "root": str(root) if root else None,
                  "revision": entry.get("revision"), "observed": observed,
                  "state": "ready", "plans": [], "omissions": []}
        if root is None or not isinstance(plans, list):
            member.update(state="invalid", reason="root and plans array are required")
            members.append(member)
            continue
        plan_id_counts: dict[str, int] = {}
        for plan in plans:
            if isinstance(plan, dict) and isinstance(plan.get("id"), str):
                plan_id_counts[plan["id"]] = plan_id_counts.get(plan["id"], 0) + 1
        for plan in plans:
            if not isinstance(plan, dict) or not isinstance(plan.get("id"), str) or not isinstance(plan.get("path"), str):
                member["omissions"].append({"state": "invalid", "reason": "plan requires id and path"})
                continue
            if not _valid_namespace_id(plan["id"]):
                member["omissions"].append({"id": plan["id"], "state": "invalid",
                                            "reason": "plan id is not a safe qualified namespace component"})
                continue
            if plan_id_counts[plan["id"]] > 1:
                member["omissions"].append({"id": plan["id"], "state": "invalid",
                                            "reason": "duplicate plan id"})
                continue
            plan_path = Path(plan["path"])
            candidate = (root / plan_path).resolve() if not plan_path.is_absolute() else plan_path.resolve()
            try:
                candidate.relative_to(root)
            except ValueError:
                member["omissions"].append({"id": plan["id"], "state": "denied", "reason": "plan path escapes declared member root"})
                continue
            try:
                content_bytes = _read(root, candidate, MAX_PLAN_BYTES)
                content = content_bytes.decode("utf-8")
            except (OSError, ValueError, UnicodeError) as exc:
                member["omissions"].append({"id": plan["id"], "path": str(candidate),
                                            "state": "missing_or_unreadable", "reason": type(exc).__name__})
                continue
            plan_item = {"id": plan["id"], "path": str(candidate), "digest": _digest(content_bytes)}
            member["plans"].append(plan_item)
            parsed_tasks, rejected = _parse_plan(member_id, plan, content)
            plan_item["task_count"] = len(parsed_tasks)
            plan_item["coverage_state"] = "tasks_imported" if parsed_tasks else "no_tasks_recognized"
            tasks.extend(parsed_tasks)
            rejected_rows.extend(rejected)
        if member["omissions"]:
            member["state"] = "partial"
        members.append(member)

    by_scope: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for task in tasks:
        by_scope.setdefault((task["project"], task["plan"], task["local_id"]), []).append(task)
    id_counts: dict[str, int] = {}
    for task in tasks:
        id_counts[task["id"]] = id_counts.get(task["id"], 0) + 1
    ambiguous_task_ids = sorted(task_id for task_id, count in id_counts.items() if count > 1)
    for task in tasks:
        if task["id"] in ambiguous_task_ids:
            task["identity_state"] = "ambiguous"
    edges: list[dict[str, str]] = []
    rejected_links: list[dict[str, Any]] = []
    links_value = raw.get("links", [])
    if not isinstance(links_value, list) and allowed_projects is None:
        rejected_links.append({
            "index": None,
            "row_digest": _digest(json.dumps(
                links_value, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, default=str).encode("ascii")),
            "reason": "impact_links_must_be_array",
        })
    for task in tasks:
        for dep in task["needs"]:
            targets = by_scope.get((task["project"], task["plan"], dep), [])
            if len(targets) != 1 or task["id"] in ambiguous_task_ids:
                task.setdefault("unknown_dependencies", []).append(dep)
            else:
                edges.append({"from": task["id"], "to": targets[0]["id"], "kind": "depends_on"})
    task_ids = {task["id"] for task in tasks if id_counts[task["id"]] == 1}
    for index, relation in enumerate(links_value if isinstance(links_value, list) else []):
        if not isinstance(relation, dict) or relation.get("kind") != "impacts":
            continue
        source, target = relation.get("from"), relation.get("to")
        if allowed_projects is not None:
            if not isinstance(source, str) or source.split(":", 1)[0] not in authorized_ids:
                continue
            if not isinstance(target, str) or target.split(":", 1)[0] not in authorized_ids:
                continue
        if not isinstance(source, str) or not isinstance(target, str):
            rejected_links.append({
                "index": index,
                "row_digest": _digest(json.dumps(
                    relation, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=True).encode("ascii")),
                "reason": "impact_endpoints_must_be_strings",
            })
            continue
        source_project = source.split(":", 1)[0] if isinstance(source, str) else None
        target_project = target.split(":", 1)[0] if isinstance(target, str) else None
        if allowed_projects is not None and ({source_project, target_project} - authorized_ids):
            continue
        if source not in task_ids or target not in task_ids:
            edges.append({"kind": "impacts", "from": source, "to": target,
                          "state": "unresolved"})
            continue
        edges.append({"from": source, "to": target, "kind": "impacts", "state": "declared"})
    member_by_id = {member["id"]: member for member in members if isinstance(member.get("id"), str)}
    source_heads = {member_id: member.get("observed", {}).get("head")
                    for member_id, member in member_by_id.items()}
    ci_value = raw.get("ci", [])
    rejected_ci: list[dict[str, Any]] = []
    if not isinstance(ci_value, list) and allowed_projects is None:
        rejected_ci.append({
            "index": None,
            "row_digest": _digest(json.dumps(
                ci_value, sort_keys=True, separators=(",", ":"),
                ensure_ascii=True, default=str).encode("ascii")),
            "reason": "ci_receipts_must_be_array",
        })
    if isinstance(ci_value, list):
        task_ids = {task["id"] for task in tasks}
        for index, row in enumerate(ci_value):
            if isinstance(row, dict) and isinstance(row.get("task"), str):
                if allowed_projects is not None and row["task"].split(":", 1)[0] not in authorized_ids:
                    continue
                if row["task"] in task_ids:
                    continue
            elif allowed_projects is not None:
                continue
            rejected_ci.append({
                "index": index,
                "row_digest": _digest(json.dumps(
                    row, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=True, default=str).encode("ascii")),
                "reason": "invalid_ci_receipt_row",
            })
    evidence = _ci_evidence(ci_value, tasks, source_heads)
    for task in tasks:
        member = member_by_id.get(task["project"], {})
        observed = member.get("observed", {})
        declared_revision = member.get("revision")
        if member.get("state") != "ready":
            task["source_revision_state"] = "partial"
        elif not isinstance(declared_revision, str):
            task["source_revision_state"] = "unpinned"
        elif observed.get("state") == "unavailable":
            task["source_revision_state"] = "unavailable"
        elif observed.get("declared_revision_matches") is not True:
            task["source_revision_state"] = "stale"
        elif observed.get("state") == "dirty":
            task["source_revision_state"] = "dirty"
        else:
            task["source_revision_state"] = "current"
    cycles = _cycles(tasks, edges)
    for task in tasks:
        task["ci"] = evidence.get(task["id"], {"state": "unknown", "reason": "no CI receipt supplied"})
        deps = [edge["to"] for edge in edges if edge.get("kind") == "depends_on" and edge["from"] == task["id"]]
        dep_rows = [row for row in tasks if row["id"] in deps]
        blockers = [row["id"] for row in dep_rows
                    if (not row["status"].casefold().startswith(("done", "complete"))
                        or row.get("ci", {}).get("state") != "passed"
                        or row.get("source_revision_state") != "current")]
        blockers.extend(task.get("unknown_dependencies", []))
        task["blockers"] = blockers
        task["readiness"] = ("unknown" if task.get("identity_state") == "ambiguous" else
                             "blocked" if blockers else
                             "unknown" if task["source_revision_state"] != "current" else
                             "unknown" if task["ci"]["state"] in {"stale", "unknown", "failed"} else
                             "verified_done" if task["status"].casefold().startswith(("done", "complete")) and task["ci"]["state"] == "passed" else
                             "unblocked_unknown")
    critical = (_critical_path(tasks, edges, cycles) if not ambiguous_task_ids else
                {"state": "unknown", "reason": "duplicate qualified task IDs prevent unambiguous ordering"})
    if allowed_projects is None:
        manifest_digest = _digest(_read(path.parent, path, MAX_MANIFEST_BYTES))
    else:
        visible_links = [relation for relation in raw.get("links", [])
                         if isinstance(relation, dict)
                         and isinstance(relation.get("from"), str)
                         and isinstance(relation.get("to"), str)
                         and relation["from"].split(":", 1)[0] in authorized_ids
                         and relation["to"].split(":", 1)[0] in authorized_ids]
        visible_ci = [row for row in raw.get("ci", [])
                      if isinstance(row, dict) and isinstance(row.get("task"), str)
                      and row["task"].split(":", 1)[0] in authorized_ids]
        visible_manifest = {"version": raw["version"], "members": selected_members,
                            "links": visible_links, "ci": visible_ci}
        manifest_digest = _digest(json.dumps(visible_manifest, sort_keys=True,
                                             separators=(",", ":")).encode("utf-8"))
    source_vector = [{"id": member["id"], "declared": member.get("revision"),
                      "observed": member.get("observed", {}).get("head"),
                      "dirty_digest": member.get("observed", {}).get("dirty_digest"),
                      "plans": [plan["digest"] for plan in member["plans"]]}
                     for member in members]
    snapshot_ci = {task_id: {key: value for key, value in row.items() if key != "age_seconds"}
                   for task_id, row in evidence.items()}
    snapshot_digest = _digest(json.dumps({"manifest": manifest_digest, "sources": source_vector,
                                         "ci": snapshot_ci}, sort_keys=True,
                                        separators=(",", ":")).encode())
    return {"ok": True, "schema": "ozagia.portfolio.v1", "manifest": str(path),
            "manifest_digest": manifest_digest, "source_vector": source_vector,
            "snapshot_digest": snapshot_digest,
            "members": members, "tasks": tasks, "edges": edges, "cycles": cycles,
            "rejected_rows": rejected_rows, "rejected_links": rejected_links,
            "rejected_ci": rejected_ci, "ci_evidence": evidence,
            "critical_path": critical,
            "counts": {"members": len(members),                        "plans": sum(len(m["plans"]) for m in members),
                       "plans_without_tasks": sum(
                           plan.get("task_count") == 0
                           for member in members for plan in member.get("plans", [])),
                       "tasks": len(tasks), "edges": len(edges),
                       "rejected_rows": len(rejected_rows),
                       "rejected_links": len(rejected_links),
                       "rejected_ci": len(rejected_ci),
                       "omissions": sum(len(m["omissions"]) for m in members),
                       "unresolved_links": sum(edge.get("state") == "unresolved" for edge in edges),
                       "stale_ci": sum(task["ci"]["state"] == "stale" for task in tasks),
                       "unknown_ci": sum(task["ci"]["state"] == "unknown" for task in tasks),
                       "ambiguous_task_ids": len(ambiguous_task_ids)}}



def _ci_evidence(records: Any, tasks: list[dict[str, Any]],
                 source_heads: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Project only revision-matched, in-window CI receipts; absence is unknown."""
    by_id = {task["id"]: task for task in tasks}
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(records, list):
        return result
    for row in records:
        if not isinstance(row, dict) or not isinstance(row.get("task"), str):
            continue
        task = by_id.get(row["task"])
        if task is None:
            continue
        if row["task"] in result:
            result[row["task"]] = {"state": "unknown", "reason": "multiple CI receipts for task"}
            continue
        revision = row.get("revision")
        observed_revision = row.get("observed_revision")
        observed_at = row.get("observed_at")
        max_age = row.get("max_age_seconds")
        if (not isinstance(revision, str) or not revision
                or not isinstance(observed_revision, str) or not observed_revision
                or not isinstance(observed_at, str) or not isinstance(max_age, int)
                or isinstance(max_age, bool) or not 0 < max_age <= 31_536_000):
            result[row["task"]] = {"state": "unknown", "reason": "invalid CI receipt metadata"}
            continue
        try:
            timestamp = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                raise ValueError
        except ValueError:
            result[row["task"]] = {"state": "unknown", "reason": "invalid CI timestamp"}
            continue
        age = (datetime.now(timezone.utc) - timestamp.astimezone(timezone.utc)).total_seconds()
        state = row.get("state") if row.get("state") in {"passed", "failed"} else "unknown"
        current_head = source_heads.get(task["project"])
        if (age < 0 or revision != observed_revision or age > max_age
                or not isinstance(current_head, str) or observed_revision != current_head):
            state = "stale"
        result[row["task"]] = {"state": state, "revision": revision,
                                "observed_revision": observed_revision,
                                "observed_at": timestamp.astimezone(timezone.utc).isoformat(),
                                "max_age_seconds": max_age}
    return result

def _critical_path(tasks: list[dict[str, Any]], edges: list[dict[str, Any]],
                   cycles: list[list[str]]) -> dict[str, Any]:
    if cycles:
        return {"state": "unknown", "reason": "dependency cycle prevents ordering"}
    prerequisites: dict[str, list[str]] = {task["id"]: [] for task in tasks}
    dependents: dict[str, list[str]] = {task["id"]: [] for task in tasks}
    indegree = {task["id"]: 0 for task in tasks}
    for edge in edges:
        if edge.get("kind") != "depends_on":
            continue
        source, target = edge.get("from"), edge.get("to")
        if (edge.get("state") == "unresolved"
                or source not in indegree or target not in indegree):
            continue
        prerequisites[source].append(target)
        dependents[target].append(source)
        indegree[source] += 1
    queue = sorted(node for node, count in indegree.items() if count == 0)
    lengths = {node: 1 for node in queue}
    previous: dict[str, str] = {}
    visited = 0
    while queue:
        node = queue.pop(0)
        visited += 1
        for child in sorted(dependents[node]):
            candidate = lengths[node] + 1
            if candidate > lengths.get(child, 0):
                lengths[child] = candidate
                previous[child] = node
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
                queue.sort()
    if visited != len(indegree):
        return {"state": "unknown", "reason": "dependency ordering incomplete"}
    endpoint = max(lengths, key=lambda node: (lengths[node], node), default=None)
    path: list[str] = []
    while endpoint is not None:
        path.append(endpoint)
        endpoint = previous.get(endpoint)
    path.reverse()
    unresolved = any(task.get("unknown_dependencies") for task in tasks) or any(
        edge.get("kind") == "depends_on"
        and (edge.get("state") == "unresolved"
             or edge.get("from") not in indegree
             or edge.get("to") not in indegree)
        for edge in edges
    )
    return {"state": "partial" if unresolved else "complete", "tasks": path,
            "length": len(path), "unresolved_dependencies": unresolved}


def _git_state(root: Path, declared_revision: Any) -> dict[str, Any]:
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                              check=True, capture_output=True, text=True, timeout=2).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"],
                               check=True, capture_output=True, text=True, timeout=3).stdout
        diff = subprocess.run(["git", "-C", str(root), "diff", "HEAD", "--binary"],
                              check=True, capture_output=True, timeout=5).stdout
        untracked = subprocess.run(["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "-z"],
                                   check=True, capture_output=True, timeout=5).stdout
        hasher = hashlib.sha256(dirty.encode("utf-8") + diff)
        for name in filter(None, untracked.split(b"\0")):
            try:
                rel = name.decode("utf-8")
                data = bounded_read.read_bytes(root, root / rel, 8 * 1024 * 1024)
            except (OSError, UnicodeError, ValueError):
                hasher.update(name + b"\0unreadable")
            else:
                hasher.update(name + b"\0" + data)
        return {"state": "dirty" if dirty else "clean", "head": head,
                "dirty_digest": hasher.hexdigest(),
                "dirty_entries": len(dirty.splitlines()),
                "declared_revision_matches": head == declared_revision
                    if isinstance(declared_revision, str) else None}
    except (OSError, subprocess.SubprocessError):
        return {"state": "unavailable"}



def _cycles(tasks: list[dict[str, Any]], edges: list[dict[str, str]]) -> list[list[str]]:
    adjacency: dict[str, list[str]] = {task["id"]: [] for task in tasks}
    for edge in edges:
        if edge.get("kind") != "depends_on" or edge.get("state") == "unresolved":
            continue
        if edge["from"] in adjacency and edge["to"] in adjacency:
            adjacency[edge["from"]].append(edge["to"])
    state: dict[str, int] = {}
    active: list[str] = []
    active_positions: dict[str, int] = {}
    found: set[tuple[str, ...]] = set()
    for start in adjacency:
        if state.get(start, 0) != 0:
            continue
        state[start] = 1
        active_positions[start] = len(active)
        active.append(start)
        frames = [(start, iter(adjacency[start]))]
        while frames:
            node, targets = frames[-1]
            target = next(targets, None)
            if target is None:
                frames.pop()
                active.pop()
                active_positions.pop(node)
                state[node] = 2
            elif state.get(target, 0) == 0:
                state[target] = 1
                active_positions[target] = len(active)
                active.append(target)
                frames.append((target, iter(adjacency[target])))
            elif state[target] == 1:
                cycle = active[active_positions[target]:]
                found.add(tuple(sorted(cycle)))
    return [list(cycle) for cycle in sorted(found)]


def brief(graph: dict[str, Any], task_id: str) -> dict[str, Any]:
    matches = [item for item in graph.get("tasks", []) if item["id"] == task_id]
    if not matches:
        return {"ok": False, "error": f"unknown task: {task_id}"}
    if len(matches) > 1:
        return {"ok": False, "error": f"ambiguous task ID: {task_id}"}
    task = matches[0]
    blockers = task.get("blockers", [])
    consumers = sorted(row["id"] for row in graph["tasks"]
                       if task["local_id"] in row.get("needs", [])
                       and row["project"] == task["project"] and row["plan"] == task["plan"])
    if any(left == right for left, right in zip(consumers, consumers[1:])):
        raise ValueError("brief consumers contain ambiguous task ID")
    impact_consumers = sorted(row["id"] for row in impact(graph, task_id)["consumers"])
    return {"ok": True, "snapshot": graph.get("snapshot_digest"), "task": task,
            "blockers": blockers, "consumers": consumers, "impact_consumers": impact_consumers,
            "unknown_dependencies": task.get("unknown_dependencies", []),
            "source_links": [{"path": task["source"], "line": task["line"]}]}



def _unicode_lower(text: str) -> str:
    """Match Rust `char::to_lowercase` without context-sensitive casing."""
    return "".join(char.lower() for char in text)


def impact(graph: dict[str, Any], query: str) -> dict[str, Any]:
    tasks = graph.get("tasks", [])
    exact = [task for task in tasks if task["id"] == query]
    if exact:
        matched = exact
    else:
        terms = [_unicode_lower(term) for term in re.findall(r"[\w.-]+", query)
                 if any(char.isalnum() or char == "_" for char in term)]
        if not terms:
            raise ValueError("impact query must contain at least one searchable term")
        matched = [task for task in tasks
                   if all(term in _unicode_lower(task["summary"] + " " + task["local_id"] + " " + task["plan"])
                          for term in terms)]
    dependency_edges: set[tuple[str, str]] = set()
    for edge in graph.get("edges", []):
        if edge.get("kind") != "depends_on":
            continue
        if edge.get("state", "") not in {"", "declared", "resolved", "unresolved"}:
            raise ValueError("unsupported dependency edge state")
        pair = (edge.get("from"), edge.get("to"))
        if pair in dependency_edges:
            raise ValueError("duplicate dependency edge")
        dependency_edges.add(pair)
    id_counts: dict[str, int] = {}
    for task in graph.get("tasks", []):
        id_counts[task["id"]] = id_counts.get(task["id"], 0) + 1
    ambiguous = {task_id for task_id, count in id_counts.items() if count > 1}
    if any(task["id"] in ambiguous for task in matched):
        raise ValueError("impact match has ambiguous task ID")
    ids = {task["id"] for task in matched}
    adjacency: dict[str, list[str]] = {}
    for edge in graph.get("edges", []):
        if edge["kind"] == "depends_on" and edge.get("state") != "unresolved":
            adjacency.setdefault(edge["to"], []).append(edge["from"])
        elif edge["kind"] == "impacts" and edge.get("state") == "declared":
            adjacency.setdefault(edge["from"], []).append(edge["to"])
    affected: set[str] = set()
    pending = list(ids)
    while pending:
        current = pending.pop()
        for target in adjacency.get(current, []):
            if target not in affected and target not in ids:
                affected.add(target)
                pending.append(target)
    for task in matched:
        affected.update(row["id"] for row in graph.get("tasks", [])
                        if row["project"] == task["project"] and row["plan"] == task["plan"]
                        and task["local_id"] in row.get("needs", []))
    if affected & ambiguous:
        raise ValueError("impact traversal reaches ambiguous task ID")
    return {"ok": True, "query": query, "matched": matched,
            "consumers": [task for task in graph.get("tasks", []) if task["id"] in affected],
            "snapshot": graph.get("snapshot_digest")}


__all__ = ["load", "brief", "impact"]
