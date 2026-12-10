"""Read and resolve the explicitly supplied organisation manifest (TOML v1).

The root requires ``schema_version = 1``. All named tables below are optional;
entries are keyed by case-sensitive IDs up to 256 characters (ASCII
alphanumerics, ``_``, ``.``, ``-`` and slash-separated namespaces; quote keys
containing dots or slashes).
Each entry accepts an optional display ``name``. Other fields are:

* ``[organisations.acme]``: ``profiles``, ``policies`` (arrays of IDs).
* ``[units.tools]``: required ``organisation`` ID; optional ``parent`` unit
  ID in that organisation, ``profiles``, ``policies`` (arrays of IDs).
* ``[project_types.cli]``: optional ``profiles`` (array of IDs).
* ``[teams.devtools]`` and ``[principals.alex]``: optional ``organisation`` ID.
* ``[repositories.mono]``: optional ``locator`` (inert string).
* ``[profiles.cli-defaults]``: optional ``version`` (string, default "1"),
  ``project_type`` selector, ``settings`` table and ``remove_stages`` (IDs).
* ``[policies.integrity]``: required ``organisation`` ID (declared authority),
  ``gate`` ID and ``requirement`` text; optional ``project_type`` selector,
  ``scope`` (string, default "project") and ``version`` (string, default "1").
  A policy applies only when selected by its declared organisation or a unit
  of that organisation. Scope labels group gates; this resolver does not
  evaluate request intent against those labels.
* ``[projects.ledger]``: optional ``organisation``, ``unit``, ``project_type``,
  ``owner`` (team ID) and ``owner_principal`` (principal ID); ``affiliations`` (organisation IDs), ``capabilities``
  (IDs), ``profiles`` (IDs), ``settings`` and ``remove_stages`` as for profiles;
  ``lifecycle`` ("planned" by default, "maintained" or "archived"); ``roles`` such as
  ``[{team = "devtools", role = "release-steward", scope = "release", exclusive = true}]``;
  ``repositories`` such as ``[{repository = "mono", role = "primary", scope = "packages/ledger"}]``.
  Role and repository scopes are inert labels (default "project" and "repository"
  respectively); role exclusivity defaults to false. Each role declares exactly
  one of ``team`` or ``principal``. Both owner fields assign the exclusive
  ``owner`` role at ``project`` scope; different explicit owners conflict.

IDs are unique per table. Unknown fields and malformed values are rejected;
broken relationships in the selected scope are diagnosed during resolution.
Each settings key is replaced as a whole, except ``settings.stages``, a table
keyed by stage ID. Stages are replaced by ID or removed by ``remove_stages``.
``settings.owner`` is a suggested team ID. It never creates a responsibility
assignment. The report keeps this suggestion and the explicit owner separate.
Built-ins, organisation and outer-to-inner unit baselines, then the nearest
scope with applicable type profiles, then explicit project choices take
precedence in that order. Project-type table profiles are the generic type
fallback. Profiles at the same layer are peers; disagreement leaves the item
unset unless a higher layer resolves it. Project settings outrank its profiles.

Only the selected project and its referenced relationships are projected.
Unknown project IDs describe planned projects. An explicitly supplied scope
can fill an unspecified field, but cannot reassign a declared project. The
unit selection requires an organisation. If the requested policy scope cannot
be resolved, ``requirements`` includes an unknown scope entry. The
caller supplies a trusted local file; pins describe the bytes read and do not
authenticate the author. The projection grants no permissions, reads no linked
files, and does not enter the technical dependency graph.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import tomllib
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ozagia.core.bounded_read import read_bytes

MAX_MANIFEST_BYTES = 256 * 1024
_ID = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*")
_TABLES = {
    "organisations": "organisation",
    "units": "unit",
    "project_types": "project_type",
    "teams": "team",
    "principals": "principal",
    "repositories": "repository",
    "profiles": "profile",
    "policies": "policy",
    "projects": "project",
}
_FIELDS = {
    "organisations": {"profiles": "ids", "policies": "ids"},
    "units": {"organisation": "id", "parent": "id", "profiles": "ids", "policies": "ids"},
    "project_types": {"profiles": "ids"},
    "teams": {"organisation": "id"},
    "principals": {"organisation": "id"},
    "repositories": {"locator": "text"},
    "profiles": {"version": "text", "project_type": "id", "settings": "settings",
                 "remove_stages": "ids"},
    "policies": {"organisation": "id", "gate": "id", "requirement": "text",
                 "project_type": "id", "scope": "text", "version": "text"},
    "projects": {"organisation": "id", "unit": "id", "project_type": "id", "owner": "id",
                 "owner_principal": "id",
                 "affiliations": "ids", "capabilities": "ids", "profiles": "ids",
                 "settings": "settings", "remove_stages": "ids", "lifecycle": "text",
                 "roles": "roles", "repositories": "repositories"},
}
_REQUIRED = {"units": {"organisation"}, "policies": {"organisation", "gate", "requirement"}}
_RECORDS = {
    "roles": {"team": "id", "principal": "id", "role": "id", "scope": "text", "exclusive": "boolean"},
    "repositories": {"repository": "id", "role": "id", "scope": "text"},
}
_BUILTIN = {"settings": {"check": "smoke", "release": "none"}}


class ManifestError(ValueError):
    """The local manifest could not be read or failed schema validation."""


@dataclass(frozen=True)
class Manifest:
    """A validated snapshot; ``digest`` is the SHA-256 of the original bytes."""

    path: Path
    digest: str
    _tables: dict[str, dict[str, dict[str, Any]]]


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _validate_json(value: Any, where: str, depth: int = 0) -> None:
    if depth > 32:
        raise ManifestError(f"{where}: settings exceed nesting limit")
    if isinstance(value, (dict, list)):
        children = value.values() if isinstance(value, dict) else value
        for child in children:
            _validate_json(child, where, depth + 1)
    elif not isinstance(value, (str, int, float, bool)) or (isinstance(value, float) and not math.isfinite(value)):
        raise ManifestError(f"{where}: settings must contain finite JSON values")


def _validate_table(value: Any, fields: dict[str, str], required: set[str], where: str) -> None:
    if not isinstance(value, dict):
        raise ManifestError(f"{where}: expected a table")
    unknown = sorted(value.keys() - fields.keys())
    missing = sorted(required - value.keys())
    if unknown:
        raise ManifestError(f"{where}: unknown fields: {', '.join(unknown)}")
    if missing:
        raise ManifestError(f"{where}: missing fields: {', '.join(missing)}")
    for key, item in value.items():
        _validate(item, fields[key], f"{where}.{key}")


def _validate(value: Any, kind: str, where: str) -> None:
    if kind == "id" and isinstance(value, str) and len(value) <= 256 and _ID.fullmatch(value):
        return
    if kind == "text" and isinstance(value, str) and value.strip():
        return
    if kind == "boolean" and isinstance(value, bool):
        return
    if kind == "ids" and isinstance(value, list):
        for item in value:
            _validate(item, "id", where)
        if len(set(value)) != len(value):
            raise ManifestError(f"{where}: duplicate IDs")
        return
    if kind in _RECORDS and isinstance(value, list):
        required = {"role"} if kind == "roles" else {"repository", "role"}
        for index, record in enumerate(value):
            locator = f"{where}[{index}]"
            _validate_table(record, _RECORDS[kind], required, locator)
            if kind == "roles" and len(record.keys() & {"team", "principal"}) != 1:
                raise ManifestError(f"{locator}: expected exactly one of team or principal")
        return
    if kind == "settings" and isinstance(value, dict):
        _validate_json(value, where)
        if "owner" in value:
            _validate(value["owner"], "id", f"{where}.owner")
        stages = value.get("stages", {})
        if not isinstance(stages, dict):
            raise ManifestError(f"{where}.stages: expected a table keyed by stage ID")
        for stage in stages:
            _validate(stage, "id", f"{where}.stages")
        return
    raise ManifestError(f"{where}: invalid {kind}")


def load(path: Path) -> Manifest:
    """Read v1 UTF-8 TOML from a bounded regular file without following symlinks."""
    path = path.absolute()
    try:
        raw = read_bytes(path.parent, path, MAX_MANIFEST_BYTES)
        data = tomllib.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise ManifestError(f"{path}: {exc}") from exc
    if type(data.get("schema_version")) is not int or data.pop("schema_version") != 1:
        raise ManifestError(f"{path}: expected schema_version = 1")
    unknown = sorted(data.keys() - _TABLES.keys())
    if unknown:
        raise ManifestError(f"{path}: unknown tables: {', '.join(unknown)}")
    try:
        for table, entries in data.items():
            if not isinstance(entries, dict):
                raise ManifestError(f"{table}: expected a table of named entries")
            fields = {"name": "text", **_FIELDS[table]}
            required = _REQUIRED.get(table, set())
            for key, entry in entries.items():
                where = f"{table}.{key}"
                _validate(key, "id", where)
                _validate_table(entry, fields, required, where)
                if table == "projects" and entry.get("lifecycle", "planned") not in (
                    "planned", "maintained", "archived"
                ):
                    raise ManifestError(f"{where}.lifecycle: expected planned, maintained, or archived")
    except ManifestError as exc:
        raise ManifestError(f"{path}: {exc}") from exc
    return Manifest(path, hashlib.sha256(raw).hexdigest(), data)


class _Projection:
    def __init__(self, manifest: Manifest | None) -> None:
        self.tables = manifest._tables if manifest else {}
        self.pin = None
        if manifest is not None:
            self.pin = {"schema_version": 1, "path": str(manifest.path), "digest": manifest.digest}
        self.nodes: dict[str, dict] = {}
        self.edges: dict[str, dict] = {}
        self.diagnostics: list[dict] = []
        self.conflicts: list[dict] = []

    def source(self, locator: str, record: dict | None = None, *, kind: str = "manifest") -> dict:
        source = {"kind": kind, "locator": locator}
        if kind == "manifest" and self.pin:
            source.update(path=self.pin["path"], digest=self.pin["digest"])
        if record is not None:
            source["record_digest"] = hashlib.sha256(_json(record).encode()).hexdigest()
            if kind != "manifest":
                source["digest"] = source["record_digest"]
        return source

    def lookup(self, table: str, key: str) -> dict | None:
        return self.tables.get(table, {}).get(key)

    def missing(self, table: str, key: str, source: dict) -> None:
        self.diagnostics.append({"code": "unknown_reference", "reference": f"{_TABLES[table]}:{key}",
                                 "source": source})

    def node(self, table: str, key: str) -> str:
        kind = _TABLES[table]
        identifier = f"{kind}:{key}"
        if identifier not in self.nodes:
            record = self.tables[table][key]
            metadata = {field: record[field] for field in
                        ("name", "locator", "lifecycle", "capabilities") if field in record}
            if table in {"profiles", "policies"}:
                metadata["version"] = record.get("version", "1")
            if table == "projects":
                metadata.setdefault("lifecycle", "planned")
            self.nodes[identifier] = {"id": identifier, "kind": kind, "key": key, **metadata,
                                      "source": self.source(f"{table}.{key}", record)}
        return identifier

    def edge(self, relation: str, origin: str, target: str, source: dict, *,
             scope: str = "project", status: str = "asserted", **details: Any) -> None:
        identity = _json([relation, origin, target, scope, details.get("role")])
        edge = self.edges.setdefault(identity, {
            "id": hashlib.sha256(identity.encode()).hexdigest(), "kind": relation,
            "from": origin, "to": target, "scope": scope, "status": status,
            "freshness": "snapshot", "sources": [], **details,
        })
        if source not in edge["sources"]:
            edge["sources"].append(source)


def _selection(graph: _Projection, record: dict, source: dict, field: str, argument: str | None) -> tuple[str | None, dict]:
    declared = record.get(field)
    if declared is None and argument is not None:
        return argument, graph.source(field, {field: argument}, kind="request")
    if declared is not None and argument is not None and declared != argument:
        graph.conflicts.append({"code": "selection_conflict", "field": field, "declared": declared,
                                "requested": argument, "source": source, "resolved": False})
    return declared, source


def _units(graph: _Projection, unit: str | None, organisation: str, source: dict) -> list[str]:
    chain: list[str] = []
    visited: set[str] = set()
    while unit is not None:
        if unit in visited:
            graph.conflicts.append({"code": "unit_cycle", "units": [*chain, unit], "source": source,
                                    "resolved": False})
            return []
        record = graph.lookup("units", unit)
        if record is None:
            graph.missing("units", unit, source)
            return []
        if record["organisation"] != organisation:
            graph.conflicts.append({"code": "unit_organisation_mismatch", "unit": unit,
                                    "organisation": organisation, "resolved": False, "source": source})
            return []
        chain.append(unit)
        visited.add(unit)
        source = graph.source(f"units.{unit}.parent")
        unit = record.get("parent")
    return list(reversed(chain))


def _profiles(graph: _Projection, node: str, record: dict, source: dict, project_type: str | None,
              *, mode: str) -> tuple[list[tuple[dict, dict]], list[tuple[dict, dict]]]:
    baseline, typed = [], []
    for key in sorted(record.get("profiles", [])):
        profile = graph.lookup("profiles", key)
        if profile is None:
            graph.missing("profiles", key, source)
            continue
        selector = profile.get("project_type")
        if selector is not None and graph.lookup("project_types", selector) is None:
            graph.missing("project_types", selector, graph.source(f"profiles.{key}.project_type"))
            continue
        if selector is not None and selector != project_type:
            continue
        profile_source = graph.source(f"profiles.{key}", profile)
        profile_source["version"] = profile.get("version", "1")
        graph.edge("applies_profile" if mode == "explicit" else "offers_profile", node,
                   graph.node("profiles", key), source)
        layer = typed if selector is not None and mode == "baseline" else baseline
        layer.append((profile, profile_source))
    return baseline, typed


def _settings(graph: _Projection, layers: list[list[tuple[dict, dict]]],
              shadowed_ranks: set[int]) -> tuple[dict, dict]:
    candidates: dict[tuple[str, ...], list[dict]] = {}
    for rank, layer in enumerate(layers):
        for record, source in layer:
            settings = record.get("settings", {})
            for key, value in settings.items():
                items = [(('stages', stage), item) for stage, item in value.items()] if key == "stages" else [((key,), value)]
                for setting, item in items:
                    candidates.setdefault(setting, []).append({"rank": rank, "value": item, "source": source})
            for stage in record.get("remove_stages", []):
                candidates.setdefault(("stages", stage), []).append({"rank": rank, "removed": True, "source": source})

    effective: dict = {}
    provenance: dict = {}
    for setting, history in sorted(candidates.items()):
        by_rank: dict[int, list[dict]] = {}
        for item in history:
            if item["rank"] in shadowed_ranks:
                item["shadowed"] = True
                continue
            by_rank.setdefault(item["rank"], []).append(item)
        rank = max(by_rank, default=-1)
        winners: dict[int, dict] = {}
        conflicts = []
        for layer_rank, peers in by_rank.items():
            values = {_json({key: value for key, value in peer.items() if key in {"value", "removed"}})
                      for peer in peers}
            if len(values) > 1:
                conflicts.append(peers)
            else:
                winners[layer_rank] = peers[0]
        winner = winners.get(rank)
        for peers in conflicts:
            graph.conflicts.append({"code": "setting_conflict", "setting": list(setting),
                                    "candidates": peers, "resolved": winner is not None})
        detail = {"status": "conflict" if by_rank else "shadowed", "history": history}
        if winner is not None:
            removed = winner.get("removed", False)
            detail.update(status="removed" if removed else "recommendation", source=winner["source"])
            if not removed:
                if len(setting) == 2:
                    effective.setdefault("stages", {})[setting[1]] = winner["value"]
                else:
                    effective[setting[0]] = winner["value"]
        if len(setting) == 2:
            provenance.setdefault("stages", {})[setting[1]] = detail
        else:
            provenance[setting[0]] = detail
    return effective, provenance


def _requirements(graph: _Projection, scopes: list[tuple[str, dict, dict]], organisation: str | None,
                  project_type: str | None) -> list[dict]:
    requirements: dict[str, dict] = {}
    for node, record, source in scopes:
        for key in sorted(record.get("policies", [])):
            policy = graph.lookup("policies", key)
            if policy is None:
                graph.missing("policies", key, source)
                requirements.setdefault(key, {"id": f"policy:{key}", "status": "unknown",
                                              "reason": "missing_policy", "sources": []})["sources"].append(source)
                continue
            policy_source = graph.source(f"policies.{key}", policy)
            valid_authority = policy["organisation"] == organisation
            selector = policy.get("project_type")
            scope = policy.get("scope", "project")
            status = "requirement"
            reason = None
            if not valid_authority:
                status, reason = "unknown", "policy_authority_mismatch"
                graph.conflicts.append({"code": reason, "policy": key, "organisation": organisation,
                                        "source": source, "resolved": False})
            elif selector is not None:
                if graph.lookup("project_types", selector) is None:
                    graph.missing("project_types", selector, policy_source)
                    status, reason = "unknown", "unknown_policy_project_type"
                elif project_type is None:
                    status, reason = "unknown", "project_type_undetermined"
                elif project_type != selector:
                    status = "not_applicable"
            identifier = graph.node("policies", key)
            if valid_authority:
                graph.edge("declares_policy", graph.node("organisations", organisation), identifier,
                           policy_source, scope=scope)
            if status == "requirement":
                graph.edge("requires_policy", node, identifier, source, scope=scope)
            detail = requirements.setdefault(key, {
                "id": identifier, "status": status, "gate": policy["gate"], "scope": scope,
                "authority": f"organisation:{policy['organisation']}", "requirement": policy["requirement"],
                "version": policy.get("version", "1"), "source": policy_source, "sources": [],
            })
            if reason is not None:
                detail["reason"] = reason
            detail["sources"].append(source)

    active: dict[tuple[str, str], list[dict]] = {}
    for item in requirements.values():
        if item["status"] == "requirement":
            active.setdefault((item["scope"], item["gate"]), []).append(item)
    for (scope, gate), items in sorted(active.items()):
        if len({item["requirement"] for item in items}) > 1:
            graph.conflicts.append({"code": "policy_conflict", "scope": scope, "gate": gate,
                                    "policies": sorted(item["id"] for item in items), "resolved": False})
            for item in items:
                item["status"] = "conflict"
    return [requirements[key] for key in sorted(requirements)]


def _unresolved_policy_scope(kind: str, key: str, source: dict) -> dict:
    return {"id": f"{kind}:{key}", "status": "unknown", "reason": "unresolved_policy_scope",
            "sources": [source]}


def _responsibility(graph: _Projection, node: str, record: dict, source: dict,
                    *, archived: bool) -> tuple[str | None, str | None]:
    groups: dict[tuple[str, str], dict[tuple[str, str], bool]] = {}
    assignments = list(record.get("roles", []))
    if "owner" in record:
        assignments.append({"team": record["owner"], "role": "owner", "exclusive": True})
    if "owner_principal" in record:
        assignments.append({"principal": record["owner_principal"], "role": "owner", "exclusive": True})
    for assignment in assignments:
        assignee = ("teams", assignment["team"]) if "team" in assignment else ("principals", assignment["principal"])
        group = groups.setdefault((assignment["role"], assignment.get("scope", "project")), {})
        group[assignee] = group.get(assignee, False) or assignment.get("exclusive", False)
    owner, owner_principal = None, None
    for (role, scope), assignees in sorted(groups.items()):
        project_owner = (role, scope) == ("owner", "project")
        ambiguous = len(assignees) > 1 and (any(assignees.values()) or project_owner)
        if ambiguous:
            graph.conflicts.append({"code": "responsibility_conflict", "role": role, "scope": scope,
                                    "assignees": sorted(f"{_TABLES[table]}:{key}" for table, key in assignees),
                                    "source": source, "resolved": False})
        for (table, key), exclusive in sorted(assignees.items()):
            assignee_record = graph.lookup(table, key)
            if assignee_record is None:
                graph.missing(table, key, source)
                continue
            target = _assignee_node(graph, table, key, assignee_record)
            status = "historical" if archived else "conflict" if ambiguous else "asserted"
            graph.edge("responsible_for", target, node, source, scope=scope, status=status,
                       role=role, exclusive=exclusive)
            if status == "asserted" and project_owner:
                if table == "teams":
                    owner = key
                else:
                    owner_principal = key
    return owner, owner_principal


def _assignee_node(graph: _Projection, table: str, key: str, record: dict) -> str:
    node = graph.node(table, key)
    if (organisation := record.get("organisation")) is not None:
        source = graph.source(f"{table}.{key}.organisation")
        if graph.lookup("organisations", organisation) is None:
            graph.missing("organisations", organisation, source)
        else:
            graph.edge("member_of", node, graph.node("organisations", organisation), source,
                       scope=_TABLES[table])
    return node


def _suggest_owner(graph: _Projection, node: str, effective: dict, provenance: dict,
                   *, archived: bool) -> str | None:
    if "owner" not in effective:
        return None
    team = effective["owner"]
    source = provenance["owner"]["source"]
    team_record = graph.lookup("teams", team)
    if team_record is None:
        graph.missing("teams", team, source)
        provenance["owner"]["status"] = "unknown"
    elif archived:
        provenance["owner"]["status"] = "historical"
    else:
        target = _assignee_node(graph, "teams", team, team_record)
        graph.edge("recommends_owner", node, target, source, status="recommended", role="owner")
        return team
    del effective["owner"]
    return None


def resolve(manifest: Manifest | None, *, project: str | None = None, organisation: str | None = None,
            unit: str | None = None, project_type: str | None = None) -> dict:
    """Return a deterministic JSON-compatible snapshot; ``None`` uses personal defaults."""
    for label, argument in (("project", project), ("organisation", organisation),
                            ("unit", unit), ("project_type", project_type)):
        if argument is not None:
            _validate(argument, "id", label)
    graph = _Projection(manifest)
    declared = graph.lookup("projects", project) if project is not None else None
    record = declared if declared is not None else {}
    if declared is not None:
        node = graph.node("projects", project)
        source = graph.nodes[node]["source"]
    else:
        node = f"project:{project}" if project is not None else "proposal:anonymous"
        source = graph.source("project", {"project": project}, kind="request")
        graph.nodes[node] = {"id": node, "kind": "project", "key": project,
                             "lifecycle": "planned", "source": source}
    archived = record.get("lifecycle") == "archived"
    organisation, org_source = _selection(graph, record, source, "organisation", organisation)
    unit, unit_source = _selection(graph, record, source, "unit", unit)
    project_type, type_source = _selection(graph, record, source, "project_type", project_type)

    scopes = []
    unresolved_scopes = []
    member = None
    if organisation is not None:
        org_record = graph.lookup("organisations", organisation)
        if org_record is None:
            graph.missing("organisations", organisation, org_source)
            unresolved_scopes.append(_unresolved_policy_scope("organisation", organisation, org_source))
        else:
            member = graph.node("organisations", organisation)
            scopes.append((member, org_record, graph.source(f"organisations.{organisation}", org_record)))
    if unit is not None:
        if member:
            units = _units(graph, unit, organisation, unit_source)
        else:
            units = []
            graph.diagnostics.append({"code": "unit_without_organisation", "unit": unit, "source": unit_source})
        if not units:
            unresolved_scopes.append(_unresolved_policy_scope("unit", unit, unit_source))
        for key in units:
            unit_node = graph.node("units", key)
            unit_record = graph.lookup("units", key)
            unit_record_source = graph.source(f"units.{key}", unit_record)
            graph.edge("contains_unit", member, unit_node, unit_record_source, scope="organisation")
            scopes.append((unit_node, unit_record, unit_record_source))
            member = unit_node
    if member:
        scope_source = unit_source if member.startswith("unit:") else org_source
        graph.edge("member_of", node, member, scope_source, scope="organisation",
                   status="historical" if archived else "asserted")

    layers = [[(_BUILTIN, graph.source("personal", _BUILTIN, kind="builtin"))]]
    generic_type = []
    if project_type is not None:
        type_record = graph.lookup("project_types", project_type)
        if type_record is None:
            graph.missing("project_types", project_type, type_source)
            project_type = None
        else:
            type_node = graph.node("project_types", project_type)
            graph.edge("classified_as", node, type_node, type_source)
            generic_type, _ = _profiles(graph, type_node, type_record,
                                        graph.source(f"project_types.{project_type}", type_record),
                                        project_type, mode="type")
    active_scopes = [] if archived else scopes
    type_layers = [generic_type] if generic_type else []
    for scope_node, scope_record, scope_source in active_scopes:
        baseline, typed = _profiles(graph, scope_node, scope_record, scope_source, project_type, mode="baseline")
        layers.append(baseline)
        if typed:
            type_layers.append(typed)
    explicit, _ = _profiles(graph, node, record, source, project_type, mode="explicit")
    shadowed_ranks = set(range(len(layers), len(layers) + len(type_layers) - 1))
    layers.extend([*type_layers, explicit, [(record, source)]])

    for key in sorted(record.get("affiliations", [])):
        if graph.lookup("organisations", key) is None:
            graph.missing("organisations", key, source)
        else:
            graph.edge("affiliated_with", node, graph.node("organisations", key), source,
                       scope="organisation", status="historical" if archived else "asserted")
    for use in sorted(record.get("repositories", []), key=_json):
        key = use["repository"]
        if graph.lookup("repositories", key) is None:
            graph.missing("repositories", key, source)
        else:
            graph.edge("uses_repository", node, graph.node("repositories", key), source,
                       scope=use.get("scope", "repository"), role=use["role"])

    owner, owner_principal = _responsibility(graph, node, record, source, archived=archived)
    effective, provenance = _settings(graph, layers, shadowed_ranks)
    suggested_owner = _suggest_owner(graph, node, effective, provenance, archived=archived)
    requirements = _requirements(graph, active_scopes, organisation, project_type)
    if not archived:
        requirements.extend(unresolved_scopes)
    return deepcopy({
        "manifest": graph.pin,
        "selection": {"project": node, "organisation": organisation, "unit": unit,
                      "project_type": project_type, "owner": owner, "owner_principal": owner_principal,
                      "suggested_owner": suggested_owner},
        "graph": {"nodes": [graph.nodes[key] for key in sorted(graph.nodes)],
                  "edges": [graph.edges[key] for key in sorted(graph.edges)]},
        "effective": effective, "requirements": requirements, "provenance": provenance,
        "conflicts": graph.conflicts, "diagnostics": graph.diagnostics,
    })
