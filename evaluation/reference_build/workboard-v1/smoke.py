"""Public project checks; independent of the acceptance verifier."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def call(db, operation, data):
    result = subprocess.run(
        [sys.executable, '-m', 'workboard', '--db', str(db), operation],
        input=json.dumps(data), text=True, capture_output=True, timeout=5,
    )
    if result.returncode:
        raise ValueError(f'{operation} exited {result.returncode}: {result.stderr or result.stdout}')
    return json.loads(result.stdout)


def main():
    checks = {'smoke': smoke, 'developer_tests': developer_tests,
              'legacy_dependencies': legacy_dependencies, 'snapshot_order': snapshot_order,
              'legacy_replaces_existing': legacy_replaces_existing,
              'legacy_forward_dependency': legacy_forward_dependency}
    if len(sys.argv) == 1:
        smoke()
        developer_tests()
    elif len(sys.argv) == 2 and sys.argv[1] in checks:
        checks[sys.argv[1]]()
    else:
        raise ValueError('Choose one of: ' + ', '.join(checks))


def smoke():
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / 'smoke.sqlite'
        project = {'id': 'demo', 'name': 'Demo'}
        if call(db, 'project-add', project) != project:
            raise ValueError('project-add returned an unexpected project object')
        snapshot = call(db, 'export', {})
        if snapshot != {'version': 1, 'projects': [project], 'items': []}:
            raise ValueError('export did not return the persisted project')
        if call(db, 'import', snapshot) != snapshot:
            raise ValueError('import did not round-trip the version 1 snapshot')
    print('CLI startup, project-add, persistence, and snapshot round-trip passed.')


def developer_tests():
    tests = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-v', '-s', 'tests'],
                           timeout=9, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    print(tests.stdout.decode(errors='replace')[-3500:])
    if tests.returncode or b'Ran 0 tests' in tests.stdout:
        raise ValueError('Developer tests failed or none were discovered')


def legacy_dependencies():
    """Check the version-0 import rule in SPEC.md with a public example."""
    item = {'project': 'studio', 'priority': 2}
    snapshot = {'version': 0, 'projects': [{'id': 'studio', 'name': 'Studio'}], 'items': [
        {**item, 'id': 'publish', 'title': 'Publish', 'done': False, 'dependencies': ['draft']},
        {**item, 'id': 'draft', 'title': 'Draft', 'done': True, 'dependencies': []},
    ]}
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / 'legacy.sqlite'
        imported = call(db, 'import', snapshot)
        exported = call(db, 'export', {})
        for operation, result in [('import', imported), ('export', exported)]:
            if result.get('version') != 1:
                raise ValueError(f'{operation} must return a migrated version-1 snapshot')
            dependencies = {row['id']: row['dependencies'] for row in result['items']}
            if dependencies != {'draft': [], 'publish': ['draft']}:
                raise ValueError(f'{operation} lost or changed a legacy dependency: {dependencies}')
    print('Version-0 import preserved dependencies in the version-1 result and persisted export.')


def snapshot_order():
    """Check sorted snapshot output with no dependencies to confound ordering."""
    snapshot = {
        'version': 1,
        'projects': [{'id': key, 'name': key.title()} for key in ('west', 'east')],
        'items': [{'id': key, 'project': project, 'title': key.title(), 'priority': 2,
                   'state': 'todo', 'dependencies': [], 'evidence': []}
                  for key, project in [('zebra', 'east'), ('ant', 'west')]],
    }
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / 'ordering.sqlite'
        imported = call(db, 'import', snapshot)
        exported = call(db, 'export', {})
        for operation, result in [('import', imported), ('export', exported)]:
            for field, expected in [('projects', ['east', 'west']), ('items', ['ant', 'zebra'])]:
                actual = [row['id'] for row in result[field]]
                if actual != expected:
                    raise ValueError(f'{operation} must return {field} sorted by ID: expected {expected}, got {actual}')
    print('Import and export both returned projects and items sorted by ID.')


def legacy_replaces_existing():
    """Check successful replacement, separately from dependency preservation."""
    project = {'id': 'archive', 'name': 'Archive'}
    legacy = {'version': 0, 'projects': [project], 'items': [
        {'id': 'record', 'project': 'archive', 'title': 'Record', 'priority': 2,
         'done': False, 'dependencies': []},
    ]}
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / 'replacement.sqlite'
        call(db, 'project-add', {'id': 'inbox', 'name': 'Inbox'})
        for key in ('first', 'second'):
            call(db, 'item-add', {'id': key, 'project': 'inbox', 'title': key, 'priority': 1})
        call(db, 'depend', {'id': 'second', 'requires': 'first'})
        try:
            call(db, 'import', legacy)
        except ValueError as exc:
            raise ValueError(f'Version-0 import into a populated database failed: {exc}') from exc
        exported = call(db, 'export', {})
        if exported['projects'] != [project] or [row['id'] for row in exported['items']] != ['record']:
            raise ValueError('Legacy import must replace the old projects and items, not merge them')
    print('Version-0 import replaced the existing projects and items, including items with dependencies.')


def legacy_forward_dependency():
    """Check a dependency whose prerequisite sorts after the dependent."""
    item = {'project': 'archive', 'priority': 2, 'done': False}
    snapshot = {'version': 0, 'projects': [{'id': 'archive', 'name': 'Archive'}], 'items': [
        {**item, 'id': 'appendix', 'title': 'Appendix', 'dependencies': ['report']},
        {**item, 'id': 'report', 'title': 'Report', 'dependencies': []},
    ]}
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / 'forward.sqlite'
        try:
            call(db, 'import', snapshot)
        except ValueError as exc:
            raise ValueError(f'Legacy item appendix can depend on report even though report sorts later: {exc}') from exc
        dependencies = {row['id']: row['dependencies'] for row in call(db, 'export', {})['items']}
        if dependencies != {'appendix': ['report'], 'report': []}:
            raise ValueError(f'Legacy import did not persist the forward dependency: {dependencies}')
    print('Version-0 import preserved a dependency on an item that sorts later.')


if __name__ == '__main__':
    try:
        main()
    except subprocess.TimeoutExpired as exc:
        print((exc.stdout or b'').decode(errors='replace')[-3500:], file=sys.stderr)
        sys.exit(f'Timed out: {exc.cmd}')
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        sys.exit(str(exc))
