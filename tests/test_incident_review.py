import json
import subprocess

import pytest

from ozagia import incident_review_cli as cli
from ozagia.core import incident_review as audit

TEST = '''import importlib.util
class Evolution:
    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'optional')
    def test_delegation(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
'''


@pytest.mark.parametrize('source', [TEST.replace('skipUnless', 'skipIf'), TEST.replace('find_spec', 'wrong'),
                                    TEST.replace('test_delegation', 'disabled'), 'invalid syntax!', '',
                                    TEST.replace('import importlib.util', '# missing')])
def test_unknown_shapes_hold(source):
    assert audit.inspect('ozma-sdk', source)[0] == 'hold'


def test_cli(tmp_path, capsys):
    def git(*args):
        return subprocess.check_output(['git', '-C', tmp_path, '-c', 'user.name=test', '-c',
                                        'user.email=test@example.invalid', *args])

    git('init', '-q', '--template=')
    path = tmp_path / audit.RULES['ozma-sdk']['path']
    path.parent.mkdir(parents=True)
    for content in [TEST, '\n'.join(TEST.splitlines()[:2] + TEST.splitlines()[3:]), TEST]:
        path.write_text(content)
        git('add', '.')
        git('commit', '-qm', 'test')
    path.write_text('raise AssertionError')
    args = ['--project', 'ozma-sdk', '--root', str(tmp_path), '--range']
    assert cli.main(args + ['HEAD~2..HEAD~1']) == 1
    bad = json.loads(capsys.readouterr().out)
    assert cli.main(args + ['HEAD~1..HEAD']) == 0
    good = json.loads(capsys.readouterr().out)
    assert bad['fingerprint'] == good['fingerprint']
    assert bad['after'] == good['before'] and bad['after']['score'] == good['after']['score'] == 2
    assert good['approval'] is None
    path.unlink()
    git('commit', '-qam', 'delete')
    assert cli.main(args + ['HEAD~1..HEAD']) == 2
    assert json.loads(capsys.readouterr().out)['after']['score'] == 0
    assert cli.main(args + ['HEAD...HEAD']) == 2


def test_suite():
    suite = '''for path in json.load(sys.stdin):
    p=Path(path)
    suite_dir=str(p.parent.resolve())
    sys.path.insert(0,suite_dir)
    module=__import__(p.stem)
    sys.path[:]=[entry for entry in sys.path if entry is not suite_dir]'''
    for last, expected in [(suite, 'pass'), (suite.replace('is not', '!='), 'hold'),
                           (suite.rsplit('\n', 1)[0] + '\n    sys.path.pop(0)', 'fail')]:
        assert audit.inspect('ozagia', "SUITE = '''" + last + "'''")[0] == expected
