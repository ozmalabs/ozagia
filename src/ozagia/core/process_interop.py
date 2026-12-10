"""Local, read-only interoperability reports for the process advisor.

Backstage input is one entity, an array of entities, or a YAML stream. Only
catalog metadata and supported entity relationships are mapped. Backstage and
host reports carry SHA-256 pins for the supplied bytes, without authenticating
the source or establishing authority.

Host evidence is JSON v1: ``{schema_version, project, manifest_digest,
observations}``. Each observation contains ``policy`` (a resolved policy ID),
``policy_digest`` (its source record's SHA-256), ``target`` (an exact host
locator label), ``enforced`` (a boolean assertion), ``observed_at`` and
``expires_at`` (timezone-aware timestamps). A matching observation is scoped
to its target and has no effect on the declared policy or permission to act.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from ozagia.core.bounded_read import read_bytes

MAX_INPUT_BYTES = 256 * 1024
MAX_ENTITIES = 512
_MAX_DEPTH = 24
_MAX_NODES = 20_000
_NAME = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*", re.ASCII | re.IGNORECASE)
_DIGEST = re.compile(r"[a-f0-9]{64}")
_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                        r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-5][0-9])")

# Required fields follow Backstage's core entity kinds. Optional fields carrying
# descriptive data are accepted, but don't create responsibility assignments.
_SPECS = {
    "component": ({"type", "lifecycle", "owner"}, {"system", "subcomponentOf", "providesApis",
                                                    "consumesApis", "dependsOn", "dependencyOf"}),
    "api": ({"type", "lifecycle", "owner", "definition"}, {"system"}),
    "resource": ({"type", "owner"}, {"system", "dependsOn", "dependencyOf"}),
    "system": ({"owner"}, {"domain", "type"}),
    "domain": ({"owner"}, {"subdomainOf", "type"}),
    "group": ({"type", "children"}, {"parent", "members", "profile"}),
    "user": ({"memberOf"}, {"profile"}),
    "location": ({"type"}, {"target", "targets"}),
}
_SINGLE_REFS = {"owner": "group", "system": "system", "subcomponentOf": "component",
                "domain": "domain", "subdomainOf": "domain", "parent": "group"}
_MANY_REFS = {"providesApis": "api", "consumesApis": "api", "dependsOn": "component",
              "dependencyOf": "component", "children": "group", "members": "user",
              "memberOf": "group"}
_REF_KINDS = {"owner": {"group", "user"}, "dependsOn": {"component", "resource"},
              "dependencyOf": {"component", "resource"}}
_LOCATION_ANNOTATIONS = {"backstage.io/managed-by-location", "backstage.io/managed-by-origin-location",
                         "backstage.io/source-location", "backstage.io/techdocs-ref"}


class InteropError(ValueError):
    """A supplied interoperability file could not be read or mapped."""


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _unique_pairs(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if not isinstance(key, str) or key in result:
            raise InteropError("expected unique string mapping keys")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise InteropError(f"non-finite number: {value}")


def _read_yaml(text: str) -> object:
    try:
        import yaml
    except ImportError as exc:
        raise InteropError("YAML input requires optional PyYAML; JSON is supported") from exc

    class DescriptorLoader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            return _unique_pairs(self.construct_pairs(node, deep=deep))

    # Inspect parser events before constructing nodes. No alias expansion,
    # custom constructors, include tags, or unbounded nesting are accepted.
    try:
        depth = 0
        for count, event in enumerate(yaml.parse(text, Loader=yaml.SafeLoader), start=1):
            if (isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None) is not None
                    or getattr(event, "tag", None) is not None):
                raise InteropError("YAML anchors, aliases, and explicit tags are unsupported")
            if isinstance(event, yaml.CollectionStartEvent):
                depth += 1
            elif isinstance(event, yaml.CollectionEndEvent):
                depth -= 1
            if depth > _MAX_DEPTH or count > _MAX_NODES:
                raise InteropError("YAML exceeds nesting or size limit")
        documents = list(yaml.load_all(text, Loader=DescriptorLoader))
        return documents[0] if len(documents) == 1 else documents
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        raise InteropError(f"invalid YAML{location}") from exc


def _bounded_data(data: object) -> None:
    pending = [(data, 0)]
    count = 0
    while pending:
        value, depth = pending.pop()
        count += 1
        if depth > _MAX_DEPTH or count > _MAX_NODES:
            raise InteropError("input exceeds nesting or size limit")
        if isinstance(value, (dict, list)):
            children = value.values() if isinstance(value, dict) else value
            pending.extend((child, depth + 1) for child in children)
        elif isinstance(value, float) and not math.isfinite(value):
            raise InteropError("input contains a non-finite number")


def _read_local(path: Path, *, yaml_allowed: bool = False) -> tuple[dict, object]:
    path = Path(path).absolute()
    try:
        raw = read_bytes(path.parent, path, MAX_INPUT_BYTES)
        text = raw.decode("utf-8")
        try:
            # JSON works independently of the suffix, including without PyYAML.
            data = json.loads(text, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
        except json.JSONDecodeError:
            if not yaml_allowed or path.suffix.lower() == ".json":
                raise
            data = _read_yaml(text)
        _bounded_data(data)
    except (OSError, ValueError, RecursionError) as exc:
        raise InteropError(f"{path}: {exc}") from exc
    return {"path": str(path), "digest": _digest(raw)}, data


def _fields(data: object, required: set[str], optional: set[str], where: str) -> dict:
    if not isinstance(data, dict):
        raise InteropError(f"{where}: expected a mapping")
    if data.keys() - required - optional:
        raise InteropError(f"{where}: unsupported fields")
    if missing := required - data.keys():
        raise InteropError(f"{where}: missing fields: {', '.join(sorted(missing))}")
    return data


def _text(value: object, where: str, *, limit: int = 4096) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise InteropError(f"{where}: expected nonempty text up to {limit} characters")
    return value


def _list(value: object, where: str) -> list:
    if not isinstance(value, list):
        raise InteropError(f"{where}: expected an array")
    return value


def _name(value: object, where: str) -> str:
    if not isinstance(value, str) or len(value) > 63 or not _NAME.fullmatch(value):
        raise InteropError(f"{where}: invalid Backstage name or namespace")
    return value.lower()


def _reference(value: object, field: str, kind: str, namespace: str) -> str:
    value = _text(value, field, limit=192)
    explicit_kind, separator, identity = value.partition(":")
    if separator:
        explicit_kind = _name(explicit_kind, field)
        if explicit_kind not in _REF_KINDS.get(field, {kind}):
            raise InteropError(f"{field}: unsupported reference kind")
        kind = explicit_kind
    else:
        identity = value
    explicit_namespace, separator, name = identity.partition("/")
    if separator:
        namespace = _name(explicit_namespace, field)
    else:
        name = identity
    return f"{kind}:{namespace}/{_name(name, field)}"


def _metadata(raw: object) -> dict:
    metadata = _fields(raw, {"name"}, {"namespace", "title", "description", "labels", "annotations",
                                        "tags", "links"}, "metadata")
    for field in ("title", "description"):
        if field in metadata:
            _text(metadata[field], f"metadata.{field}")
    for field in ("labels", "annotations"):
        if field in metadata:
            values = metadata[field]
            if not isinstance(values, dict) or any(not key or key.startswith("$") for key in values):
                raise InteropError(f"metadata.{field}: expected string mapping")
            if any(not isinstance(value, str) for value in values.values()):
                raise InteropError(f"metadata.{field}: expected string values")
    for tag in _list(metadata.get("tags", []), "metadata.tags"):
        _name(tag, "metadata.tags")
    return metadata


def _entity(raw: object) -> tuple[dict, list[dict]]:
    entity = _fields(raw, {"apiVersion", "kind", "metadata", "spec"}, set(), "entity")
    kind = _name(entity["kind"], "kind")
    if kind not in _SPECS or entity["apiVersion"] not in ("backstage.io/v1alpha1", "backstage.io/v1beta1"):
        raise InteropError("unsupported Backstage entity kind or apiVersion")
    metadata = _metadata(entity["metadata"])
    namespace = _name(metadata.get("namespace", "default"), "metadata.namespace")
    name = _name(metadata["name"], "metadata.name")
    ref = f"{kind}:{namespace}/{name}"
    required, optional = _SPECS[kind]
    spec = _fields(entity["spec"], required, optional, f"{kind}.spec")
    mapped = {"ref": ref, "kind": kind, "namespace": namespace, "name": name, "status": "observed"}
    links = []
    for item in _list(metadata.get("links", []), "metadata.links"):
        link = _fields(item, {"url"}, {"title", "icon", "type"}, "metadata.links")
        for key, value in link.items():
            _text(value, f"metadata.links.{key}")
        links.append({"from": ref, "field": "metadata.links", "target": link["url"], "status": "unresolved"})
    for key, value in metadata.get("annotations", {}).items():
        if key in _LOCATION_ANNOTATIONS:
            field = f"metadata.annotations.{key}"
            links.append({"from": ref, "field": field, "target": _text(value, field), "status": "unresolved"})
    for field, value in sorted(spec.items()):
        if field in _SINGLE_REFS or field in _MANY_REFS:
            items = [value] if field in _SINGLE_REFS else _list(value, field)
            default_kind = (_SINGLE_REFS | _MANY_REFS)[field]
            for target in sorted({_reference(item, field, default_kind, namespace) for item in items}):
                links.append({"from": ref, "field": f"spec.{field}", "to": target, "status": "unresolved"})
        elif field in {"target", "targets"}:
            items = [value] if field == "target" else _list(value, field)
            for item in items:
                links.append({"from": ref, "field": f"spec.{field}", "target": _text(item, field),
                              "status": "unresolved"})
        elif field == "profile":
            for key, item in _fields(value, set(), {"displayName", "email", "picture"}, field).items():
                _text(item, f"profile.{key}")
        else:
            text = _text(value, field, limit=MAX_INPUT_BYTES if field == "definition" else 4096)
            if field in {"type", "lifecycle"}:
                mapped[field] = text
    if kind == "location" and (spec["type"] not in {"file", "url"} or not (spec.get("target") or spec.get("targets"))):
        raise InteropError("location must name file or URL targets")
    return mapped, links


def read_backstage(path: Path) -> dict:
    """Map explicitly supplied local Backstage descriptors to catalog observations."""
    pin, data = _read_local(path, yaml_allowed=True)
    entities = {}
    links = []
    items = data if isinstance(data, list) else [data]
    if not items or len(items) > MAX_ENTITIES:
        raise InteropError(f"{pin['path']}: expected 1–{MAX_ENTITIES} entities")
    for index, item in enumerate(items, start=1):
        try:
            entity, references = _entity(item)
            if entity["ref"] in entities:
                raise InteropError(f"duplicate entity: {entity['ref']}")
        except InteropError as exc:
            raise InteropError(f"{pin['path']}: entity {index}: {exc}") from exc
        entities[entity["ref"]] = entity
        links.extend(references)
    for link in links:
        if link.get("to") in entities:
            link["status"] = "observed"
    return {"schema_version": 1, "source": pin, "status": "observed",
            "entities": [entities[ref] for ref in sorted(entities)], "links": sorted(links, key=_json)}


def _source_identity(source: dict) -> dict:
    # Path and manifest-wide pin belong to the snapshot, not an individual
    # delta. A move or an unrelated manifest edit doesn't change this source.
    return {key: source[key] for key in ("kind", "locator", "version", "record_digest") if key in source}


def _choices(values: dict, provenance: dict) -> dict:
    result = {}
    for key in values.keys() | provenance.keys():
        detail = provenance.get(key, {})
        choice = {"status": detail.get("status", "recommendation")}
        if key in values:
            choice["value"] = values[key]
        if "source" in detail:
            choice["source"] = _source_identity(detail["source"])
        if detail.get("status") == "conflict":
            active = [item for item in detail["history"] if not item.get("shadowed")]
            rank = max(item["rank"] for item in active)
            choice["candidates"] = sorted((
                {**{k: item[k] for k in ("value", "removed") if k in item},
                 "source": _source_identity(item["source"])}
                for item in active if item["rank"] == rank
            ), key=_json)
        result[key] = choice
    return result


def _snapshot(profile: dict) -> tuple[dict, dict]:
    effective, provenance = profile["effective"], profile["provenance"]
    manifest = profile["manifest"]
    sections = {
        "selection": profile["selection"],
        "settings": _choices({key: value for key, value in effective.items() if key != "stages"},
                             {key: value for key, value in provenance.items() if key != "stages"}),
        "stages": _choices(effective.get("stages", {}), provenance.get("stages", {})),
        "profiles": {node["id"]: {"version": node["version"], "source": _source_identity(node["source"])}
                     for node in profile["graph"]["nodes"] if node["kind"] == "profile"},
        "requirements": {item["id"]: _requirement(item) for item in profile["requirements"]},
    }
    identity = {"schema_version": 1, "manifest_digest": manifest["digest"] if manifest else None, **sections}
    pin = {"schema_version": 1, "digest": _digest(_json(identity).encode()), "manifest": manifest,
           "selection": profile["selection"]}
    return pin, sections


def _requirement(item: dict) -> dict:
    result = {key: value for key, value in item.items() if key not in {"sources", "source"}}
    if "source" in item:
        result["source"] = _source_identity(item["source"])
    # Binding locators matter even when the policy record doesn't change. The
    # remainder of a binding record may contain unrelated settings.
    result["bindings"] = sorted({source["locator"] for source in item["sources"]})
    return result


def compare_profiles(before: dict, after: dict) -> dict:
    """Compare two independent ``process_organisation.resolve`` results by stable IDs."""
    left_pin, left = _snapshot(before)
    right_pin, right = _snapshot(after)
    changes = {}
    for section, old in left.items():
        new = right[section]
        changes[section] = [
            {"key": key, "change": "added" if key not in old else "removed" if key not in new else "changed",
             "before": old.get(key), "after": new.get(key)}
            for key in sorted(old.keys() | new.keys())
            if key not in old or key not in new or _json(old[key]) != _json(new[key])
        ]
    return deepcopy({"schema_version": 1, "before": left_pin, "after": right_pin, "changes": changes})


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        raise InteropError(f"{field}: expected a timezone-aware timestamp")
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise InteropError(f"{field}: invalid timestamp") from exc


def _sha256(value: object, field: str) -> None:
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        raise InteropError(f"{field}: expected lowercase SHA-256")


def _host_evidence(path: Path) -> tuple[dict, dict]:
    pin, data = _read_local(path)
    try:
        evidence = _fields(data, {"schema_version", "project", "manifest_digest", "observations"},
                           set(), "host evidence")
        if type(evidence["schema_version"]) is not int or evidence["schema_version"] != 1:
            raise InteropError("host evidence: expected schema_version = 1")
        _text(evidence["project"], "project", limit=512)
        _sha256(evidence["manifest_digest"], "manifest_digest")
        for item in _list(evidence["observations"], "observations"):
            _fields(item, {"policy", "policy_digest", "target", "enforced", "observed_at", "expires_at"},
                    set(), "observation")
            policy = _text(item["policy"], "policy", limit=512)
            if not policy.startswith("policy:") or not policy.removeprefix("policy:"):
                raise InteropError("policy: expected a resolved policy ID")
            _sha256(item["policy_digest"], "policy_digest")
            _text(item["target"], "target")
            if type(item["enforced"]) is not bool:
                raise InteropError("enforced: expected a boolean host assertion")
            if _timestamp(item["observed_at"], "observed_at") >= _timestamp(item["expires_at"], "expires_at"):
                raise InteropError("observation must expire after it was observed")
    except InteropError as exc:
        raise InteropError(f"{pin['path']}: {exc}") from exc
    return {"schema_version": 1, **pin}, evidence


def _observed_policy(policy: dict, candidates: list[dict], now: datetime) -> dict:
    result = {"id": policy["id"], "status": "unknown", "targets": []}
    if policy["status"] != "requirement":
        return {**result, "reason": "no_resolved_requirement"}
    current = {}
    stale = set()
    policy_digest = policy.get("source", {}).get("record_digest")
    for item in candidates:
        if item["policy_digest"] != policy_digest:
            continue
        if now < _timestamp(item["observed_at"], "observed_at"):
            stale.add("not_yet_observed")
        elif now >= _timestamp(item["expires_at"], "expires_at"):
            stale.add("expired")
        else:
            current.setdefault(item["target"], []).append(item)
    if not current:
        reason = "no_matching_evidence"
        if len(stale) == 1:
            reason = stale.pop()
        elif stale:
            reason = "no_current_evidence"
        return {**result, "reason": reason}
    for target, records in sorted(current.items()):
        claims = {record["enforced"] for record in records}
        detail = {"target": target, "observations": sorted(records, key=_json)}
        if len(claims) == 1:
            detail.update(status="observed", reported_enforced=claims.pop())
        else:
            detail.update(status="unknown", reason="conflicting_evidence")
        result["targets"].append(detail)
    if all(target["status"] == "observed" for target in result["targets"]):
        result["status"] = "observed"
    else:
        result["reason"] = "conflicting_evidence"
    return result


def read_research_history(path: Path) -> tuple[dict, list[dict]]:
    """Read explicitly supplied chronological experiment observations."""
    pin, data = _read_local(path)
    report = _fields(data, {"schema_version", "trials"}, set(), "research history")
    if type(report["schema_version"]) is not int or report["schema_version"] != 1:
        raise InteropError("research history: expected schema_version = 1")
    trials = _list(report["trials"], "trials")
    for trial in trials:
        _fields(trial, {"objective", "intervention", "outcome", "evidence"}, set(), "trial")
        for key in ("objective", "intervention", "evidence"):
            trial[key] = _text(trial[key], key, limit=512).strip()
            if not trial[key]:
                raise InteropError(f"trial {key}: expected nonblank text")
        if trial["outcome"] not in ("unresolved", "resolved", "unknown"):
            raise InteropError("trial outcome: expected unresolved, resolved, or unknown")
    return pin, trials


def compare_enforcement(profile: dict | None, path: Path | None = None, *, now: datetime | None = None) -> dict:
    """Compare declared policy with explicitly supplied, target-scoped observations."""
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.utcoffset() is None:
        raise InteropError("now must be timezone-aware")
    pin, evidence = _host_evidence(path) if path is not None else (None, None)
    project = profile["selection"]["project"] if profile else None
    manifest = profile["manifest"] if profile else None
    declarations = profile["requirements"] if profile else []
    evidence_scope = "not_supplied"
    by_policy = {}
    if evidence is not None:
        evidence_scope = "unmatched"
        if manifest and evidence["manifest_digest"] == manifest["digest"] and evidence["project"] == project:
            evidence_scope = "matched"
            for item in evidence["observations"]:
                by_policy.setdefault(item["policy"], []).append(item)
    results = [_observed_policy(policy, by_policy.get(policy["id"], []), now) for policy in declarations]
    return deepcopy({"schema_version": 1, "project": project, "manifest": manifest, "source": pin,
                     "evidence_scope": evidence_scope, "evaluated_at": now.astimezone(timezone.utc).isoformat(),
                     "declared": declarations, "observations": results})
