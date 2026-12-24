"""Local CI for the two fixed Atlas files only. Never load code from a Pack."""

from hashlib import sha256
import json
import subprocess
import sys
import time
from uuid import uuid4
from tempfile import TemporaryDirectory

from .integrations.ozma.pack import Package


HEAD = b'def identifier(text):\n    return bool(text) and text[0].isalpha() and text.isalnum()\n'
TEST = b'from parser import identifier\n\ndef test_name():\n    assert identifier("a1")\n'

# Only trusted literals enter the interpreter. No checkout, path insertion or test discovery.
_HARNESS = f'''
import sys
def restrict(event, args):
    if event.startswith(('socket.', 'subprocess.', 'os.', 'ctypes.')) or event == 'open':
        raise PermissionError(event)
sys.addaudithook(restrict)
sys.path.clear()
parser = sys.modules['parser'] = type(sys)('parser')
exec({HEAD!r}, vars(parser))
exec({TEST!r})
if not __debug__:
    raise RuntimeError('assertions disabled')
calls = []
def observe(frame, event, arg):
    if event == 'call' and frame.f_code is parser.identifier.__code__:
        calls.append(frame.f_locals['text'])
sys.setprofile(observe)
test_name()
sys.setprofile(None)
if calls != ['a1']:
    raise RuntimeError('unexpected execution path')
print('PASS test_parser.py::test_name')
'''


def verify_candidate(path, generation):
    expected = {'parser.py': HEAD, 'test_parser.py': TEST}
    with Package.open(path) as pack:
        if not generation or pack.head != generation:
            raise ValueError('changed Atlas generation')
        pack.verify(expected=generation)
        for resource in pack.resources(at=generation):
            name = resource.resource_id.removeprefix('file:')
            data = expected.pop(name, None)
            if (data is None or resource.resource_id != 'file:' + name
                    or resource.representation_id != 'native' or resource.kind != 'bytes'
                    or resource.metadata != dict(path=name, git_mode='100644')
                    or resource.size != len(data) or resource.read(0, len(data)) != data):
                raise ValueError('delivery content mismatch')
        if expected:
            raise ValueError('missing Atlas files')


def run_check(path, generation):
    verify_candidate(path, generation)
    with TemporaryDirectory(prefix='atlas-ci-') as cwd:
        result = subprocess.run(
            [sys.executable, '-I', '-S', '-B', '-c', _HARNESS], cwd=cwd, env={},
            stdin=subprocess.DEVNULL, capture_output=True, close_fds=True, timeout=5,
        )
    if result.returncode or result.stderr or result.stdout != b'PASS test_parser.py::test_name\n':
        raise ValueError('Atlas local CI failed')
    observed_ns = str(time.time_ns())
    verify_candidate(path, generation)
    return json.dumps({
        'generation': generation, 'result': result.stdout.decode().strip(),
        'observed_call': 'parser.py::identifier', 'case': 'a1',
        'observation_id': uuid4().hex, 'checked_ns': observed_ns,
        'parser_sha256': sha256(HEAD).hexdigest(), 'test_sha256': sha256(TEST).hexdigest(),
        'harness_sha256': sha256(_HARNESS.encode()).hexdigest(),
    }, sort_keys=True)
