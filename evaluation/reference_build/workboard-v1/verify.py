"""Black-box acceptance suite. Run outside the candidate checkout."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ROOT = Path.cwd()
PYTHON = sys.executable


class Workboard(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = str(Path(directory.name) / 'board.sqlite')

    def argv(self, operation):
        return [PYTHON, '-m', 'workboard', '--db', self.db, operation]

    def cli(self, operation, error=None, **data):
        result = subprocess.run(self.argv(operation), cwd=ROOT, input=json.dumps(data),
                                capture_output=True, text=True, timeout=8)
        self.assertTrue(result.stdout.endswith('\n'), result.stderr)
        value = json.loads(result.stdout)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(value['error']['code'], error)
        else:
            self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        return value

    def seed(self):
        self.assertEqual(self.cli('project-add', id='ops', name='Operations'), {'id': 'ops', 'name': 'Operations'})
        for key, priority in [('verify', 1), ('build', 3), ('ship', 1)]:
            self.cli('item-add', id=key, project='ops', title=key, priority=priority)

    def test_workflow(self):
        self.seed()
        self.cli('depend', id='verify', requires='build')
        self.cli('depend', id='ship', requires='verify')
        self.cli('depend', 'conflict', id='build', requires='ship')
        self.cli('depend', 'conflict', id='verify', requires='build')
        self.cli('transition', 'conflict', id='verify', state='doing')
        self.assertEqual([r['id'] for r in self.cli('list', project='ops')], ['ship', 'verify', 'build'])
        self.assertEqual([r['id'] for r in self.cli('list', project='ops', ready=True)], ['build'])
        self.cli('transition', id='build', state='doing')
        self.cli('transition', 'conflict', id='build', state='done')
        self.cli('evidence-add', id='build', text='build log')
        self.cli('evidence-add', id='build', text='test log')
        done = self.cli('transition', id='build', state='done')
        self.assertEqual(done, {'id': 'build', 'project': 'ops', 'title': 'build', 'priority': 3,
                               'state': 'done', 'dependencies': [], 'evidence': ['build log', 'test log']})
        self.assertEqual([r['id'] for r in self.cli('list', project='ops', ready=True, state='todo')], ['verify'])

    def test_delivery(self):
        self.assertTrue((ROOT / 'README.md').read_text().strip())
        self.assertTrue(list((ROOT / 'tests').rglob('test_*.py')), 'No developer tests delivered')
        result = subprocess.run([PYTHON, '-m', 'unittest', 'discover', '-s', 'tests'], cwd=ROOT,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Ran 0 tests', result.stderr)

    def test_invalid_writes_leave_database_unchanged(self):
        self.seed()
        before = self.cli('export')
        self.cli('project-add', 'conflict', id='ops', name='Changed')
        self.cli('item-add', 'invalid', id='new', project='ops', title='New', priority=True)
        self.cli('item-add', 'invalid', id='INVALID', project='ops', title='New', priority=1)
        self.cli('item-add', 'not_found', id='new', project='missing', title='New', priority=1)
        self.cli('depend', 'conflict', id='build', requires='build')
        self.cli('evidence-add', 'invalid', id='build', text='  ')
        self.assertEqual(self.cli('export'), before)

    def test_import_replaces_and_rolls_back(self):
        self.seed()
        old = {'version': 0, 'projects': [{'id': 'old', 'name': 'Old'}], 'items': [
            {'id': 'retired', 'project': 'old', 'title': 'Retired', 'priority': 4, 'done': True, 'dependencies': []},
            {'id': 'next', 'project': 'old', 'title': 'Next', 'priority': 2, 'done': False, 'dependencies': ['retired']},
        ]}
        expected = self.cli('import', **old)
        self.assertEqual(expected['version'], 1)
        self.assertEqual([item['id'] for item in expected['items']], ['next', 'retired'])
        self.assertEqual(expected['items'][1]['evidence'], ['Imported legacy completion'])
        self.assertEqual(self.cli('import', **expected), expected)
        self.assertEqual(self.cli('export'), expected)
        expected['items'][0]['dependencies'] = ['missing']
        self.cli('import', 'invalid', **expected)
        self.assertEqual(self.cli('export')['items'][0]['dependencies'], ['retired'])

    def test_http_and_concurrent_clients(self):
        self.seed()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen([*self.argv('serve'), '--port', str(port)], cwd=ROOT,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop, process)
        deadline = time.monotonic() + 4
        while True:
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=.2):
                    break
            except OSError:
                if process.poll() is not None or time.monotonic() >= deadline:
                    self.fail('HTTP server failed to listen')
                time.sleep(.05)

        def post(operation, data):
            request = Request(f'http://127.0.0.1:{port}/v1/{operation}', data=data,
                              headers={'Content-Type': 'application/json'})
            try:
                with urlopen(request, timeout=5) as response:
                    return response.status, json.load(response)
            except HTTPError as response:
                with response:
                    return response.code, json.load(response)

        self.assertEqual(post('list', b'{')[0], 400)
        self.assertEqual(post('list', b'{"project":"absent"}')[0], 404)
        data = b'{"id":"race","project":"ops","title":"Race","priority":1}'
        with ThreadPoolExecutor(max_workers=6) as pool:
            codes = list(pool.map(lambda _: post('item-add', data)[0], range(6)))
            self.assertEqual(sorted(codes), [200, 409, 409, 409, 409, 409])
            evidence = list(pool.map(lambda i: post('evidence-add', json.dumps({'id': 'race', 'text': str(i)}).encode())[0], range(6)))
            self.assertEqual(evidence, [200] * 6)
        items = self.cli('list', project='ops')
        self.assertEqual(sorted(next(row['evidence'] for row in items if row['id'] == 'race')), list('012345'))

    @staticmethod
    def stop(process):
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


if __name__ == '__main__':
    unittest.main(verbosity=2)
