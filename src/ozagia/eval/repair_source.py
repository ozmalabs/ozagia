"""Select bounded repair context from existing project test declarations."""
from pathlib import Path
import ast
import re

from ozagia.core import testing
from ozagia.core.bounded_read import read_bytes
from ozagia.harness.context_handover import workspace_pin
from ozagia.harness.search_fulfillment import evidence_lines, source_excerpt_for_test


def _direct_imports_in_excerpt(root, path, excerpt):
    """Find direct calls to named sibling imports on the excerpt's source lines."""
    _, lines = evidence_lines(excerpt)
    line_numbers = {int(line.split(':', 1)[0]) for line in lines}
    try:
        tree = ast.parse(read_bytes(root, root / path, 64 * 1024))
    except (OSError, ValueError, SyntaxError, RecursionError):
        return {}
    called = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Name) and node.lineno in line_numbers}
    targets = {}
    for node in tree.body:
        if not isinstance(node, ast.ImportFrom) or node.level != 1 or not node.module:
            continue
        target = (Path(path).parent / (node.module.replace('.', '/') + '.py')).as_posix()
        for name in node.names:
            if (name.asname or name.name) in called:
                targets.setdefault(target, set()).add(name.name)
    return targets


def declared_source_context(root, missing_tests, *, follow_imports=False):
    root = Path(root).resolve()
    pin = workspace_pin(root)
    if pin is None:
        return []
    plan = testing.plan(root, task_class='worker_test')
    rules = testing.matching_coverage_rules(plan['changed_files'], plan['test_coverage_declaration'])
    excerpts = {}
    for rule in rules:
        linked_tests = sorted(set(missing_tests).intersection(rule['tests']))
        if not linked_tests:
            continue
        evidence = rule['evidence']
        for file in linked_tests[:3]:
            try:
                evidence += '\n' + read_bytes(root, root / file, 8192).decode('utf-8')
            except (OSError, ValueError):
                continue
        common = {'test', 'tests', 'with', 'from', 'before'}
        terms = set(re.findall(r'[a-z]{4,}', evidence.lower())) - common
        priority = set(re.findall(r'[a-z]{4,}', rule['evidence'].lower())) - common
        priority.update(re.findall(r"['\"]([a-z]{4,})['\"]", evidence.lower()))
        rule_excerpts = {}
        for path in rule['paths']:
            relative = Path(path)
            if (path in excerpts or any(char in path for char in '*?[') or relative.is_absolute()
                    or any(part.startswith('.') for part in relative.parts)):
                continue
            excerpt = source_excerpt_for_test(root, relative, terms, priority_terms=priority)
            if excerpt:
                excerpts[path] = excerpt
                rule_excerpts[path] = excerpt
            if len(excerpts) == 3:
                break
        if follow_imports:
            # Only follow one hop and only inside the same declared source set.
            targets = {}
            for path in plan['changed_files']:
                if path in rule_excerpts:
                    for target, symbols in _direct_imports_in_excerpt(root, path, rule_excerpts[path]).items():
                        targets.setdefault(target, set()).update(symbols)
            for path in rule_excerpts.keys() & targets.keys():
                excerpt = source_excerpt_for_test(root, path, terms, priority_terms=priority, symbols=targets[path])
                if excerpt:
                    excerpts[path] = excerpt
        if len(excerpts) == 3:
            break
    return list(excerpts.values()) if pin == workspace_pin(root) else []
