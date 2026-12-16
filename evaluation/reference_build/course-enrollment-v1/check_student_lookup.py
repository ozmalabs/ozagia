"""Run public student lookup checks through the CLI."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--validate-requests', action='store_true')
    validate_requests = parser.parse_args().validate_requests
    command = ['-m', 'enrollment', 'catalog.json', 'requests.json', 'student', 'b']
    expected = {'id': 'b', 'decisions': [{'course': 'X', 'status': 'full'}]}
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / 'catalog.json').write_text(json.dumps([
            {'id': 'X', 'seats': 1, 'requires': [], 'slots': []},
        ]), encoding='utf-8')
        requests = [
            {'id': student, 'completed': [], 'choices': ['X']} for student in ('b', 'a')
        ]
        (root / 'requests.json').write_text(json.dumps(requests), encoding='utf-8')
        argv = [str(root / arg) if arg.endswith('.json') else arg for arg in command]
        result = subprocess.run([sys.executable, '-B', *argv], capture_output=True, text=True, timeout=5)
        if validate_requests:
            requests[1]['completed'] = ['unknown-course']
            (root / 'requests.json').write_text(json.dumps(requests), encoding='utf-8')
            invalid = subprocess.run([sys.executable, '-B', *argv], capture_output=True, text=True, timeout=5)
    try:
        actual = json.loads(result.stdout)
    except ValueError:
        actual = None
    if result.returncode != 0 or result.stderr or actual != expected:
        print(f'python {" ".join(command)}: expected exit 0 and {expected!r}; got exit {result.returncode}.')
        print(f'stdout: {result.stdout.strip()}\nstderr: {result.stderr.strip()}')
        return 1
    if validate_requests:
        if invalid.returncode != 2 or invalid.stdout or not invalid.stderr.strip() or 'Traceback' in invalid.stderr:
            print(f'python {" ".join(command)} with unknown-course in student a\'s completed list: '
                  f'expected exit 2, empty stdout, and a diagnostic; got exit {invalid.returncode}.')
            print(f'stdout: {invalid.stdout.strip()}\nstderr: {invalid.stderr.strip()}')
            return 1
        print('Valid lookup passed; lookup rejected the unknown completion in another student record.')
        return 0
    print(f'python {" ".join(command)}: exit 0 and expected student record.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
