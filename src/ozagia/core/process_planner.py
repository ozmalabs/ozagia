"""Compose advisory process plans from static inventory and resolved defaults.

The planner consumes discovery and organisation projections. Evidence keeps its
original locators and scope; profile settings are recommendations and carry no
workflow or publishing authority. The catalog is the only file read here.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections import defaultdict
from collections.abc import Mapping
from copy import deepcopy
from importlib.resources import files
from typing import Any

_INTENTS = {"update", "release", "hotfix", "research"}
_TOOL_RESPONSIBILITIES = {
    "release-please": ("version", "notes", "tag"),
    "changesets": ("version", "notes"),
    "semantic-release": ("version", "notes", "tag", "publish"),
    "goreleaser": ("build", "publish"),
}
_AUTHORITY_STAGES = {stage for stages in _TOOL_RESPONSIBILITIES.values() for stage in stages}
_STAGE_EFFECTS = {"tag": "tag", "draft": "repo-change", "publish": "publish", "deploy": "deploy"}
_RELEASE_SCOPES = {"release", "distribution", "deployment"}


def catalog() -> dict[str, Any]:
    """Return the packaged process library and an exact content pin."""
    content = files("ozagia").joinpath("process_specs", "builtin.toml").read_bytes()
    result = tomllib.loads(content.decode("utf-8"))
    result["digest"] = hashlib.sha256(content).hexdigest()
    for card in result["cards"]:
        card["schema_version"] = result["schema_version"]
    return result


def _stage(
    stage_id: str,
    disposition: str,
    summary: str,
    *,
    evidence: list[dict] | None = None,
    depends_on: tuple[str, ...] = (),
    expected: str,
    authority: list[str] | None = None,
) -> dict[str, Any]:
    owner = "repo-ci" if any(item.get("kind") == "ci" or item.get("path", "").startswith(".github/workflows/")
                             for item in evidence or []) else "maintainer"
    return {
        "id": stage_id,
        "state": {"keep": "external", "suggest": "proposed", "unknown": "blocked"}[
            disposition
        ],
        "disposition": disposition,
        "summary": summary,
        "depends_on": list(depends_on),
        "owner": owner,
        "effect": _STAGE_EFFECTS.get(stage_id, "proposal"),
        "expected_evidence": expected,
        "evidence": evidence or [],
        "authority_candidates": authority or [],
    }


def _tool_id(observation: dict) -> str | None:
    detail = observation.get("detail", {})
    if isinstance(detail, Mapping):
        detail = detail.get("tool", detail.get("name", ""))
    if not isinstance(detail, str):
        return None
    label = detail.lower().strip().replace("_", "-")
    for tool in _TOOL_RESPONSIBILITIES:
        for name in {tool, tool.replace("-", " ")}:
            if label == name or label.startswith((f"{name} ", f"{name}:")):
                return tool
    return None


def _tool_claims(observations: list[dict]) -> dict[str, list[dict]]:
    claims = defaultdict(list)
    for item in observations:
        detail = item.get("detail")
        stage = detail.get("stage") if isinstance(detail, Mapping) else None
        stages = _TOOL_RESPONSIBILITIES.get(_tool_id(item), ())
        if isinstance(stage, str) and _label(detail.get("tool")):
            stages = (stage,) if stage in _AUTHORITY_STAGES else ()
        for stage_id in stages:
            claims[stage_id].append(item)
    return claims


def _label(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _component(item: dict) -> str | None:
    detail = item.get("detail")
    for fields in (detail, item):
        if isinstance(fields, Mapping):
            for key in ("component", "package"):
                if name := _label(fields.get(key)):
                    return name
    if isinstance(detail, Mapping):
        if name := _label(detail.get("scope")):
            return name
        if item["kind"] == "version" and isinstance(summary := detail.get("summary"), str):
            if match := re.fullmatch(r"Release Please component (.+): \S+", summary):
                return match[1]
    path = item.get("path") or ""
    parent, _, name = path.rpartition("/")
    if not path or item["kind"] == "ci" or path.startswith((".github/", ".gitlab/", "scripts/")):
        return None
    if parent == ".changeset" or parent.endswith("/.changeset"):
        parent = parent.removesuffix(".changeset").rstrip("/")
    if not parent and item["kind"] in {"release_tool", "release"} and name != "package.json":
        # Root release configurations can orchestrate multiple packages.
        return None
    return parent or "."


def _authority_scopes(stage_id: str, claims: list[dict], evidence: list[dict]) -> list[dict]:
    publishing = stage_id == "publish"
    scopes = {}
    for candidate in [*claims, *evidence]:
        detail = candidate.get("detail")
        detail = detail if isinstance(detail, Mapping) else {}
        destination = _label(detail.get("destination")) if publishing else None
        channel = _label(detail.get("channel")) if publishing else None
        tool = _tool_id(candidate) or _label(detail.get("tool"))
        component = _component(candidate)
        key = (tool, component, destination, channel)
        scope_known = component is not None and (not publishing or None not in (destination, channel))
        scope = scopes.setdefault(key, {
            "tool": tool, "component": component, "destination": destination, "channel": channel,
            "scope_status": "identified" if scope_known else "unknown",
        })
        records = scope.setdefault("evidence", [])
        if candidate not in records:
            records.append(candidate)
    return list(scopes.values())


def _existing(
    stage_id: str,
    claims: dict[str, list[dict]],
    evidence: list[dict],
    *,
    keep: str,
    missing: str,
    expected: str,
    depends_on: tuple[str, ...],
    absent: str = "suggest",
    ambiguous: bool = False,
) -> dict:
    observed = claims.get(stage_id, [])
    publishing = stage_id == "publish"
    scopes = _authority_scopes(stage_id, observed, evidence if publishing else [])
    tools = sorted({scope["tool"] for scope in scopes if scope["tool"]})
    owners = defaultdict(set)
    unscoped = False
    for scope in scopes:
        boundary = (scope["component"], scope["destination"], scope["channel"]) if publishing else (scope["component"],)
        if scope["scope_status"] == "unknown":
            unscoped = True
        else:
            candidates = owners[boundary]
            if scope["tool"]:
                candidates.add(scope["tool"])
    disposition, summary = absent, missing
    if ambiguous or any(len(candidates) > 1 for candidates in owners.values()):
        disposition = "unknown"
        summary = "Confirm authority before proceeding; the same scope has competing evidence."
    elif unscoped and not owners:
        disposition = "unknown"
        summary = (
            "Confirm the component, destination and channel for each publication candidate."
            if publishing else "Confirm which component each release authority candidate applies to."
        )
    elif evidence or scopes:
        disposition, summary = "keep", keep
        scoped_tools = sorted(set().union(*owners.values()))
        if scoped_tools:
            summary += f" Preserve the observed roles of {', '.join(scoped_tools)}; confirm the configured effects."
        if unscoped:
            summary += " Additional candidates have unresolved scope."
    result = _stage(stage_id, disposition, summary, evidence=[*observed, *evidence],
                    expected=expected, depends_on=depends_on, authority=tools)
    if scopes:
        result["authority_scopes"] = scopes
    return result


def _tag_names(source: Mapping) -> set[str]:
    return {
        name for item in source.get("tags", [])
        if isinstance(name := item.get("name") if isinstance(item, Mapping) else item, str)
    }


def _hotfix_line(source: Mapping, release_line: str | None) -> dict:
    local = source.get("release_line")
    if isinstance(local, Mapping):
        if release_line is None:
            release_line = _label(local.get("requested"))
        elif local.get("requested") != release_line:
            local = None
    tags = _tag_names(source)
    tag = release_line.removeprefix("refs/tags/") if release_line else None
    exact_tag = tag if tag in tags and not tag.startswith("refs/heads/") else None
    line = tag.removeprefix("v") if tag else ""
    candidates = sorted(
        name for name in tags
        if re.fullmatch(r"[0-9]+\.[0-9]+", line)
        and name.removeprefix("v").startswith(f"{line}.")
    )
    branch = source.get("branch")
    observed_branch = branch if branch and release_line in (branch, f"refs/heads/{branch}") else None
    ambiguous = bool(exact_tag and observed_branch)
    if isinstance(local, Mapping):
        exact_tag = None  # An exact lookup supersedes the bounded name inventory.
        ambiguous = local.get("status") == "ambiguous"
        ref = local.get("ref")
        if local.get("status") == "resolved" and isinstance(ref, str) and ref.startswith("refs/tags/"):
            exact_tag = ref.removeprefix("refs/tags/")
    suggested_version = None
    if exact_tag and not ambiguous:
        patch = re.fullmatch(r"(v?)(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d{0,15})", exact_tag)
        if patch:
            prefix, major, minor, number = patch.groups()
            version = f"{major}.{minor}.{int(number) + 1}"
            if f"{prefix}{version}" not in tags:
                suggested_version = version
    result = {
        "requested": release_line,
        "observed_tag": exact_tag,
        "candidate_tags": candidates,
        "observed_checkout_branch": observed_branch,
        "ambiguous_ref": ambiguous,
        "candidate_patch_version": suggested_version,
        "support_and_ancestry_verified": False,
    }
    if isinstance(local, Mapping):
        result["local_evidence"] = dict(local)
    return result


def _version_facts(evidence: list[dict]) -> tuple[bool, bool]:
    """Identify Python metadata and disagreeing values in the same package scope."""
    python = False
    versions = defaultdict(set)
    for item in evidence:
        path = item.get("path", "") or ""
        detail = item.get("detail")
        python |= item["kind"] in {"version", "manifest"} and (
            path.rsplit("/", 1)[-1] in {"pyproject.toml", "setup.cfg", "setup.py"}
        )
        if item["kind"] != "version":
            continue
        if isinstance(detail, Mapping):
            version = detail.get("version", detail.get("value"))
        else:
            match = re.fullmatch(r"(?:[\w -]+ )?version[:=]\s*([^\s]+)", detail or "", re.I)
            version = match[1] if match else None
        if isinstance(version, str):
            versions[_component(item)].add(version)
    return python, any(len(values) > 1 for values in versions.values())


def _update(facts: dict[str, list[dict]]) -> list[dict]:
    ci = facts["ci"]
    release_edits = [item for kind in ("release", "release_tool") for item in facts[kind]
                     if item.get("scope") == "working_tree"]
    check = ("Review the existing CI and local checks; reuse those relevant to the change." if ci else
             "Choose one quick deterministic check or a small smoke check for the change.")
    if release_edits:
        check += " For release configuration changes, identify the build-only verification path."
    return [
        _stage("change", "suggest", "Keep the current branch habit and make a focused change.",
               expected="A focused diff on the intended branch"),
        _stage("check", "keep" if ci else "suggest",
               check, evidence=[*ci, *release_edits], depends_on=("change",),
               expected="Result of the relevant check"),
        _stage("review", "suggest", "Review the diff and prepare a readable commit.",
               depends_on=("check",), expected="Reviewed diff and check result"),
    ]


def _release(
    facts: dict[str, list[dict]], source: Mapping, hotfix: dict | None,
    *, python: bool, version_conflict: bool, service: bool, drafts: list[dict],
) -> list[dict]:
    notes_signals = [item for item in facts["release"] if _release_signal(item, "notes")]
    claims = _tool_claims(facts["release_tool"])
    if hotfix is not None:
        requested = hotfix["requested"]
        target = f"Confirm {requested!r} is the supported line." if requested else "Select the supported line."
        summary = (
            f"{target} Identify its eligible immutable source. Verify ancestry "
            "from the published tag; use that tag if there is no maintained branch. Exclude "
            "unreleased changes from the default branch."
        )
        if hotfix["ambiguous_ref"]:
            summary += " Use a fully qualified ref to distinguish the observed branch and tag."
        local = hotfix.get("local_evidence", {})
        if local.get("status") == "resolved":
            summary += f" The local ref {local.get('ref')!r} resolves to {local.get('commit')}."
            ancestry_status = local.get("ancestry_status")
            if ancestry_status == "partial":
                summary += " Local tag ancestry evidence is partial."
            elif ancestry_status == "observed":
                summary += " Review the observed reachable tags when identifying the published base."
        elif local.get("status") == "not_found":
            summary += " The requested branch or tag was not found among exact local refs."
    elif source.get("head"):
        summary = "Confirm the observed commit is eligible under the existing branch rules."
        if source.get("branch"):
            summary += f" The checkout is on {source['branch']!r}; confirm the actual release ref."
    else:
        summary = "Identify the immutable release commit and its eligible branch or source ref."
    version = facts["version"]
    version_summary = "Keep package-scoped version sources and the existing release identity."
    version_gap = "Confirm the release identity and version authority."
    if python:
        version_summary += " Preserve PEP 440 Python distribution versions."
    if hotfix is not None:
        version_summary += " Propose a patch on the maintained line under its existing version scheme."
        version_gap += " Confirm the next compatible patch under the maintained line's scheme."
        if candidate := hotfix["candidate_patch_version"]:
            candidate_note = f" {candidate} is a candidate if the tag uses the established numeric scheme."
            version_summary += candidate_note
            version_gap += candidate_note
    stages = [
        _stage("source", "suggest" if source.get("head") and hotfix is None else "unknown",
               summary, depends_on=(), expected="Eligible immutable commit and verified ref ancestry",
               evidence=[{"kind": "release_line", "scope": "local", "detail": hotfix["local_evidence"]}]
               if hotfix and "local_evidence" in hotfix else None),
        _stage("check", "keep" if facts["ci"] else "suggest",
               "Reuse the required checks on the selected release source; confirm host rules."
               if facts["ci"] else "Identify the required source checks for this release.",
               evidence=facts["ci"], depends_on=("source",), expected="Source checks at the selected commit"),
        _existing("version", claims, version, keep=version_summary,
                  missing=version_gap,
                  expected="Version or other release identity and its source of truth",
                  depends_on=("source",), ambiguous=version_conflict, absent="unknown"),
        _existing("notes", claims, [*facts["changelog"], *notes_signals],
                  keep="Use the existing notes, changelog or fragment convention.",
                  missing="If consumers need release notes, record fixes, compatibility and upgrade guidance.",
                  expected="Consumer-facing notes where applicable", depends_on=("version",)),
        _existing("build", claims, facts["build"],
                  keep="Retain the existing builder, toolchain and target matrix for the selected commit.",
                  missing="Confirm the build targets and toolchain, or record that no artifact is distributed.",
                  expected="Build outputs, toolchain, targets and artifact digests where applicable",
                  depends_on=("source", "check", "version"), absent="unknown"),
        _stage("smoke", "suggest",
               "Verify the built wheel and sdist in clean environments where applicable."
               if python else "Smoke-check the distributed artifact on its supported targets, if applicable.",
               depends_on=("build",), expected="Installed smoke results bound to the tested artifact digest"),
        _stage("review", "suggest", "Review checks, notes, release identity and the tested artifact digest.",
               depends_on=("notes", "smoke"), expected="Maintainer review and external preflight evidence"),
    ]
    if source.get("tags") or claims.get("tag") or drafts:
        stages.append(_existing(
            "tag", claims, [], keep="Keep the workflow's tag ownership and mapping to immutable source.",
            missing="Confirm whether existing tags identify this release and verify version-to-tag mapping; "
            "never move an existing published tag.", expected="Tag convention, source mapping and ref availability",
            depends_on=("source", "version"), absent="unknown",
        ))
    if drafts:
        stages.append(_stage(
            "draft", "keep", "Retain the draft workflow and review the attached tested artifacts. "
            "Creating a draft does not establish publication.", evidence=drafts, depends_on=("review",),
            expected="Draft release identity and attached artifact digests",
        ))
    publisher_evidence = [item for item in facts["release"] if _release_signal(item, "publish")]
    if drafts or publisher_evidence or claims.get("publish") or any(
        not _release_signal(item, "notes") and not (
            isinstance(detail := item.get("detail"), str)
            and detail.startswith("GitHub Actions job ID suggests release activity: ")
        ) for item in facts["release"]
    ):
        stages.append(_existing(
            "publish", claims, publisher_evidence,
            keep="Retain the existing release integration. Confirm its actual destination, publish owner, "
            "version availability and external approvals; promote the tested digest where supported.",
            missing="Confirm the separate publication decision, owner, destination and approvals." if drafts else
            "Release files are present; confirm whether they distribute anything and who owns that boundary.",
            expected="Confirmed destination, authority and receipt for the tested artifact",
            depends_on=("review",),
            absent="unknown",
        ))
    if service:
        stages.extend([
            _stage("recover", "suggest", "Review the rollback or corrective-release decision before promotion.",
                   depends_on=("review",), expected="Recovery decision and migration compatibility"),
            _stage("deploy", "unknown", "Confirm the existing deployment owner, staged promotion and approval.",
                   depends_on=("recover",), expected="Approved deployment target and exact tested digest"),
            _stage("verify-release", "suggest", "Identify service health checks for each promotion.",
                   depends_on=("deploy",), expected="Health and rollout evidence for the deployed digest"),
        ])
    if hotfix is not None:
        stages.append(_stage(
            "forward-port", "suggest", "Plan to forward-port the fix to the default branch and other "
            "affected supported lines, or record why a port is unnecessary.",
            depends_on=("source", "check"), expected="Forward-port target and result, or a documented exception",
        ))
    return stages


def _release_signal(item: dict, signal: str) -> bool:
    detail = item.get("detail", "")
    if isinstance(detail, Mapping):
        return detail.get("stage") == signal
    if not isinstance(detail, str):
        return False
    if signal == "notes":
        return detail in {"GitHub release notes configuration", "Release Drafter configuration"} or bool(
            re.fullmatch(r"GitHub release or publishing action: release-drafter/release-drafter@\S+", detail, re.I)
        )
    if signal == "draft":
        return detail in {
            "GitHub draft release command marker (gh release create --draft)",
            "GitHub draft release marker (draft: true)",
        }
    return signal == "publish" and detail.startswith("GitHub release or publishing action: pypa/gh-action-pypi-publish@")


def _observed_facts(observations: list[dict], *, intent: str) -> dict[str, list[dict]]:
    facts = defaultdict(list)
    changed_paths = {
        item.get("path") for item in observations if item.get("scope") == "working_tree"
    }
    for item in observations:
        scope = item.get("scope")
        if intent != "update" and scope == "working_tree":
            continue
        if intent == "update" and scope == "head" and item.get("path") in changed_paths:
            continue
        facts[item["kind"]].append(item)
    if intent != "update":
        scoped_configs = {
            (item.get("path"), item.get("scope")) for item in facts["release_tool"]
            if _tool_id(item) == "release-please" and _component(item) is not None
            and isinstance(item.get("detail"), Mapping) and item["detail"].get("component")
        }
        facts["release_tool"] = [
            item for item in facts["release_tool"] if not (
                (item.get("path"), item.get("scope")) in scoped_configs
                and isinstance(item.get("detail"), Mapping)
                and item["detail"].get("summary") == "Release Please configuration"
            )
        ]
    return facts


# Defaults named for either a stage or a practice remain advisory. The report
# also preserves other effective keys verbatim for profile and ownership review.
_PRACTICE_STAGES = {
    "branch": ("change", "source"), "ci": ("check",), "checks": ("check",),
    "version": ("version",), "changelog": ("notes",), "notes": ("notes",),
    "build": ("build",), "smoke": ("smoke",), "release": ("publish",),
    "publisher": ("publish",), "deploy": ("deploy",),
}


def _organisation_decisions(
    organisation: Mapping, stages: list[dict], facts: dict[str, list[dict]],
) -> list[dict]:
    existing = {stage["id"]: stage for stage in stages}
    effective = organisation.get("effective", {})
    provenance = organisation.get("provenance", {})
    decisions = []
    settings = [(key, value, provenance.get(key), False)
                for key, value in effective.items() if key != "stages"]
    settings.extend((f"stages.{key}", value, provenance.get("stages", {}).get(key), True)
                    for key, value in effective.get("stages", {}).items())
    for key, value, origin, is_stage in sorted(settings):
        stage_ids = (key.removeprefix("stages."),) if is_stage else _PRACTICE_STAGES.get(key, (key,))
        applicable = [existing[stage_id] for stage_id in stage_ids if stage_id in existing]
        if (is_stage or key in _PRACTICE_STAGES) and not applicable:
            continue
        observed = [item for stage in applicable for item in stage["evidence"]]
        if key in {"branch", "release", "publisher"}:
            observed.extend(facts["release"])
        if any(stage["disposition"] == "unknown" and stage["evidence"] for stage in applicable):
            disposition = "unknown"
            summary = "Review ambiguous repository evidence before recommending this default."
        elif observed:
            disposition = "keep"
            summary = "Retain observed practice; compare its scope with this organisation default."
        else:
            disposition = "suggest"
            summary = "Consider the resolved organisation default for this project and request."
        decisions.append({
            "key": key, "value": value, "disposition": disposition, "summary": summary,
            "stages": [stage["id"] for stage in applicable], "evidence": observed, "provenance": origin,
        })
    for stage_id, origin in sorted(provenance.get("stages", {}).items()):
        stage = existing.get(stage_id)
        if not stage or origin.get("status") != "removed":
            continue
        removable = stage_id == "notes" and stage["disposition"] == "suggest" and not any(
            requirement.get("gate") in (None, stage_id) and requirement.get("status") != "not_applicable"
            for requirement in organisation.get("requirements", [])
        )
        if removable:
            for dependent in stages:
                if stage_id in dependent["depends_on"]:
                    depends_on = [parent for parent in dependent["depends_on"] if parent != stage_id]
                    dependent["depends_on"] = list(dict.fromkeys([*depends_on, *stage["depends_on"]]))
            stages.remove(stage)
        decisions.append({
            "key": f"stages.{stage_id}", "value": None, "provenance": origin,
            "disposition": "suggest" if removable else stage["disposition"], "stages": [stage_id],
            "summary": "Omit this optional recommendation under the resolved profile." if removable else
            "Retain observed practice, required review or a baseline verification step despite the removal default.",
            "evidence": stage["evidence"],
        })
    return decisions


def _requirement_stage(organisation: Mapping, stages: list[dict], intent: str) -> None:
    requirements = [item for item in organisation.get("requirements", [])
                    if item.get("status") != "not_applicable"
                    and not (intent == "update" and item.get("scope") in _RELEASE_SCOPES)]
    conflicts = [item for item in organisation.get("conflicts", []) if not item.get("resolved")
                 and not (intent == "update" and item.get("scope") in _RELEASE_SCOPES)]
    if not (requirements or conflicts):
        return
    gate = _stage(
        "policy", "unknown", "Check which requirements apply to this request, record their evidence "
        "and resolve any applicable organisation conflicts.",
        expected="Applicable requirements, scoped exceptions and evidence from the policy owner",
    )
    gate["requirements"] = requirements
    gate["conflicts"] = conflicts
    review_index = next(index for index, stage in enumerate(stages) if stage["id"] == "review")
    stages[review_index]["depends_on"].append("policy")
    stages.insert(review_index, gate)


def _research_signal(history: list[dict]) -> dict | None:
    by_objective = defaultdict(dict)
    for trial in history:
        objective, intervention = trial["objective"], trial["intervention"]
        if trial["outcome"] == "unresolved":
            by_objective[objective][intervention] = trial["evidence"]
        elif trial["outcome"] == "resolved":
            by_objective.pop(objective, None)
    objectives = {objective: dict(sorted(trials.items())) for objective, trials in sorted(by_objective.items())
                  if len(trials) >= 3}
    if not objectives:
        return None
    return {"reason": "Repeated distinct interventions left the same objective unresolved. Investigate the system "
            "and its constraints before trying another parameter change.", "objectives": objectives}


def _research() -> list[dict]:
    return [
        _stage("question", "suggest", "Define the decision, competing explanations and measurable failure boundaries.",
               expected="Question, hypotheses, and conditions that would change the decision"),
        _stage("protocol", "suggest", "Freeze the baseline, interventions, outcome metrics, exploration and holdout "
               "cases, and resource budget.", depends_on=("question",), expected="Versioned experiment protocol"),
        _stage("baseline", "suggest", "Measure the unchanged system and preserve controls and raw evidence.",
               depends_on=("protocol",), expected="Reproducible baseline, including missing measurements"),
        _stage("experiment", "suggest", "Screen mechanisms with the cheapest adequate experiment. If using a "
               "reduced model, validate its useful scope against the original system before trusting its ranking.",
               depends_on=("baseline",), expected="Results by metric, failures, costs, and agreement with controls"),
        _stage("review", "suggest", "Decide whether the evidence supports adoption, another experiment, or stopping.",
               depends_on=("experiment",), expected="Decision, limitations, and any independent validation still due"),
    ]


def plan(
    discovery: Mapping[str, Any] | None = None,
    *,
    intent: str = "update",
    organisation: Mapping[str, Any] | None = None,
    release_line: str | None = None,
    component: str | None = None,
    research_history: list[dict] | None = None,
) -> dict[str, Any]:
    """Return a deterministic proposal, optionally limited to a component ID or package path."""
    if intent not in _INTENTS:
        raise ValueError(f"Unknown process intent: {intent!r}; expected update, release, hotfix, or research.")
    if release_line is not None and intent != "hotfix":
        raise ValueError("release_line applies only to hotfix plans")
    if component is not None:
        if not (component := _label(component)):
            raise ValueError("component must be a nonempty component ID or package path")
        if intent in {"update", "research"}:
            raise ValueError("component applies only to release and hotfix plans")

    inventory = deepcopy(dict(discovery or {}))
    org = deepcopy(dict(organisation)) if organisation is not None else None
    context = org or {}
    source = inventory.get("source") or {}
    observations = inventory.get("observations", [])
    facts = _observed_facts(observations, intent=intent)
    component_observed = False
    if component is not None:
        component_observed = any(_component(item) == component for records in facts.values() for item in records)
        facts = defaultdict(list, {
            kind: [item for item in records if _component(item) in (None, component)]
            for kind, records in facts.items()
        })

    hotfix = _hotfix_line(source, release_line) if intent == "hotfix" else None
    library = catalog()
    research_signal = _research_signal(research_history or []) if intent in {"update", "research"} else None
    if intent == "research" or (intent == "update" and research_signal):
        selected = ["development/research"]
        stages = _research()
    elif intent == "update":
        selected = ["development/update"]
        stages = _update(facts)
    else:
        selected = ["release/package"]
        python, version_conflict = _version_facts([*facts["version"], *facts["manifest"]])
        if python:
            selected.append("package/python")
        if hotfix is not None:
            selected.append("support/maintenance-line")
        if any(isinstance(item.get("detail"), Mapping) and item["detail"].get("matrix")
               for item in [*facts["ci"], *facts["build"]]):
            selected.append("build/matrix")
        drafts = [item for item in [*facts["ci"], *facts["release"]] if _release_signal(item, "draft")]
        if drafts:
            selected.append("distribution/github-draft")
        project_type = context.get("selection", {}).get("project_type", context.get("project_type"))
        service = isinstance(project_type, str) and project_type in {"service", "web-service"}
        if service:
            selected.append("service/staged-promotion")
        stages = _release(facts, source, hotfix, python=python,
                          version_conflict=version_conflict, service=service, drafts=drafts)
    recommendations = _organisation_decisions(context, stages, facts)
    _requirement_stage(context, stages, "update" if intent == "research" else intent)

    unknowns = list(inventory.get("unknowns", []))
    if component is not None and not component_observed:
        unknowns.append(f"No committed observations specifically identify component {component!r}.")
    for stage in stages:
        if stage["disposition"] == "keep" and any(
            scope["scope_status"] == "unknown" for scope in stage.get("authority_scopes", [])
        ):
            unknowns.append(f"Some {stage['id']} authority candidates have unresolved scope.")
    if intent in {"release", "hotfix"} and any(
        item.get("scope") == "working_tree" for item in observations
    ):
        unknowns.append("Working-tree changes are proposals; release decisions use committed evidence when available.")
    conditions = [stage["id"] for stage in stages if stage["disposition"] == "unknown"]
    if intent in {"release", "hotfix"}:
        conditions.append("external-readiness")
    return {
        "schema_version": library["schema_version"],
        "intent": intent,
        **({"research_recommendation": research_signal} if research_signal else {}),
        "component": component,
        "root": inventory.get("root"),
        "source": source,
        "cards": [card for card in library["cards"] if card["id"] in selected],
        "library_digest": library["digest"],
        "organisation": org,
        "organisation_digest": (
            hashlib.sha256(json.dumps(org, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            if org is not None else None
        ),
        "observations": observations,
        "observed_workflows": inventory.get("workflows", []),
        "unknowns": unknowns,
        "stages": stages,
        "stage_dependencies": "advisory",  # Native trigger and job relationships are in workflows.
        "recommendations": recommendations,
        "hotfix": hotfix,
        "confidence": {
            "level": "conditional" if conditions or unknowns else "advisory",
            "conditions": conditions,
            "summary": (
                "Local observations do not confirm eligibility, host rules, registry state, "
                "approvals or completed checks."
                if intent in {"release", "hotfix"} else "Recommendations are conditional on the intended change and scope."
            ),
        },
    }
