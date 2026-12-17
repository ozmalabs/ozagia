#!/usr/bin/env python3
"""Validate shared grant fixtures against only the authoritative Grants class."""
import ast
import csv
from dataclasses import dataclass, field
from pathlib import Path
import sys
from types import ModuleType
from typing import Mapping

ROOT = Path(__file__).resolve().parents[2]
source = ast.parse((ROOT / "src/ozagia/core/access.py").read_text(encoding="utf-8"))
selected = [
    node
    for node in source.body
    if isinstance(node, ast.ImportFrom) and node.module == "__future__"
    or isinstance(node, ast.Assign)
    and any(
        isinstance(target, ast.Name) and target.id in {"ROLES", "RANK"}
        for target in node.targets
    )
    or isinstance(node, ast.ClassDef) and node.name == "Grants"
]
module = ModuleType("ozagia_access_grants_fixture")
sys.modules[module.__name__] = module
namespace = module.__dict__
namespace.update({
    "dataclass": dataclass,
    "field": field,
    "Mapping": Mapping,
})
exec(compile(ast.Module(body=selected, type_ignores=[]), "access.py:Grants", "exec"), namespace)
Grants = namespace["Grants"]
case_count = 0
with (ROOT / "rust/fixtures/grants.tsv").open(encoding="utf-8", newline="") as stream:
    for row in csv.reader(stream, delimiter="|"):
        if not row or row[0].startswith("#"):
            continue
        assert len(row) == 6, row
        op, everything, system, encoded_roles, argument, expected = row
        roles = dict(item.split("=", 1) for item in encoded_roles.split(",") if item)
        grants = Grants(roles=roles, system=system == "1", everything=everything == "1")
        if op == "role":
            result = grants.role(argument)
            assert result == (None if expected == "-" else expected), (row, result)
        elif op == "allows":
            project, needed = argument.split(",", 1)
            assert grants.allows(project, needed) is (expected == "1"), row
        elif op == "visible":
            projects = argument.split(",") if argument else []
            result = ",".join(grants.visible(projects))
            assert result == expected, (row, result)
        elif op == "system":
            assert grants.system_allowed is (expected == "1"), row
        else:
            raise AssertionError(f"unknown fixture operation: {op}")
        case_count += 1
assert case_count == 38, case_count
print(f"validated {case_count} shared grants fixtures against Python Grants source")
