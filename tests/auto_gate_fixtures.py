"""Shared fixtures for automatic gates: a project with a real validated gate, and an owner policy."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from ozagia.core import gate_policy
from ozagia.core.outcomes import OutcomeStore, create_gate
from ozagia.core.outcomes.effects import EffectAdapter, EffectRequest, sha256_file
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.core.outcomes.validation import validate_effect

PROJECT = "proj"
BASE = "def f():\n    return 1\n"
CHANGED = "def f():\n    return 2\n"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def repo(tmp_path: Path, name: str = "repo") -> Path:
    root = tmp_path / name
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "auto@example.invalid")
    git(root, "config", "user.name", "Auto Gate Test")
    return root


def registration(root: Path) -> ProjectRegistration:
    return ProjectRegistration(PROJECT, "Project", root)


def owner(tmp_path: Path) -> Path:
    root = tmp_path / "owner"
    root.mkdir(exist_ok=True)
    return root


def set_policy(owner_root: Path, *, assurance: str = "terminal", **changes) -> gate_policy.Effective:
    """Change the project policy as the owner's terminal would (default: terminal, which meets every level)."""
    current = gate_policy.effective(owner_root, PROJECT)
    policy = current.policy.to_dict()
    policy.update(changes)
    gate_policy.change(owner_root, PROJECT, policy, changed_by="owner-tty", assurance=assurance,
                       expected_policy_version=current.policy_version)
    return gate_policy.effective(owner_root, PROJECT)


def linked_goal(root: Path, intent_id: str) -> OutcomeStore:
    store = OutcomeStore(root, actor="tester")
    store.submit_intent("Ship it", intent_id=intent_id, idempotency_key=f"s-{intent_id}")
    store.link_project(intent_id, PROJECT, primary=True, idempotency_key=f"l-{intent_id}")
    return store


def validated_gate(root: Path, store: OutcomeStore, intent_id: str, gate_id: str) -> dict:
    """A required gate on ``intent_id`` backed by a real applied effect and a passing validation."""
    target = f"app/{gate_id}.py"
    path = root / target
    path.parent.mkdir(exist_ok=True)
    path.write_text(BASE, encoding="utf-8")
    git(root, "add", target)
    git(root, "commit", "-qm", f"base {gate_id}")
    work = store.add_work(intent_id, "Edit the module", work_id=f"w-{gate_id}",
                          idempotency_key=f"w-{gate_id}")
    attempt = store.start_attempt(intent_id, work["work_id"], attempt_id=f"a-{gate_id}",
                                  idempotency_key=f"go-{gate_id}")
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent_id, attempt_id=attempt["attempt_id"], target=target,
        expected_base=sha256_file(path), new_text=CHANGED, effect_key=f"e-{gate_id}"))
    validation = validate_effect(store, effect)
    return create_gate(store, intent_id, gate_id, effect=effect, validation=validation,
                       detail="Ship it", actor="tester", idempotency_key=f"g-{gate_id}")


def audit_lines(owner_root: Path) -> list[dict]:
    path = owner_root / ".ozagia" / "access" / "audit.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def decisions(root: Path) -> list:
    return list(OutcomeStore(root).materialize().decisions.values())
