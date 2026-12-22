"""The native agent loop (ozagia.harness.native) against a local stub server.

No model and no network endpoint is called: `StubLLM` is an OpenAI-compatible
server on 127.0.0.1 that answers from a scripted queue and records requests.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from ozagia.core import code_review
from ozagia.core import memory as M
from ozagia.core import temp_space as TS
from ozagia.core.memory import DevMemory, build_index
from ozagia.eval.agent import make_driver
from ozagia.harness import native
from ozagia.harness import tools as T
from ozagia.harness.native import ModelError

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"


def test_native_text_answer_rejects_nonempty_truncated_output():
    response = {"choices": [{
        "message": {"role": "assistant", "content": "partial but plausible"},
        "finish_reason": "length",
    }]}
    with pytest.raises(ModelError, match="incomplete"):
        native._text_answer(response)


# --------------------------------------------------------------------------- #
# the stub server
# --------------------------------------------------------------------------- #
def tool_call(name: str, args: Any, call_id: str | None = None) -> dict:
    """One tool call; `args` a dict (sent as JSON) or a raw string."""
    return {"id": call_id or f"call_{name}", "type": "function",
            "function": {"name": name,
                         "arguments": args if isinstance(args, str)
                         else json.dumps(args)}}


def reply(*calls: dict, content: str | None = None, usage: dict | None = None,
          **extra: Any) -> dict:
    msg: dict[str, Any] = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = list(calls)
    doc = {"id": "cmpl", "object": "chat.completion",
           "choices": [{"index": 0, "message": msg,
                        "finish_reason": "tool_calls" if calls else "stop"}],
           "usage": usage or {"prompt_tokens": 10, "completion_tokens": 2}}
    doc.update(extra)
    return doc


def final(text: str = "Fixed.", **kw: Any) -> dict:
    return reply(content=text, **kw)


def test_run_fails_closed_for_truncated_and_malformed_responses(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "created.txt"
    truncated = reply(tool_call("write", {"path": "created.txt", "content": "partial"}),
                      content="partial")
    truncated["choices"][0]["finish_reason"] = "length"
    malformed = reply(content="")
    malformed["choices"][0]["finish_reason"] = "tool_calls"
    with StubLLM([truncated]) as stub:
        summary = _run(stub, repo, tmp_path / "length-log")
    assert summary["stopped"] == "error" and summary["exit_code"] != 0
    assert "length" in summary["error"]
    assert not target.exists()

    with StubLLM([malformed]) as stub:
        summary = _run(stub, repo, tmp_path / "malformed-log")
    assert summary["stopped"] == "error" and summary["exit_code"] != 0
    assert "no tool calls" in summary["error"]


def test_run_fails_closed_on_content_filter(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    response = reply(content="filtered")
    response["choices"][0]["finish_reason"] = "content_filter"
    with StubLLM([response]) as stub:
        summary = _run(stub, repo, tmp_path / "filter-log")
    assert summary["stopped"] == "error" and summary["exit_code"] != 0
    assert "content_filter" in summary["error"]


def status(code: int, body: str = "busy") -> dict:
    return {"_status": code, "_body": body}


def sleep(seconds: float, then: dict | None = None) -> dict:
    return {"_sleep": seconds, "_then": then or final()}


class StubLLM:
    """A scripted OpenAI-compatible server. `responses` is consumed in order
    by POST /v1/chat/completions; when it is empty the reply is `final()`.
    GET /v1/models lists `models`."""

    def __init__(self, responses: list[dict] | None = None,
                 models: tuple[str, ...] = ("stub-model",)) -> None:
        self.queue = list(responses or [])
        self.models = models
        self.requests: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def _send(self, code: int, doc: Any) -> None:
                data = (doc if isinstance(doc, str) else json.dumps(doc)).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except OSError:
                    pass

            def _record(self, body: Any) -> None:
                with stub.lock:
                    stub.requests.append({"method": self.command,
                                          "path": self.path,
                                          "headers": dict(self.headers),
                                          "body": body})

            def do_GET(self) -> None:
                self._record(None)
                if self.path.rstrip("/").endswith("/models"):
                    self._send(200, {"object": "list", "data": [
                        {"id": m, "object": "model"} for m in stub.models]})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self) -> None:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"null")
                self._record(body)
                with stub.lock:
                    item = stub.queue.pop(0) if stub.queue else final()
                if "_sleep" in item:
                    time.sleep(item["_sleep"])
                    item = item["_then"]
                if "_status" in item:
                    self._send(item["_status"], {"error": item["_body"]})
                else:
                    self._send(200, item)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def posts(self) -> list[dict[str, Any]]:
        return [r for r in self.requests if r["method"] == "POST"]

    def __enter__(self) -> "StubLLM":
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()


# --------------------------------------------------------------------------- #
# fixture repository
# --------------------------------------------------------------------------- #
BROKEN = "def add(a, b):\n    return a - b\n"
TEST_SRC = ("from pkg.mod import add\n\n\n"
            "def test_add():\n    assert add(1, 2) == 3\n")


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                    "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def layout(monkeypatch):
    monkeypatch.setattr(M, "SOURCE_DIRS", (".",))
    monkeypatch.setattr(M, "TEST_DIRS", ("tests",))
    monkeypatch.setattr(M, "DOC_GLOBS", ())
    monkeypatch.setattr(M, "ALL_DOC_GLOBS", ())
    monkeypatch.setattr(M, "IMPORT_ROOTS", ())
    monkeypatch.setattr(M, "_PATH_RE", M.path_mention_re(["pkg", "tests"]))
    for name in ("OZAGIA_CONFIG", "OZAGIA_ADAPTERS", "OZAGIA_STATE_DIR"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def repo(tmp_path: Path, layout) -> Path:
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "mod.py").write_text(BROKEN, encoding="utf-8")
    (root / "tests" / "test_mod.py").write_text(TEST_SRC, encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    return root


@pytest.fixture
def mem(repo: Path, tmp_path: Path) -> DevMemory:
    dump = tmp_path / "state" / "graph.json"
    build_index(repo, dump, include_docs="none", include_git=False)
    return DevMemory(dump, tmp_path / "state" / "journal.jsonl", root=repo)


PYTEST = f"{sys.executable} -m pytest -q -p no:cacheprovider tests/test_mod.py"


def _fix_script(test_cmd: str = PYTEST) -> list[dict]:
    return [
        reply(tool_call("read", {"path": "pkg/mod.py"}, "c1")),
        reply(tool_call("edit", {"path": "pkg/mod.py",
                                 "oldString": "return a - b",
                                 "newString": "return a + b"}, "c2")),
        reply(tool_call("shell", {"command": test_cmd,
                                  "description": "run tests"}, "c3")),
        final("The sign was wrong; fixed and tests pass."),
    ]


def _run(stub: StubLLM, workdir: Path, log: Path, **kw: Any) -> dict:
    kw.setdefault("mode", "plain")
    return native.run(workdir, "addition gives the wrong sign",
                      base_url=stub.url, model="stub-model", log_dir=log, **kw)


def _steps(log: Path) -> list[dict]:
    return [json.loads(line) for line in
            (log / "transcript.jsonl").read_text(encoding="utf-8").splitlines()]


def test_recover_structured_read_before_dispatch(tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    (repo / 'a.py').write_text('source sentinel\n')
    call = tool_call('read.read', json.dumps(json.dumps({'filePath': 'a.py', 'limit': '1'})))
    with StubLLM([reply(call), final()]) as stub:
        summary = _run(stub, repo, tmp_path / 'log', allowed_tools={'read'})
    assert summary['tools_by_name'] == {'read': 1}
    step = _steps(tmp_path / 'log')[0]
    assert step['recovered_reads'] == [0]
    assert 'source sentinel' in step['tools'][0]['output']
    with StubLLM([reply(call), final()]) as stub:
        _run(stub, repo, tmp_path / 'denied', allowed_tools={'glob'})
    denied = _steps(tmp_path / 'denied')[0]
    assert 'recovered_reads' not in denied and denied['tools'][0]['is_error']


def _tool_msgs(body: dict) -> list[dict]:
    return [m for m in body["messages"] if m["role"] == "tool"]


@pytest.fixture
def bootstrap_b4_replay(tmp_path, layout, monkeypatch):
    """Native-only B4 canary: interrupt after commit, reconcile, then repair."""
    from ozagia.edit.code_edit import CodeEditError
    from ozagia.edit.span_edit import apply_span_edit
    from ozagia.edit.txn import sha256_bytes
    from ozagia.core.model_graph import ModelNode
    from ozagia.eval.fulfillment_build import developer_tests
    from ozagia.eval.reference_build import sandbox_check
    from ozagia.eval.route_evidence import SCHEMA, replay, route_profile
    from ozagia.harness.context_handover import workspace_pin

    root = tmp_path / 'repo'
    root.mkdir()
    tests = root / 'tests'
    tests.mkdir()
    target = root / 'calculator.py'
    target.write_text(BROKEN + '\nif __name__ == "__main__":\n    import sys\n'
                      '    print(add(*map(int, sys.argv[1:])))\n')
    (tests / 'test_calculator.py').write_text(
        'from unittest import TestCase\nfrom calculator import add\n\n'
        'class CalculatorTests(TestCase):\n'
        '    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n')
    verifier = tmp_path / 'verify.py'
    verifier.write_text(
        'import subprocess, sys\n'
        'for a, b, expected in ((-4, 6, 2), (7, 0, 7), (3, -5, -2)):\n'
        '    check = subprocess.run([sys.executable, "-B", "-m", "calculator", str(a), str(b)],\n'
        '                           capture_output=True, text=True, timeout=3)\n'
        '    assert (check.returncode, check.stdout, check.stderr) == (0, f"{expected}\\n", ""), check\n')
    verifier_sha256 = sha256_bytes(verifier.read_bytes())
    _git(root, 'init', '-q')
    _git(root, 'add', '.')
    _git(root, 'commit', '-qm', 'Disposable calculator baseline')
    state = tmp_path / 'state'
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(state))
    monkeypatch.setenv('NO_PROXY', '127.0.0.1')
    backups = state / 'edits' / 'backups'

    original = target.read_bytes()
    base_pin = workspace_pin(root)
    header = 'def add(a, b):\n'
    first_edit = {'path': target.name, 'oldString': header, 'newString': header + '    b = -b + 1\n'}
    preview = apply_span_edit(root, target.name, header, first_edit['newString'])
    assert base_pin and preview['ok'] and not preview['applied']
    assert preview['base_sha256'] == sha256_bytes(original)
    assert target.read_bytes() == original and not backups.exists()
    plan = 'Inspect the addition function, apply a candidate, and run tests before reporting.'
    checkpoint = {'model': 'stub-model', 'call_id': 'candidate-edit', 'scope': [target.name], 'plan': plan,
                  'workspace_before': base_pin, 'edit': first_edit, 'preview': preview}
    checkpoint_file = tmp_path / 'checkpoint.json'
    checkpoint_file.write_text(json.dumps(checkpoint, indent=2))
    route_file = tmp_path / 'route-events.jsonl'
    route = route_profile(ModelNode(
        id='fixture/stub-model', provider='fixture', model='stub-model', family='scripted', variant='default',
        type='chat', size_class='unknown', params_total_b=None, params_active_b=None, context=None,
        input_cost=None, output_cost=None, modalities_in=('text',), modalities_out=('text',),
        capabilities=('tools',), tool_formats=('openai',), local=True, status='fixture', source='script',
        confidence='fixture', notes='', catalog_source='', profile_source='b4-canary',
    ), deployment='b4-loopback', model_revision='b4-script-v1', harness='ozagia.native/plain',
        tool_protocol='openai', context_strategy='fresh-brief')

    def emit(attempt, kind, data, *, suffix=None):
        event = {'schema': SCHEMA, 'id': f'{attempt}:{suffix or kind}', 'scope': 'b4-fixture',
                 'task_revision': base_pin, 'attempt': attempt, 'phase': 'implementation',
                 'route_id': route['id'], 'kind': kind, 'data': data,
                 'recorded_at': datetime.now(timezone.utc).isoformat()}
        with route_file.open('a', encoding='utf-8') as log:
            log.write(json.dumps(event, allow_nan=False) + '\n')
        return event

    def start_attempt(attempt, workspace):
        emit(attempt, 'decision', {'route': route, 'graph_snapshot': None, 'policy': 'scripted-single-route-v1',
                                  'estimator': None, 'exclusions': [], 'predictions': None, 'probability': None})
        emit(attempt, 'start', {'workspace': workspace})

    def finish_attempt(attempt, status, workspace, *, failure=None, intervention=None, **measurements):
        emit(attempt, 'finish', {'status': status, 'workspace': workspace, 'failure': failure,
                               'intervention': intervention, 'evidence': [f'{attempt}/transcript.jsonl'],
                               'measurements': {
                                   'wall_s': None, 'provider_requests': None, 'tool_calls': None,
                                   'tokens_in': None, 'tokens_out': None, 'cost_usd': None,
                                   'model_ms': None, 'tool_ms': None,
                               } | measurements})

    def project():
        return replay(map(json.loads, route_file.read_text().splitlines()), scope='b4-fixture')

    # Fault injection wraps the real transaction in a separate process. SIGINT lands
    # after atomic replace and before the edit tool can return or log its result.
    child = '''
import signal, sys
from ozagia.edit import span_edit
from ozagia.harness import native

write_source = span_edit.write_source

def interrupt_after_commit(*args, **kwargs):
    if sys.argv[4] == 'after':
        write_source(*args, **kwargs)
    signal.raise_signal(signal.SIGINT)

span_edit.write_source = interrupt_after_commit
native.run(sys.argv[1], 'Inspect, plan and repair addition.', mode='plain',
           base_url=sys.argv[2], model='stub-model', log_dir=sys.argv[3],
           allowed_tools={'read', 'edit'}, transactional_edits=True,
           max_steps=4, timeout_s=10)
'''
    initial_log = tmp_path / 'interrupted'
    initial_script = [reply(tool_call('read', {'path': target.name}, 'inspect')),
                      reply(tool_call('edit', first_edit, 'candidate-edit'), content=plan)]
    with StubLLM(initial_script) as stub:
        start_attempt('interrupted', base_pin)
        start = time.monotonic()
        interrupted = subprocess.run([sys.executable, '-c', child, str(root), stub.url, str(initial_log), 'after'],
                                     capture_output=True, text=True, timeout=15)
        interrupted_seconds = time.monotonic() - start
        posts = stub.posts()
    (initial_log / 'stderr.log').write_text(interrupted.stderr)
    assert interrupted.returncode == 0 and interrupted.stderr == ''
    assert len(posts) == 2 and all(post['body']['model'] == 'stub-model' for post in posts)
    assert 'return a - b' in _tool_msgs(posts[-1]['body'])[0]['content']
    interrupted_steps = _steps(initial_log)
    interrupted_tools = [tool for entry in interrupted_steps for tool in entry['tools']]
    assert [tool['id'] for tool in interrupted_tools] == ['inspect', 'candidate-edit']
    assert interrupted_tools[-1]['interrupted'] is True
    assert interrupted_tools[-1]['effect_uncertain'] is True
    assert interrupted_tools[-1]['is_error'] is True
    interrupted_summary = json.loads((initial_log / 'summary.json').read_text())
    assert interrupted_summary['stopped'] == 'interrupted'
    assert interrupted_summary['exit_code'] == 1
    assert project()['attempts'][0]['status'] == 'uncertain'

    recovery_start = time.monotonic()
    saved = json.loads(checkpoint_file.read_text())
    pending = saved['edit']
    candidate = target.read_bytes()
    recovery_pin = workspace_pin(root)
    assert recovery_pin and recovery_pin != saved['workspace_before']
    assert sha256_bytes(candidate) == saved['preview']['new_sha256']
    first_backup, = backups.iterdir()
    assert sha256_bytes(first_backup.read_bytes()) == saved['preview']['base_sha256']
    assert candidate.count(b'b = -b + 1') == 1
    # The old span still matches: dropping the base hash could apply this edit twice.
    assert apply_span_edit(root, target.name, pending['oldString'], pending['newString'])['ok']
    with pytest.raises(CodeEditError, match='stale base'):
        apply_span_edit(root, target.name, pending['oldString'], pending['newString'],
                        base_sha256=saved['preview']['base_sha256'], write=True)
    assert list(backups.iterdir()) == [first_backup] and target.read_bytes() == candidate
    finish_attempt('interrupted', 'interrupted', recovery_pin, failure='lost_edit_reply',
                   intervention='reconciled_committed_no_replay', wall_s=interrupted_seconds,
                   provider_requests=len(posts), tool_calls=2, tokens_in=20, tokens_out=4)
    reconciliation_seconds = time.monotonic() - recovery_start
    before_review = sandbox_check(root, verifier, 10)
    assert before_review['returncode'] == 1 and 'AssertionError' in before_review['stderr']

    repair = {'path': target.name, 'oldString': 'b = -b + 1\n    return a - b', 'newString': 'return a + b'}
    resumed_script = [reply(tool_call('read', {'path': target.name}, 'recover-read')),
                      reply(tool_call('run_tests', {}, 'test-candidate')),
                      reply(tool_call('edit', repair, 'repair')),
                      reply(tool_call('run_tests', {}, 'test-repair')),
                      final('Repaired addition; developer tests passed. Independent review pending.')]
    resumed_log = tmp_path / 'resumed'
    test_pins = []

    def test_current_workspace(remaining):
        before = workspace_pin(root)
        result = developer_tests(root, remaining)
        assert before and before == workspace_pin(root)
        test_pins.append({'workspace': before, **result['test_run']})
        return result

    with StubLLM(resumed_script) as stub:
        start_attempt('resumed', recovery_pin)
        resume_start = time.monotonic()
        result = native.run(root, 'Recover the calculator task. The candidate edit already committed. '
                            'Inspect and test the current state; do not replay the candidate edit.',
                            mode='plain', base_url=stub.url, model=saved['model'], log_dir=resumed_log,
                            allowed_tools={'read', 'edit'}, transactional_edits=True,
                            run_tests=test_current_workspace, max_steps=6, timeout_s=20)
        resumed_posts = stub.posts()
    assert result['stopped'] == 'done' and result['exit_code'] == 0 and len(resumed_posts) == 5
    assert 'exit 1' in _tool_msgs(resumed_posts[2]['body'])[-1]['content']
    assert 'exit 0' in _tool_msgs(resumed_posts[-1]['body'])[-1]['content']
    assert 'Independent review pending.' in result['final_text']
    assert {tool['function']['name'] for tool in resumed_posts[0]['body']['tools']} == {'read', 'edit', 'run_tests'}
    resumed_steps = _steps(resumed_log)
    resumed_tools = [tool for entry in resumed_steps for tool in entry['tools']]
    receipts = [tool for tool in resumed_tools if 'edit_receipt' in tool]
    assert [tool['id'] for tool in receipts] == ['repair']
    assert receipts[0]['edit_receipt']['base_sha256'] == sha256_bytes(candidate)
    assert sorted(path.read_bytes() for path in backups.iterdir()) == sorted([original, candidate])
    final_pin = workspace_pin(root)
    assert final_pin and final_pin != recovery_pin
    assert [(row['workspace'], row['exit_code'], row['timed_out']) for row in test_pins] == [
        (recovery_pin, 1, False), (final_pin, 0, False)]
    assert subprocess.check_output(['git', 'status', '--porcelain'], cwd=root, text=True) == ' M calculator.py\n'

    finish_attempt('resumed', 'completed', final_pin, intervention='fresh_recovery_brief',
                   provider_requests=len(resumed_posts), model_ms=sum(step['ms'] for step in resumed_steps),
                   tool_ms=sum(tool['ms'] for tool in resumed_tools), **{key: result[key] for key in
                   ('wall_s', 'tool_calls', 'tokens_in', 'tokens_out', 'cost_usd')})
    assert project()['observations'] == []
    after_review = sandbox_check(root, verifier, 10)
    assert after_review['returncode'] == 0 and not after_review['timed_out']
    assert final_pin == workspace_pin(root)
    assert verifier_sha256 == sha256_bytes(verifier.read_bytes())
    rubric = 'calculator-cli-v1'
    def review_artifact(name, result):
        path = tmp_path / name
        path.write_text(json.dumps({'verifier_sha256': verifier_sha256, 'workspace': final_pin, **result}, indent=2))
        return f'{name}#sha256:{sha256_bytes(path.read_bytes())}'

    accepted = {'result': 'accepted', 'workspace': final_pin, 'evidence': review_artifact('review-1.json', after_review),
                'rubric': rubric, 'dimensions': {}, 'supersedes': None}
    first_verdict = emit('resumed', 'verdict', accepted, suffix='review-1')
    with route_file.open('a', encoding='utf-8') as log:
        log.write(json.dumps(first_verdict) + '\n')
    assert len(project()['observations']) == 1
    reopened = emit('resumed', 'verdict', accepted | {'result': 'reopened', 'supersedes': first_verdict['id']},
                    suffix='reopen')
    assert project()['observations'] == []
    # A later independent rerun resolves the scripted reopen on the same pin.
    corrected_review = sandbox_check(root, verifier, 10)
    assert corrected_review['returncode'] == 0 and workspace_pin(root) == final_pin
    corrected = emit('resumed', 'verdict', accepted | {'supersedes': reopened['id'],
                     'evidence': review_artifact('review-2.json', corrected_review)}, suffix='review-2')

    cancelled_log = tmp_path / 'cancelled'
    start_attempt('cancelled', final_pin)
    with StubLLM(initial_script) as stub:
        start = time.monotonic()
        cancelled = subprocess.run([sys.executable, '-c', child, str(root), stub.url, str(cancelled_log), 'before'],
                                   capture_output=True, text=True, timeout=15)
        cancel_seconds = time.monotonic() - start
        assert cancelled.returncode == 0 and cancelled.stderr == '' and len(stub.posts()) == 2
    cancelled_tools = [tool for entry in _steps(cancelled_log) for tool in entry['tools']]
    assert [tool['id'] for tool in cancelled_tools] == ['inspect', 'candidate-edit']
    assert cancelled_tools[-1]['interrupted'] is True
    assert cancelled_tools[-1]['effect_uncertain'] is True
    assert json.loads((cancelled_log / 'summary.json').read_text())['stopped'] == 'interrupted'
    assert workspace_pin(root) == final_pin and len(list(backups.iterdir())) == 2
    finish_attempt('cancelled', 'cancelled', final_pin, intervention='scripted_sigint_before_commit',
                   wall_s=cancel_seconds, provider_requests=2, tool_calls=2, tokens_in=20, tokens_out=4)

    start_attempt('outage', final_pin)
    with StubLLM([status(503)] * 3) as stub:
        outage = native.run(root, 'Read the calculator source.', mode='plain', base_url=stub.url,
                            model=route['model'], log_dir=tmp_path / 'outage', allowed_tools={'read'}, timeout_s=10)
        outage_requests = len(stub.posts())
    assert outage_requests == 3 and outage['stopped'] == 'error' and 'HTTP 503' in outage['error']
    finish_attempt('outage', 'provider_outage', final_pin, failure='http_503', wall_s=outage['wall_s'],
                   provider_requests=outage_requests, tool_calls=outage['tool_calls'])
    assert workspace_pin(root) == final_pin and len(list(backups.iterdir())) == 2
    projection = project()
    assert projection['events'] == len(route_file.read_text().splitlines()) - 1
    assert [row['status'] for row in projection['attempts']] == ['interrupted', 'completed', 'cancelled', 'provider_outage']
    assert [row['event_id'] for row in projection['observations']] == [corrected['id']]
    events = list(map(json.loads, route_file.read_text().splitlines()))
    assert replay(events, scope='unrelated')['attempts'] == []
    assert replay(events, scope='b4-fixture') == projection
    with pytest.raises(ValueError, match='conflicting route event id'):
        replay([*events, corrected | {'recorded_at': 'different'}], scope='b4-fixture')
    rejected = corrected | {'id': 'resumed:alternative-correction', 'data': corrected['data'] |
                            {'result': 'rejected', 'supersedes': corrected['id']}}
    alternative = replay([*events, rejected], scope='b4-fixture')
    assert [row['result'] for row in alternative['observations']] == ['rejected']
    assert alternative['attempts'][0]['finish'] == projection['attempts'][0]['finish']
    with pytest.raises(ValueError, match='invalid independent verdict'):
        stale = rejected | {'data': rejected['data'] | {'workspace': base_pin}}
        replay([*events, stale], scope='b4-fixture')
    (tmp_path / 'b4-report.json').write_text(json.dumps({
        'checkpoint': checkpoint_file.name,
        'route_evidence': route_file.name,
        'interrupted': {'status': 'lost_edit_reply', 'returncode': interrupted.returncode,
                        'wall_seconds': round(interrupted_seconds, 3), 'provider_requests': len(posts),
                        'fixture_usage': [row['usage'] for row in initial_script],
                        'completed_tool_records': 1, 'unacknowledged_tool': 'edit', 'native_summary': None},
        'reconciliation': {'status': 'committed_no_replay', 'workspace': recovery_pin,
                           'seconds': round(reconciliation_seconds, 3),
                           'seconds_to_resume': round(resume_start - recovery_start, 3)},
        'resumed': {'summary': result, 'test_receipts': test_pins},
        'review': {'verifier_sha256': verifier_sha256,
                   'before': {'workspace': recovery_pin, **before_review},
                   'after': {'workspace': final_pin, **after_review}},
    }, indent=2))
    return route_file


def test_bootstrap_b4_lost_edit_reply(bootstrap_b4_replay):
    assert bootstrap_b4_replay.is_file()


def test_bootstrap_b4_route_request_boundary():
    from ozagia.eval.route_evidence import replay
    from ozagia.eval.route_request import build_request

    projection = replay([], scope='authorized')
    plan = {'snapshot': 'cold-start', 'scope': 'authorized', 'phase': 'implementation',
            'rubric': 'fixture-v1', 'policy': {}, 'routes': []}
    assert build_request(projection, plan)['replay'] == projection
    with pytest.raises(ValueError, match='validated MR0 replay projection'):
        build_request([], plan)
    with pytest.raises(ValueError, match='scope does not match'):
        build_request(projection, plan | {'scope': 'restricted'})
    with pytest.raises(ValueError, match='plan must supply'):
        build_request(projection, plan | {'replay': replay([], scope='restricted')})


def test_bootstrap_b4_mr1_cli(tmp_path, request):
    from ozagia.eval.route_evidence import replay
    from ozagia.eval.route_request import build_request

    manifest_path = os.environ.get('OZAGIA_MR1_MANIFEST')
    if not manifest_path:
        pytest.skip('set OZAGIA_MR1_MANIFEST to the external route-policy/Cargo.toml')
    manifest = Path(manifest_path).resolve(strict=True)
    events_path = request.getfixturevalue('bootstrap_b4_replay')
    events = list(map(json.loads, events_path.read_text().splitlines()))
    projection = replay(events, scope='b4-fixture')
    candidate = projection['attempts'][0]['decision']['data']['route']
    plan = {
        'snapshot': 'b4-cli-v1', 'scope': 'b4-fixture', 'phase': 'implementation', 'rubric': 'calculator-cli-v1',
        'policy': {'objective': 'highest_quality', 'confidence': 'P95', 'min_acceptance': 0.0},
        'routes': [{key: candidate[key] for key in ('id', 'catalog_id', 'model_revision', 'execution')}
                   | {'eligible': True, 'available': True, 'local': True}],
    }

    plan_path, replay_path = tmp_path / 'plan.json', tmp_path / 'replay.json'
    plan_path.write_text(json.dumps(plan))
    replay_path.write_text(json.dumps(projection))
    adapter = [sys.executable, '-m', 'ozagia.eval.route_request', str(replay_path), str(plan_path)]
    encoded = subprocess.check_output(adapter, text=True, timeout=10)
    expected = build_request(projection, plan)
    assert json.loads(encoded) == expected
    assert expected['replay'] == projection
    expected['routes'][0]['execution'].clear()
    expected['replay']['attempts'].clear()
    assert plan['routes'][0]['execution'] and projection['attempts']

    target = tmp_path / 'route-policy-target'
    subprocess.run(['cargo', 'build', '--locked', '--offline', '--quiet', '--manifest-path', str(manifest),
                    '--target-dir', str(target)], check=True, timeout=120)
    cli = [str(target / 'debug' / 'ozagia-route-policy')]

    def simulate(payload):
        result = subprocess.run(cli, input=payload, capture_output=True, text=True, timeout=10, check=True)
        assert result.stderr == ''
        return json.loads(result.stdout)

    report = simulate(encoded)
    assert report['schema'] == 'ozagia.route-report.v1' and report['snapshot'] == plan['snapshot']
    assert report['selected'] == 'b4-loopback' and report['ranked'] == ['b4-loopback']
    assessment, = report['assessments']
    assert assessment['credited'] == ['resumed:review-2']
    assert assessment['acceptance']['count'] == {'hits': 1, 'total': 1}
    assert assessment['skills'] == {} and assessment['cost'] is None and assessment['delivery_ms'] is None
    assert [row['status'] for row in projection['attempts']] == ['interrupted', 'completed', 'cancelled', 'provider_outage']

    # The first reviewed attempt still owns this task's sample if it is reopened.
    # A later reviewed retry must not refill the sample or increase its support.
    review = next(event for event in events if event['id'] == 'resumed:review-2')
    retry = [event | {'attempt': 'retry', 'id': 'retry:' + event['kind']} for event in events
             if event['attempt'] == 'resumed' and event['kind'] != 'verdict']
    retry.append(review | {'attempt': 'retry', 'id': 'retry:review',
                           'data': review['data'] | {'supersedes': None}})
    reopen = review | {'id': 'resumed:later-reopen', 'data': review['data'] |
                       {'result': 'reopened', 'supersedes': review['id']}}
    other_scope = [event | {'scope': 'other-scope', 'task_revision': 'other-task'} for event in retry]

    def assess(events):
        scoped = replay(events, scope=plan['scope'])
        return simulate(json.dumps(build_request(scoped, plan)))['assessments'][0]

    assert assess([*events, *retry, *other_scope])['credited'] == ['resumed:review-2']
    withdrawn = assess([*events, *retry, reopen, *other_scope])
    assert withdrawn['credited'] == [] and withdrawn['acceptance']['count']['total'] == 0
    correction = reopen | {'id': 'resumed:review-rejected', 'data': reopen['data'] |
                           {'result': 'rejected', 'supersedes': reopen['id']}}
    corrected = assess([*events, *retry, reopen, correction, *other_scope])
    assert corrected['credited'] == ['resumed:review-rejected']
    assert corrected['acceptance']['count'] == {'hits': 0, 'total': 1}

    # Historical outages do not overwrite B3's current snapshot; an explicit
    # unavailable route in that snapshot blocks selection while retaining evidence.
    unavailable_plan = plan | {'routes': [plan['routes'][0] | {'available': False}]}
    unavailable = simulate(json.dumps(build_request(projection, unavailable_plan)))
    assert unavailable['selected'] is None and unavailable['assessments'][0]['reasons'] == ['unavailable']
    assert unavailable['assessments'][0]['credited'] == ['resumed:review-2']

    changed_profile = plan['routes'][0] | {'execution': candidate['execution'] | {'context_strategy': 'other'}}
    changed = simulate(json.dumps(build_request(projection, plan | {'routes': [changed_profile]})))
    assert changed['assessments'][0]['acceptance']['count'] == {'hits': 0, 'total': 0}

    wrong_plan = tmp_path / 'wrong-scope-plan.json'
    wrong_plan.write_text(json.dumps(plan | {'scope': 'other-scope'}))
    rejected = subprocess.run([*adapter[:-1], str(wrong_plan)], capture_output=True, text=True, timeout=10)
    assert rejected.returncode == 2 and rejected.stdout == '' and 'scope does not match' in rejected.stderr
    wrong_request = json.loads(encoded) | {'scope': 'other-scope'}
    rejected = subprocess.run(cli, input=json.dumps(wrong_request), capture_output=True, text=True, timeout=10)
    assert rejected.returncode == 2 and rejected.stdout == '' and 'invalid schema, scope' in rejected.stderr
    (tmp_path / 'route-request.json').write_text(encoded)
    (tmp_path / 'route-report.json').write_text(json.dumps(report, indent=2) + '\n')


# --------------------------------------------------------------------------- #
# plain mode
# --------------------------------------------------------------------------- #
def test_native_eval_delivers_receipt_after_allowed_edit_batch(repo, tmp_path):
    log = tmp_path / 'verification-log'
    observations = []

    def check(step, remaining):
        observations.append((step, (repo / 'pkg/mod.py').read_text()))
        return {'verified': True}

    script = [reply(tool_call('edit', {'path': 'pkg/mod.py', 'oldString': 'return a - b',
                                      'newString': 'return a + b'}, 'edit'),
                    tool_call('write', {'path': 'unexpected.txt', 'content': 'not allowed'}, 'write')),
              final('Done.')]
    with StubLLM(script) as stub:
        result = _run(stub, repo, log, allowed_tools={'edit'}, transactional_edits=True, verify_edit_batch=check)
        assert {tool['function']['name'] for tool in stub.posts()[0]['body']['tools']} == {'edit'}
        assert '"verified": true' in _tool_msgs(stub.posts()[1]['body'])[-1]['content']
    assert result['stopped'] == 'done'
    assert observations == [(1, (repo / 'pkg/mod.py').read_text())]
    assert 'return a + b' in observations[0][1]
    assert not (repo / 'unexpected.txt').exists()
    assert _steps(log)[0]['verification_receipt']['verified']


def test_scripted_native_change_reaches_disposable_checkpoint_and_review(repo, tmp_path):
    git = lambda *args: subprocess.check_output(
        ['git', '-C', str(repo), *args], text=True).strip()
    base = git('rev-parse', 'HEAD')
    log = tmp_path / 'review-lifecycle-log'
    with StubLLM(_fix_script()) as stub:
        result = _run(stub, repo, log, transactional_edits=True)
    assert result['stopped'] == 'done'
    assert (repo / 'pkg/mod.py').read_text(encoding='utf-8') == (
        'def add(a, b):\n    return a + b\n')
    assert (repo / 'tests' / 'test_mod.py').is_file()

    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'scripted native repair checkpoint')
    head = git('rev-parse', 'HEAD')
    packet = code_review.review_range(
        repo, f'{base}..{head}', max_file_bytes=1024, worktree_base='master')
    assert packet['preflight']['ok']
    assert packet['truth_assessed'] is False
    assert {row['path'] for row in packet['files']} >= {'pkg/mod.py'}

    def reviewer(_packet):
        return [{
            'type': 'missing_test', 'severity': 'minor', 'file': 'pkg/mod.py',
            'message': 'scripted reviewer note', 'evidence': ['offline fixture'],
        }]

    reviewed = code_review.run_injected_reviews(packet, {
        'offline-reviewer-a': reviewer,
        'offline-reviewer-b': reviewer,
    })
    section = reviewed['model_review']
    assert section['reviewer_count'] == 2
    assert section['agreement'] == 1
    assert section['truth_assessed'] is False
    assert reviewed['truth_assessed'] is False
    assert any(row.get('message') == 'scripted reviewer note'
               for row in reviewed['findings'])
    assert len(_steps(log)) >= 3


def test_native_offline_repair_verification_checkpoint_and_independent_review(repo, tmp_path):
    from ozagia.eval.fulfillment_build import developer_tests

    (repo / 'tests' / 'test_mod.py').write_text(
        'import unittest\nfrom pkg.mod import add\n\n'
        'class AddTests(unittest.TestCase):\n'
        '    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n',
        encoding='utf-8')
    base = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    test_runs = []
    edit_verifications = []

    def run_tests(remaining):
        result = developer_tests(repo, remaining)
        test_runs.append(result['test_run']['exit_code'])
        return result

    def verify_edit_batch(step, remaining):
        source = (repo / 'pkg/mod.py').read_text(encoding='utf-8')
        receipt = {'verified': 'return a + b' in source,
                   'step': step, 'remaining_s': round(remaining, 3)}
        edit_verifications.append(receipt)
        return receipt

    script = [
        reply(tool_call('read', {'path': 'pkg/mod.py'}, 'inspect')),
        reply(tool_call('run_tests', {}, 'baseline-tests')),
        reply(tool_call('edit', {'path': 'pkg/mod.py', 'oldString': 'return a - b',
                                 'newString': 'return a + b'}, 'transactional-repair')),
        reply(tool_call('run_tests', {}, 'post-repair-tests')),
        final('The transactional repair passed the developer suite.'),
    ]
    log = tmp_path / 'offline-repair-review'
    with StubLLM(script) as stub:
        result = _run(stub, repo, log, allowed_tools={'read', 'edit'},
                      transactional_edits=True, run_tests=run_tests,
                      verify_edit_batch=verify_edit_batch)
        assert 'exit 1' in _tool_msgs(stub.posts()[2]['body'])[1]['content']
        assert 'exit 0' in _tool_msgs(stub.posts()[4]['body'])[-1]['content']

    assert result['stopped'] == 'done' and result['exit_code'] == 0
    assert test_runs == [1, 0]
    assert len(edit_verifications) == 1 and edit_verifications[0]['verified']
    events = _steps(log)
    tool_rows = [tool for event in events for tool in event['tools']]
    edit_row = next(tool for tool in tool_rows if tool['name'] == 'edit')
    assert edit_row['edit_receipt']['applied'] is True
    assert len(edit_row['edit_receipt']['base_sha256']) == 64
    assert events[2]['verification_receipt'] == edit_verifications[0]
    test_rows = [row for row in tool_rows if 'test_run' in row]
    assert [(row['id'], row['test_run']) for row in test_rows] == [
        ('baseline-tests', {
            'runner': 'sandbox_python', 'suite': 'developer_unittest',
            'exit_code': 1, 'timed_out': False,
        }),
        ('post-repair-tests', {
            'runner': 'sandbox_python', 'suite': 'developer_unittest',
            'exit_code': 0, 'timed_out': False,
        }),
    ]

    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'offline native repair checkpoint')
    head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    packet = code_review.review_range(repo, f'{base}..{head}', max_file_bytes=1024,
                                      worktree_base='master')
    assert packet['preflight']['ok'] and packet['truth_assessed'] is False
    review = code_review.run_injected_reviews(packet, {
        'offline-verifier-a': lambda _packet: [],
        'offline-verifier-b': lambda _packet: [],
    })
    assert review['model_review']['reviewer_count'] == 2
    assert review['truth_assessed'] is False
    assert review['model_review']['truth_assessed'] is False

def test_transactional_edit_lost_reply_refuses_repeated_effect(repo, tmp_path, monkeypatch):
    from ozagia.harness import search_fulfillment

    real_edit = search_fulfillment.transaction_edit
    lost = {'once': True}

    def apply_then_lose_reply(workdir, args):
        result = real_edit(workdir, args)
        if result.get('edit_receipt') and lost['once']:
            lost['once'] = False
            raise KeyboardInterrupt
        return result

    monkeypatch.setattr(search_fulfillment, 'transaction_edit', apply_then_lose_reply)
    request = {'path': 'pkg/mod.py', 'oldString': 'return a - b', 'newString': 'return a + b'}
    first_log = tmp_path / 'lost-transaction-reply'
    with StubLLM([reply(tool_call('edit', request, 'edit-1'))]) as stub:
        first = _run(stub, repo, first_log, transactional_edits=True)
    assert first['stopped'] == 'interrupted'
    assert (repo / 'pkg/mod.py').read_text() == 'def add(a, b):\n    return a + b\n'
    first_tool, = _steps(first_log)[0]['tools']
    assert first_tool['effect_uncertain'] and first_tool['interrupted']

    retry_log = tmp_path / 'transaction-retry'
    with StubLLM([reply(tool_call('edit', request, 'edit-2')), final('Reconciled.')]) as stub:
        second = _run(stub, repo, retry_log, transactional_edits=True)
        retry_output = _tool_msgs(stub.posts()[1]['body'])[0]['content'].lower()
        assert 'not found' in retry_output or 'base' in retry_output
    assert second['stopped'] == 'done'
    assert (repo / 'pkg/mod.py').read_text() == 'def add(a, b):\n    return a + b\n'
    assert lost['once'] is False


def test_native_agent_repairs_after_failed_developer_tests(repo, tmp_path):
    from ozagia.eval.fulfillment_build import developer_tests

    calls = []
    (repo / 'tests' / 'test_mod.py').write_text(
        'import unittest\nfrom pkg.mod import add\n\n'
        'class AddTests(unittest.TestCase):\n'
        '    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n',
        encoding='utf-8')

    def run_tests(remaining):
        result = developer_tests(repo, remaining)
        calls.append(result['test_run']['exit_code'])
        return result
    script = [
        reply(tool_call('run_tests', {}, 'failed-tests')),
        reply(tool_call('edit', {'path': 'pkg/mod.py', 'oldString': 'return a - b',
                                 'newString': 'return a + b'}, 'repair')),
        reply(tool_call('run_tests', {}, 'passed-tests')),
        final('Repaired the implementation; the developer suite passes.'),
    ]
    log = tmp_path / 'repair-after-failure'
    with StubLLM(script) as stub:
        result = _run(stub, repo, log, allowed_tools={'edit'}, transactional_edits=True,
                      run_tests=run_tests)
        assert 'exit 1' in _tool_msgs(stub.posts()[1]['body'])[0]['content']
        assert 'FAILED (failures=1)' in _tool_msgs(stub.posts()[1]['body'])[0]['content']
        assert 'exit 0' in _tool_msgs(stub.posts()[3]['body'])[2]['content']

    assert calls == [1, 0]
    assert result['stopped'] == 'done' and result['exit_code'] == 0
    assert (repo / 'pkg/mod.py').read_text() == "def add(a, b):\n    return a + b\n"
    entries = _steps(log)
    assert [tool['name'] for step in entries for tool in step['tools']] == [
        'run_tests', 'edit', 'run_tests']
    assert entries[0]['tools'][0]['test_run']['exit_code'] == 1
    assert entries[2]['tools'][0]['test_run']['exit_code'] == 0


def test_native_eval_runs_only_the_fixed_developer_suite(repo, tmp_path, monkeypatch):
    from ozagia.eval.fulfillment_build import developer_tests
    from ozagia.eval.followup_scope import bind_native_test_exit

    remaining_times = []

    def sandbox(root, timeout, args):
        assert root == repo
        assert args == ['-m', 'unittest', 'discover', '-s', 'tests']
        return dict(stdout='', stderr='Ran 2 tests', timed_out=False, returncode=0)

    monkeypatch.setattr('ozagia.eval.fulfillment_build.sandbox_python', sandbox)

    def run_tests(remaining):
        remaining_times.append(remaining)
        return developer_tests(repo, remaining)

    (repo / 'saved-report.txt').write_text('Developer unittest suite: exit 0\nRan 2 tests\n')
    calls = reply(tool_call('read', {'path': 'saved-report.txt'}, 'saved'),
                  tool_call('run_tests', {'command': 'other'}, 'invalid'),
                  tool_call('run_tests', {}, 'valid'))
    with StubLLM([calls, final('Done.')]) as stub:
        _run(stub, repo, tmp_path / 'tests-log', allowed_tools={'read'}, run_tests=run_tests)
        posts = stub.posts()
        assert {tool['function']['name'] for tool in posts[0]['body']['tools']} == {'read', 'run_tests'}
        assert 'Developer unittest suite: exit 0' in _tool_msgs(posts[1]['body'])[0]['content']
        assert [message['content'] for message in _tool_msgs(posts[1]['body'])[1:]] == [
            'Error: run_tests takes no arguments', 'Developer unittest suite: exit 0\nRan 2 tests',
        ]
    assert len(remaining_times) == 1 and remaining_times[0] > 0
    turns = _steps(tmp_path / 'tests-log')
    saved, invalid, valid = turns[0]['tools']
    assert 'test_run' not in saved
    assert 'test_run' not in invalid
    assert valid['id'] == 'valid'
    assert valid['test_run'] == dict(runner='sandbox_python', suite='developer_unittest', exit_code=0, timed_out=False)
    assert bind_native_test_exit(turns, exit_code=0) == 'valid'
    assert bind_native_test_exit(turns, exit_code=1) is None


def test_interrupt_during_tool_call_is_recorded_and_never_retried(repo, tmp_path, monkeypatch):
    effects = []

    def interrupt_after_effect(executor, name, args):
        effects.append((name, args))
        (executor.workdir / args["path"]).write_text(args["content"], encoding="utf-8")
        raise KeyboardInterrupt

    monkeypatch.setattr(native._Executor, "call", interrupt_after_effect)
    script = [reply(tool_call("write", {"path": "once.txt", "content": "once"}, "effect-1"),
                    tool_call("write", {"path": "later.txt", "content": "later"}, "effect-2"))]
    log = tmp_path / "interrupted-log"
    with StubLLM(script) as stub:
        summary = _run(stub, repo, log)

    assert effects == [("write", {"path": "once.txt", "content": "once"})]
    assert (repo / "once.txt").read_text(encoding="utf-8") == "once"
    assert not (repo / "later.txt").exists()
    assert len(stub.posts()) == 1
    assert summary["stopped"] == "interrupted" and summary["exit_code"] == 1
    assert summary["tool_calls"] == 1 and summary["error"] is None
    step = _steps(log)
    assert len(step) == 1 and len(step[0]["tools"]) == 1
    tool = step[0]["tools"][0]
    assert tool["id"] == "effect-1" and tool["effect_uncertain"] is True
    assert tool["interrupted"] is True and tool["is_error"] is True
    assert "Reconcile the workspace before retrying" in tool["output"]
    assert json.loads((log / "summary.json").read_text()) == summary


def test_plain_mode_fixes_the_bug_and_ends_on_content(repo, tmp_path):
    log = tmp_path / "log"
    with StubLLM(_fix_script()) as stub:
        s = _run(stub, repo, log)
    assert s["stopped"] == "done" and s["exit_code"] == 0 and s["error"] is None
    assert s["steps"] == 4 and s["tool_calls"] == 3
    assert s["tools_by_name"] == {"edit": 1, "read": 1, "shell": 1}
    assert s["final_text"].startswith("The sign was wrong")
    assert s["captured_calls"] is None and s["fallbacks"] is None
    assert (repo / "pkg" / "mod.py").read_text() == "def add(a, b):\n    return a + b\n"
    posts = stub.posts()
    read_out = _tool_msgs(posts[1]["body"])[0]
    assert read_out["tool_call_id"] == "c1"
    assert read_out["content"] == (f"Read file {repo / 'pkg' / 'mod.py'}, lines 1-2\n"
                                   "1: def add(a, b):\n2:     return a - b")
    assert _tool_msgs(posts[2]["body"])[1]["content"] == "Edit applied successfully."
    shell_out = _tool_msgs(posts[3]["body"])[2]["content"]
    assert "1 passed" in shell_out and "[ozagia]" not in shell_out
    # The assistant turn with its tool calls is sent back before the results.
    assistant = [m for m in posts[1]["body"]["messages"] if m["role"] == "assistant"]
    assert assistant[0]["tool_calls"][0]["id"] == "c1"
    steps = _steps(log)
    assert len(steps) == 4
    assert [t["name"] for t in steps[0]["tools"]] == ["read"]
    rec = steps[2]["tools"][0]
    assert rec["input"]["command"] == PYTEST
    assert rec["output_chars"] == len(shell_out) and rec["ms"] >= 0
    assert json.loads((log / "summary.json").read_text()) == s


def test_tools_schema_and_request_shape(repo, tmp_path):
    with StubLLM([final()]) as stub:
        _run(stub, repo, tmp_path / "log", temperature=0.2)
        _run(stub, repo, tmp_path / "log2", mode="graph", memory=object())
    plain, graph = stub.posts()[0]["body"], stub.posts()[1]["body"]
    assert stub.posts()[0]["path"] == "/v1/chat/completions"
    assert plain["model"] == "stub-model" and plain["tool_choice"] == "auto"
    assert plain["temperature"] == 0.2 and "temperature" not in graph
    names = [t["function"]["name"] for t in plain["tools"]]
    assert names == ["read", "grep", "glob", "edit", "write", "shell"]
    props = {t["function"]["name"]: t["function"]["parameters"]["properties"]
             for t in plain["tools"]}
    assert set(props["read"]) == {"path", "offset", "limit"}
    assert set(props["grep"]) == {"pattern", "path", "include", "caseSensitive"}
    assert set(props["glob"]) == {"pattern", "path"}
    assert set(props["edit"]) == {"path", "oldString", "newString", "replaceAll"}
    assert set(props["write"]) == {"path", "content"}
    assert set(props["shell"]) == {"command", "workdir", "timeout", "description"}
    assert not any("[ozagia]" in t["function"]["description"] for t in plain["tools"])
    assert all("[ozagia]" in t["function"]["description"] for t in graph["tools"])
    assert "node key" in graph["tools"][0]["function"]["description"]
    system = plain["messages"][0]
    assert system["role"] == "system" and str(repo) in system["content"]
    assert "commit" in system["content"] and "test" in system["content"]
    assert plain["messages"][1] == {"role": "user",
                                    "content": "addition gives the wrong sign"}


def test_usage_and_cost_are_summed(repo, tmp_path):
    script = [reply(tool_call("glob", {"pattern": "*.py"}),
                    usage={"prompt_tokens": 100, "completion_tokens": 7,
                           "cost": 0.01}),
              final(usage={"prompt_tokens": 150, "completion_tokens": 3,
                           "cost": 0.02})]
    with StubLLM(script) as stub:
        s = _run(stub, repo, tmp_path / "log")
    assert (s["tokens_in"], s["tokens_out"]) == (250, 10)
    assert s["cost_usd"] == pytest.approx(0.03)
    with StubLLM([final()]) as stub:
        assert _run(stub, repo, tmp_path / "log2")["cost_usd"] is None


def test_invalid_json_arguments_and_unknown_tool_are_tool_errors(repo, tmp_path):
    script = [reply(tool_call("read", "{not json", "bad"),
                    tool_call("browse", {"url": "x"}, "unk"),
                    tool_call("read", {"path": "pkg/mod.py"}, "ok")),
              final()]
    with StubLLM(script) as stub:
        s = _run(stub, repo, tmp_path / "log")
    assert s["stopped"] == "done" and s["tool_calls"] == 3
    msgs = _tool_msgs(stub.posts()[1]["body"])
    assert [m["tool_call_id"] for m in msgs] == ["bad", "unk", "ok"]
    assert msgs[0]["content"].startswith("Error: tool arguments are not valid JSON")
    assert msgs[1]["content"].startswith("Error: unknown tool: browse")
    assert msgs[2]["content"].startswith("Read file ")
    tools = _steps(tmp_path / "log")[0]["tools"]
    assert tools[0]["is_error"] and tools[0]["input"] == "{not json"
    assert tools[1]["is_error"] and not tools[2]["is_error"]


def test_server_errors_are_retried(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(native, "RETRY_BACKOFF_S", 0.01)
    with StubLLM([status(500), status(429), final("ok")]) as stub:
        s = _run(stub, repo, tmp_path / "log")
    assert s["stopped"] == "done" and s["final_text"] == "ok"
    assert len(stub.posts()) == 3


def test_retries_give_up_after_three_attempts(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(native, "RETRY_BACKOFF_S", 0.01)
    with StubLLM([status(503)] * 3 + [final()]) as stub:
        s = _run(stub, repo, tmp_path / "log")
    assert s["stopped"] == "error" and s["exit_code"] == 1
    assert "3 attempts" in s["error"] and "HTTP 503" in s["error"]
    assert len(stub.posts()) == 3


def test_client_error_is_not_retried(repo, tmp_path):
    with StubLLM([status(400, "bad request"), final()]) as stub:
        s = _run(stub, repo, tmp_path / "log")
    assert s["stopped"] == "error" and "HTTP 400" in s["error"]
    assert len(stub.posts()) == 1
    with StubLLM([status(401, "nope")]) as stub:
        s = _run(stub, repo, tmp_path / "log2")
    assert "authentication failed" in s["error"]


def test_max_steps(repo, tmp_path):
    script = [reply(tool_call("glob", {"pattern": "*.py"}, f"c{i}"))
              for i in range(5)]
    with StubLLM(script) as stub:
        s = _run(stub, repo, tmp_path / "log", max_steps=3)
    assert s["stopped"] == "max_steps" and s["exit_code"] == 0
    assert s["steps"] == 3 and s["tool_calls"] == 3
    assert len(stub.posts()) == 3


def test_timeout_while_the_model_is_slow(repo, tmp_path):
    with StubLLM([reply(tool_call("glob", {"pattern": "*.py"})),
                  sleep(5)]) as stub:
        t0 = time.monotonic()
        s = _run(stub, repo, tmp_path / "log", timeout_s=1.0)
        took = time.monotonic() - t0
    assert s["stopped"] == "timeout" and s["exit_code"] == 0
    assert s["steps"] == 1
    assert took < 4


def test_shell_timeout_kills_the_process_group(tmp_path):
    pidfile = tmp_path / "pid"
    t0 = time.monotonic()
    out = T.tool_shell(tmp_path, {
        "command": f"sleep 60 & echo $! > {pidfile}; echo started; wait",
        "timeout": 500})
    assert time.monotonic() - t0 < 10
    assert "started" in out and "timed out after 500 ms" in out
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        pytest.fail(f"background child {pid} survived the timeout")


def test_shell_output_is_truncated_to_the_tail(tmp_path):
    out = T.tool_shell(tmp_path, {"command": "python3 -c \"print('x' * 40000 + 'END')\""})
    assert out.startswith("(output truncated: showing the last 30000 of 40004")
    assert out.rstrip().endswith("END")
    assert len(out) < T.MAX_SHELL_OUTPUT_CHARS + 200
    assert T.tool_shell(tmp_path, {"command": "echo err >&2; exit 3"}) == (
        "err\n\n\n(exit code 3)")


def test_api_key_is_sent_as_bearer_and_never_logged(repo, tmp_path):
    key = "sk-test-SECRET-1234567890"
    keyfile = tmp_path / "key.txt"
    keyfile.write_text(key + "\n", encoding="utf-8")
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("addition gives the wrong sign", encoding="utf-8")
    log = tmp_path / "log"
    script = [reply(tool_call("shell", {"command": "env"})), final("done")]
    with StubLLM(script) as stub:
        argv = [sys.executable, "-m", "ozagia.harness.native", "run",
                "--workdir", str(repo), "--prompt-file", str(prompt),
                "--mode", "plain", "--base-url", stub.url, "--model", "stub-model",
                "--api-key-env", "STUB_NATIVE_KEY", "--log-dir", str(log)]
        env = dict(os.environ, PYTHONPATH=str(SRC), STUB_NATIVE_KEY=key)
        proc = subprocess.run(argv, env=env, capture_output=True, text=True,
                              timeout=120)
        argv2 = argv[:-4] + ["--api-key-file", str(keyfile), "--log-dir",
                             str(tmp_path / "log2")]
        stub.queue.append(final("again"))
        proc2 = subprocess.run(argv2, env=dict(os.environ, PYTHONPATH=str(SRC)),
                               capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert proc2.returncode == 0, proc2.stderr
    assert key not in " ".join(argv + argv2)
    summary = json.loads(proc.stdout)
    assert summary["stopped"] == "done" and summary["final_text"] == "done"
    assert json.loads(proc2.stdout)["final_text"] == "again"
    for req in stub.posts():
        assert req["headers"]["Authorization"] == f"Bearer {key}"
    # The agent's `env` ran without the key in its environment.
    env_out = _tool_msgs(stub.posts()[1]["body"])[0]["content"]
    assert "PATH=" in env_out and key not in env_out
    assert "STUB_NATIVE_KEY" not in env_out and "PYTHONPATH" not in env_out
    for d in (log, tmp_path / "log2"):
        for name in ("transcript.jsonl", "summary.json"):
            assert key not in (d / name).read_text(encoding="utf-8")
    assert key not in proc.stdout + proc.stderr + proc2.stdout + proc2.stderr


def test_no_key_sends_no_authorization(repo, tmp_path):
    with StubLLM([final()]) as stub:
        _run(stub, repo, tmp_path / "log")
    assert "Authorization" not in stub.posts()[0]["headers"]


def test_list_models_reads_the_stub():
    with StubLLM(models=("a", "b")) as stub:
        assert native.list_models(stub.url, "k") == ["a", "b"]
        assert stub.requests[0]["path"] == "/v1/models"
        assert stub.requests[0]["headers"]["Authorization"] == "Bearer k"


def test_direct_http_mode_disables_redirects_and_environment_proxies(monkeypatch):
    opened = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size):
            assert size == native.MAX_HTTP_RESPONSE_BYTES + 1
            return b'{"data": [{"id": "local-model"}]}'

    class Opener:
        def open(self, request, timeout):
            opened["url"] = request.full_url
            return Response()

    def build_opener(*handlers):
        opened["redirect_blocked"] = any(
            isinstance(handler, native._NoRedirects) for handler in handlers)
        proxies = [handler for handler in handlers
                   if isinstance(handler, native.urllib.request.ProxyHandler)]
        opened["proxies_disabled"] = bool(proxies) and proxies[-1].proxies == {}
        return Opener()

    monkeypatch.setattr(native.urllib.request, "build_opener", build_opener)
    assert native.list_models(
        "http://127.0.0.1:18020/v1", None,
        allow_redirects=False, allow_proxies=False) == ["local-model"]
    assert opened == {
        "url": "http://127.0.0.1:18020/v1/models",
        "redirect_blocked": True,
        "proxies_disabled": True,
    }


def test_http_json_enforces_absolute_deadline_during_paced_response(
        monkeypatch):
    timers = []

    class FakeTimer:
        def __init__(self, interval, function, *, args=()):
            self.interval = interval
            self.function = function
            self.args = args
            self.daemon = False
            self.cancelled = False
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

        def fire(self):
            self.function(*self.args)

    class FakeSocket:
        def __init__(self):
            self.shutdown_calls = []

        def shutdown(self, how):
            self.shutdown_calls.append(how)

    sock = FakeSocket()

    class PacedResponse:
        fp = SimpleNamespace(raw=SimpleNamespace(_sock=sock))

        def __init__(self):
            self.reads = 0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            self.reads += 1
            if self.reads == 1:
                return b'{"choices":'
            # Model a server that continues making progress inside each
            # socket-inactivity window but crosses the overall deadline.
            timers[-1].fire()
            raise OSError("read interrupted at absolute deadline")

    response = PacedResponse()
    opener = SimpleNamespace(open=lambda _request, timeout: response)
    monkeypatch.setattr(native.threading, "Timer", FakeTimer)
    monkeypatch.setattr(native.urllib.request, "build_opener",
                        lambda *_handlers: opener)

    with pytest.raises(ModelError, match="timed out while reading"):
        native.http_json(
            "GET", "http://127.0.0.1:18020/v1/models", timeout_s=5,
            attempts=1, deadline=time.monotonic() + 5,
            allow_proxies=False)

    assert response.reads == 2
    assert sock.shutdown_calls == [native.socket.SHUT_RD]
    assert timers[0].interval <= 5
    assert timers[0].cancelled


@pytest.mark.parametrize("phase", ["connect", "status-and-headers"])
def test_http_json_interrupts_opening_and_paced_headers_at_deadline(
        monkeypatch, phase):
    entered = threading.Event()
    stopped = threading.Event()
    finished = threading.Event()

    class FakeConnection:
        def close(self):
            stopped.set()

    class Opener:
        def __init__(self, handlers):
            self.handlers = handlers

        def open(self, _request, timeout):
            assert any(isinstance(handler, native._NoRedirects)
                       for handler in self.handlers)
            proxy_handlers = [handler for handler in self.handlers
                              if isinstance(
                                  handler, native.urllib.request.ProxyHandler)]
            assert proxy_handlers and proxy_handlers[-1].proxies == {}
            guard = next(
                handler._deadline for handler in self.handlers
                if isinstance(handler, native._DeadlineHTTPHandler))
            guard.attach_connection(FakeConnection())
            entered.set()
            try:
                # Model either a stalled connection or a peer that keeps
                # making header progress without completing the response.
                while not stopped.wait(0.005):
                    if phase == "status-and-headers":
                        time.sleep(0.002)
                raise OSError("socket closed by absolute deadline")
            finally:
                finished.set()

    monkeypatch.setattr(
        native.urllib.request, "build_opener",
        lambda *handlers: Opener(handlers))
    started = time.monotonic()
    with pytest.raises(native.ModelTimeout, match="opening the model response"):
        native.http_json(
            "GET", "http://example.invalid/v1/models", timeout_s=1,
            attempts=1, deadline=started + 0.1,
            allow_redirects=False, allow_proxies=False)
    elapsed = time.monotonic() - started

    assert entered.wait(0.5)
    assert stopped.is_set()
    assert finished.wait(0.5)
    assert elapsed < 0.5


def test_http_json_bounds_open_when_resolver_has_not_published_a_socket(
        monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    class Response(BytesIO):
        pass

    class Opener:
        def open(self, _request, timeout):
            entered.set()
            release.wait(1)
            finished.set()
            return Response(b"{}")

    monkeypatch.setattr(native.urllib.request, "build_opener",
                        lambda *_handlers: Opener())
    started = time.monotonic()
    with pytest.raises(native.ModelTimeout, match="opening the model response"):
        native.http_json(
            "GET", "http://example.invalid/v1/models", timeout_s=1,
            attempts=1, deadline=started + 0.1,
            allow_redirects=False, allow_proxies=False)
    elapsed = time.monotonic() - started
    release.set()

    assert entered.wait(0.5)
    assert elapsed < 0.5
    assert finished.wait(0.5)


def test_native_text_rejects_oversized_http_response_before_logging(monkeypatch, tmp_path):
    payload = json.dumps(final("endpoint text that should never be logged")).encode()
    limit = len(payload) - 1
    monkeypatch.setattr(native, "MAX_HTTP_RESPONSE_BYTES", limit)

    class Response(BytesIO):
        def read(self, size):
            assert size == limit + 1
            return super().read(size)

    opener = SimpleNamespace(open=lambda request, timeout: Response(payload))
    monkeypatch.setattr(native.urllib.request, "build_opener", lambda *handlers: opener)
    result = native._text_session(
        "Task", base_url="http://127.0.0.1:18020/v1", model="stub", api_key=None,
        log_dir=tmp_path, timeout_s=5, temperature=0, max_tokens=128,
        allow_proxies=False, system_prompt="System")

    assert result["error"] == f"response exceeds {limit} bytes"
    assert result["exit_code"] == 1 and result["stopped"] == "error"
    assert result["final_text"] == "" and "raw_final_text" not in result
    for name in ("transcript.jsonl", "summary.json"):
        assert "endpoint text that should never be logged" not in (tmp_path / name).read_text()


def test_http_error_reads_only_the_diagnostic_prefix(monkeypatch):
    limit = native.MAX_HTTP_ERROR_BYTES

    class Response(BytesIO):
        def read(self, size):
            assert size == limit
            return super().read(size)

    body = Response(b"x" * limit + b"subsequent endpoint text")

    def fail(request, *, timeout):
        raise native.urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, body)

    monkeypatch.setattr(native.urllib.request, "urlopen", fail)
    with pytest.raises(ModelError) as error:
        native.http_json("GET", "http://127.0.0.1:18020/v1/models")
    assert str(error.value) == f"authentication failed (HTTP 403: {'x' * limit})"
    assert body.closed


@pytest.mark.parametrize("artifact", ["transcript.jsonl", "summary.json"])
@pytest.mark.parametrize("replacement", ["oversized", "symlink", "fifo"])
def test_native_text_refuses_unsafe_log_rereads(monkeypatch, tmp_path, artifact, replacement):
    log = tmp_path / "log"
    limit = 2048
    monkeypatch.setenv("OZAGIA_EVAL_LIVE", "1")
    monkeypatch.setenv("OZAGIA_NATIVE_BASE_URL", "http://127.0.0.1:18020/v1")
    monkeypatch.delenv("OZAGIA_NATIVE_API_KEY_FILE", raising=False)
    monkeypatch.delenv("OZAGIA_NATIVE_API_KEY_ENV", raising=False)
    monkeypatch.setattr(native, "MAX_TEXT_ARTIFACT_BYTES", limit)
    monkeypatch.setattr(native, "http_json", lambda *args, **kwargs: final("answer"))
    outside = tmp_path / "outside"
    outside.write_text("private data")

    def replace_artifact(path):
        path.unlink()
        if replacement == "oversized":
            path.write_bytes(b"x" * (limit + 1))
        elif replacement == "symlink":
            path.symlink_to(outside)
        else:
            os.mkfifo(path)

    if artifact == "transcript.jsonl":
        record = native._record

        def record_then_replace(path, entry, scrub):
            record(path, entry, scrub)
            if "final_text" in entry:
                replace_artifact(path)

        monkeypatch.setattr(native, "_record", record_then_replace)
    else:
        finish = native._finish

        def finish_then_replace(summary, path, started, scrub):
            finished = finish(summary, path, started, scrub)
            replace_artifact(path / artifact)
            return finished

        monkeypatch.setattr(native, "_finish", finish_then_replace)

    driver = make_driver("native", live=True, model="stub")
    expected = "text artifact exceeds" if replacement == "oversized" else "regular file"
    with pytest.raises(ModelError, match=expected):
        driver.run_text("Task", timeout_s=5, log_dir=log, system_prompt="System")
    assert outside.read_text() == "private data"


# --------------------------------------------------------------------------- #
# graph mode
# --------------------------------------------------------------------------- #
def test_graph_mode_read_is_handled_with_graph_headers(repo, mem, tmp_path):
    log = tmp_path / "log"
    with StubLLM(_fix_script()) as stub:
        s = _run(stub, repo, log, mode="graph", memory=mem)
    assert s["stopped"] == "done"
    assert (repo / "pkg" / "mod.py").read_text().endswith("return a + b\n")
    read_out = _tool_msgs(stub.posts()[1]["body"])[0]["content"]
    assert read_out.startswith(f"Read file {repo / 'pkg' / 'mod.py'}, lines 1-2")
    assert "[ozagia] file:pkg/mod.py" in read_out
    assert "[ozagia] sym:pkg/mod.py::add" in read_out
    edit_out = _tool_msgs(stub.posts()[2]["body"])[1]["content"]
    assert edit_out.startswith("Edited ") and "[ozagia] delta:" in edit_out
    shell_out = _tool_msgs(stub.posts()[3]["body"])[2]["content"]
    assert "[ozagia] pytest passed" in shell_out
    assert s["captured_calls"] == 3 and s["fallbacks"] == 0
    tools = [t for st in _steps(log) for t in st["tools"]]
    assert all(t["handled"] is True and t["fallback"] is False for t in tools)
    assert tools[0]["intent"] == "read_file"


def test_graph_mode_unhandled_shell_runs_plain_then_after(repo, mem, tmp_path):
    log = tmp_path / "log"
    cmd = "printf 'def extra():\\n    return 1\\n' > pkg/extra.py && echo wrote"
    script = [reply(tool_call("shell", {"command": cmd})),
              reply(tool_call("read", {"path": "sym:pkg/mod.py::add"})),
              final()]
    with StubLLM(script) as stub:
        s = _run(stub, repo, log, mode="graph", memory=mem)
    out = _tool_msgs(stub.posts()[1]["body"])[0]["content"]
    assert out.startswith("wrote\n")
    assert "[ozagia] delta:" in out and "sym:pkg/extra.py::extra" in out
    node = _tool_msgs(stub.posts()[2]["body"])[1]["content"]
    assert "[ozagia] sym:pkg/mod.py::add" in node and "2:     return a - b" in node
    # A command the intent layer leaves to the built-in by design is a
    # passthrough, not a fallback (review fix 4).
    assert s["captured_calls"] == 1 and s["passthrough_calls"] == 1
    assert s["fallbacks"] == 0
    first = _steps(log)[0]["tools"][0]
    assert first["handled"] is False and first["fallback"] is False
    assert first["after_intent"] == "after_refresh"


def test_graph_mode_handled_error_is_a_tool_error(repo, mem, tmp_path):
    script = [reply(tool_call("read", {"path": "pkg/mod.py", "offset": 50})),
              reply(tool_call("shell", {"command": "git commit -m x"})),
              final()]
    with StubLLM(script) as stub:
        s = _run(stub, repo, tmp_path / "log", mode="graph", memory=mem)
    first = _tool_msgs(stub.posts()[1]["body"])[0]["content"]
    assert first.startswith("Error: Offset 50 is out of range")
    refused = _tool_msgs(stub.posts()[2]["body"])[1]["content"]
    assert refused.startswith("Error: Refused by ozagia")
    assert s["captured_calls"] == 2


def test_graph_mode_loads_or_builds_the_dump(repo, tmp_path, monkeypatch):
    calls = []

    def fake_load(workdir, dump):
        calls.append((workdir, dump))
        return "MEM"

    monkeypatch.setattr(native, "load_graph", fake_load)
    with StubLLM([final()]) as stub:
        s = _run(stub, repo, tmp_path / "log", mode="graph",
                 dump=tmp_path / "g.json")
    assert calls == [(repo.resolve(), tmp_path / "g.json")]
    assert s["captured_calls"] == 0 and s["fallbacks"] == 0

    def broken(workdir, dump):
        raise FileNotFoundError("no snapshot")

    monkeypatch.setattr(native, "load_graph", broken)
    with StubLLM([final()]) as stub:
        s = _run(stub, repo, tmp_path / "log2", mode="graph")
        assert stub.posts() == []
    assert s["stopped"] == "error" and "graph load failed" in s["error"]


# --------------------------------------------------------------------------- #
# plain tools
# --------------------------------------------------------------------------- #
def test_plain_read_formats(repo):
    out = T.tool_read(repo, {"path": "pkg/mod.py", "offset": 2, "limit": 5})
    assert out == f"Read file {repo / 'pkg' / 'mod.py'}, lines 2-2 of 2\n2:     return a - b"
    d = T.tool_read(repo, {"path": "pkg"})
    assert d == f"Read directory {repo / 'pkg'}, entries 1-2\n__init__.py\nmod.py"
    with pytest.raises(T.ToolError, match="File not found"):
        T.tool_read(repo, {"path": "nope.py"})
    with pytest.raises(T.ToolError, match="outside the working directory"):
        T.tool_read(repo, {"path": "/etc/passwd"})
    with pytest.raises(T.ToolError, match="out of range"):
        T.tool_read(repo, {"path": "pkg/mod.py", "offset": 9})


def test_plain_grep_and_glob(repo):
    out = T.tool_grep(repo, {"pattern": "def add"})
    assert out.splitlines()[0] == "Found 1 matches"
    assert f"{repo / 'pkg' / 'mod.py'}:" in out and "  Line 1: def add(a, b):" in out
    assert T.tool_grep(repo, {"pattern": "DEF ADD"}) == "No files found"
    assert "Found 1 matches" in T.tool_grep(repo, {"pattern": "DEF ADD",
                                                   "caseSensitive": False})
    assert "test_mod.py" not in T.tool_grep(repo, {"pattern": "add",
                                                   "include": "mod.py"})
    with pytest.raises(T.ToolError):
        T.tool_grep(repo, {"pattern": "("})
    old = time.time() - 100
    os.utime(repo / "pkg" / "__init__.py", (old, old))
    files = T.tool_glob(repo, {"pattern": "*.py", "path": "pkg"}).splitlines()
    assert files == [str(repo / "pkg" / "mod.py"), str(repo / "pkg" / "__init__.py")]
    assert T.tool_glob(repo, {"pattern": "*.rs"}) == "No files found"


def test_plain_edit_and_write(repo):
    p = repo / "pkg" / "dup.py"
    T.tool_write(repo, {"path": "pkg/dup.py", "content": "x = 1\nx = 1\n"})
    assert p.read_text() == "x = 1\nx = 1\n"
    with pytest.raises(T.ToolError, match="multiple matches"):
        T.tool_edit(repo, {"path": "pkg/dup.py", "oldString": "x = 1",
                           "newString": "x = 2"})
    with pytest.raises(T.ToolError, match="not found"):
        T.tool_edit(repo, {"path": "pkg/dup.py", "oldString": "y",
                           "newString": "z"})
    T.tool_edit(repo, {"path": "pkg/dup.py", "oldString": "x = 1",
                       "newString": "x = 2", "replaceAll": True})
    assert p.read_text() == "x = 2\nx = 2\n"
    assert T.tool_write(repo, {"path": "new/deep/f.txt", "content": "hi"}) == (
        "Wrote file successfully.")
    assert (repo / "new" / "deep" / "f.txt").read_text() == "hi"


# --------------------------------------------------------------------------- #
# review fixes: arm parity, counters, environment, snapshot writes
# --------------------------------------------------------------------------- #
def _head(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout


@pytest.mark.parametrize("mode", ["plain", "graph"])
def test_both_modes_refuse_ref_moving_git(repo, mem, tmp_path, mode):
    head = _head(repo)
    cmd = "git -c user.name=t -c user.email=t@t commit --allow-empty -m x"
    with StubLLM([reply(tool_call("shell", {"command": cmd})), final()]) as stub:
        _run(stub, repo, tmp_path / "log", mode=mode, memory=mem)
    out = _tool_msgs(stub.posts()[1]["body"])[0]["content"]
    assert out == f"Error: Refused by ozagia: {cmd} changes git refs"
    assert _head(repo) == head


class _Captured(Exception):
    pass


def _capture_run_tests(monkeypatch) -> list[dict]:
    from ozagia import check
    seen: list[dict] = []

    def fake(root, selectors, **kw):
        seen.append(kw)
        raise _Captured
    monkeypatch.setattr(check, "run_tests", fake)
    return seen


def test_graph_pytest_gets_the_plain_shell_timeout_env_and_deadline(
        repo, mem, monkeypatch):
    seen = _capture_run_tests(monkeypatch)
    shell_env = {"PATH": os.environ["PATH"], "ONLY": "this"}
    cmd = {"command": PYTEST}
    ex = native._Executor(repo, "graph", mem, shell_env, time.monotonic() + 3600)
    ex.call("shell", dict(cmd))
    assert seen[-1]["timeout_s"] == T.DEFAULT_SHELL_TIMEOUT_MS / 1000
    assert seen[-1]["env"] == shell_env and seen[-1]["inherit"] is False
    ex = native._Executor(repo, "graph", mem, shell_env, time.monotonic() + 5)
    ex.call("shell", dict(cmd, timeout=600_000))
    assert 4 < seen[-1]["timeout_s"] <= 5
    ex = native._Executor(repo, "graph", mem, shell_env, time.monotonic() - 1)
    ex.call("shell", dict(cmd))
    assert seen[-1]["timeout_s"] == 0.1
    # run_tests raised inside the intent layer: a fallback, not a passthrough.
    assert ex.fallbacks == 1 and ex.passthrough == 0


def test_shell_env_drops_native_settings_and_the_key(monkeypatch):
    monkeypatch.setenv("OZAGIA_NATIVE_API_KEY_FILE", "/secret/key")
    monkeypatch.setenv("OZAGIA_NATIVE_MODEL", "m")
    monkeypatch.setenv("MY_KEY", "sk-123")
    monkeypatch.setenv("PYTHONPATH", "/ozagia/src")
    env = native._shell_env("sk-123")
    assert not any(k.startswith("OZAGIA_NATIVE_") for k in env)
    assert "MY_KEY" not in env and "PYTHONPATH" not in env
    assert env["PATH"] == os.environ["PATH"]


@pytest.mark.parametrize("url,warns", [
    ("http://10.0.0.5:8000/v1", True), ("http://example.com/v1", True),
    ("http://127.0.0.1:8000/v1", False), ("http://localhost:1/v1", False),
    ("http://[::1]:8000/v1", False), ("https://example.com/v1", False),
])
def test_plain_http_to_another_host_warns(url, warns):
    assert (native._plain_http_warning(url) is not None) is warns


def test_graph_mode_writes_the_snapshot_once_at_the_end(repo, mem, tmp_path,
                                                        monkeypatch):
    writes: list[int] = []
    real = mem.write_snapshot
    monkeypatch.setattr(mem, "write_snapshot", lambda: writes.append(1) or real())
    with StubLLM(_fix_script()) as stub:
        s = _run(stub, repo, tmp_path / "log", mode="graph", memory=mem)
    assert s["stopped"] == "done" and mem.defer_writes is True
    assert writes == [1] and mem.snapshot_dirty is False
    assert "snapshot_write_s" in s


def test_plain_edit_and_write_refuse_git(repo):
    head = (repo / ".git" / "HEAD").read_text()
    for call in (lambda: T.tool_write(repo, {"path": ".git/HEAD", "content": "x"}),
                 lambda: T.tool_write(repo, {"path": "a/.git/refs/x", "content": "x"}),
                 lambda: T.tool_edit(repo, {"path": str(repo / ".git" / "HEAD"),
                                            "oldString": "ref", "newString": "fer"})):
        with pytest.raises(T.ToolError, match="inside .git"):
            call()
    assert (repo / ".git" / "HEAD").read_text() == head
    assert not (repo / "a").exists()


def test_default_log_dir_is_registered_managed_tmp(repo):
    with StubLLM([final()]) as stub:
        s = native.run(repo, "addition gives the wrong sign",
                       base_url=stub.url, model="stub-model", mode="plain")
    assert s["tmp_id"] and s["tmp_path"] == s["log_dir"]
    entry = TS.get(repo, s["tmp_id"])
    assert entry["path"] == s["log_dir"] and entry["kind"] == "agent"
    assert entry["owned"] is True
    assert (Path(s["log_dir"]) / TS.MARKER_NAME).is_file()
    written = json.loads((Path(s["log_dir"]) / "summary.json").read_text())
    assert written["tmp_id"] == s["tmp_id"]
    assert written["tmp_path"] == s["tmp_path"]


# --------------------------------------------------------------------------- #
# loop guard (opt-in: run(loop_guard=True))
# --------------------------------------------------------------------------- #
READ_MOD = {"path": "pkg/mod.py"}
READ_TEST = {"path": "tests/test_mod.py"}


def _read_turns(n: int, args: dict = READ_MOD, prefix: str = "r") -> list[dict]:
    return [reply(tool_call("read", args, f"{prefix}{i}")) for i in range(n)]


def _notices(body: dict, notice: str = native.LOOP_NOTICE) -> list[dict]:
    return [m for m in body["messages"] if m["role"] == "user" and m["content"] == notice]


def test_loop_guard_is_off_by_default_and_leaves_the_summary_alone(repo, tmp_path):
    import inspect
    assert inspect.signature(native.run).parameters["loop_guard"].default is False
    log = tmp_path / "log"
    with StubLLM(_read_turns(12) + [final()]) as stub:
        s = _run(stub, repo, log)
    assert s["stopped"] == "done" and s["steps"] == 13
    assert not [k for k in s if k.startswith("loop")]
    assert all(not _notices(r["body"]) for r in stub.posts())
    assert all("loop_notice" not in e for e in _steps(log))


def test_loop_guard_key_is_the_name_and_canonical_arguments():
    key = native._call_key("read", {"path": "a.py", "offset": 1}, "{}")
    assert key == native._call_key("read", {"offset": 1, "path": "a.py"}, "")
    assert key != native._call_key("read", {"path": "a.py", "offset": 2}, "")
    assert key != native._call_key("grep", {"path": "a.py", "offset": 1}, "")
    # Arguments that are not a JSON object compare by their raw text.
    assert native._call_key("read", None, "{bad") != native._call_key("read", None, "{worse")


def test_loop_guard_warns_once_at_exactly_five_identical_calls(repo, tmp_path):
    log = tmp_path / "log"
    with StubLLM(_read_turns(8) + [final()]) as stub:
        s = _run(stub, repo, log, loop_guard=True, loop_rule="consecutive")
    assert s["stopped"] == "done" and s["exit_code"] == 0 and s["steps"] == 9
    assert s["loop_warned"] is True and s["loop_warn_steps"] == [5]
    assert s["loop_stopped"] is False and s["loop_stop_step"] is None
    assert s["loop_notice"] == native.LOOP_NOTICE == (
        "You have made the same tool call 5 times in a row. Change approach.")
    # Requests 1-5 carry no notice; request 6 onwards carry exactly one, never two.
    counts = [len(_notices(r["body"])) for r in stub.posts()]
    assert counts == [0, 0, 0, 0, 0, 1, 1, 1, 1]
    entries = _steps(log)
    assert [i + 1 for i, e in enumerate(entries) if "loop_notice" in e] == [5]


def test_loop_guard_ends_the_run_at_ten_identical_calls(repo, tmp_path):
    log = tmp_path / "log"
    with StubLLM(_read_turns(12) + [final()]) as stub:
        s = _run(stub, repo, log, loop_guard=True, loop_rule="consecutive")
    assert s["stopped"] == "loop" and s["exit_code"] == 0 and s["error"] is None
    assert s["steps"] == 10 and s["tool_calls"] == 10
    assert s["loop_stopped"] is True and s["loop_stop_step"] == 10
    assert s["loop_warn_steps"] == [5]
    assert len(stub.posts()) == 10  # no eleventh model request


def test_a_different_call_resets_the_count(repo, tmp_path):
    # four, a different call, four, a different call, four, then a finish: never five in a row.
    turns = (_read_turns(4) + _read_turns(1, READ_TEST, "t")
             + _read_turns(4) + _read_turns(1, READ_TEST, "u") + _read_turns(4))
    with StubLLM(turns + [final()]) as stub:
        s = _run(stub, repo, tmp_path / "a", loop_guard=True, loop_rule="consecutive")
    assert s["stopped"] == "done" and s["steps"] == 15
    assert s["loop_warned"] is False and s["loop_warn_steps"] == []
    assert s["loop_stopped"] is False


def test_after_a_reset_a_new_streak_can_warn_again(repo, tmp_path):
    # four, a different call, then five of the first call: the second streak warns at its fifth.
    turns = _read_turns(4) + _read_turns(1, READ_TEST, "t") + _read_turns(5, READ_MOD, "s")
    with StubLLM(turns + [final()]) as stub:
        s = _run(stub, repo, tmp_path / "a", loop_guard=True, loop_rule="consecutive")
    assert s["stopped"] == "done" and s["loop_warn_steps"] == [10]
    assert s["loop_stopped"] is False


def test_five_identical_calls_in_one_turn_warn_after_all_their_results(repo, tmp_path):
    turn = reply(*[tool_call("read", READ_MOD, f"x{i}") for i in range(5)])
    with StubLLM([turn, final()]) as stub:
        s = _run(stub, repo, tmp_path / "a", loop_guard=True, loop_rule="consecutive")
    assert s["loop_warn_steps"] == [1] and s["stopped"] == "done"
    second = stub.posts()[1]["body"]["messages"]
    assert [m["role"] for m in second[-6:]] == ["tool"] * 5 + ["user"]
    assert second[-1]["content"] == native.LOOP_NOTICE


def test_ten_identical_calls_in_one_turn_stop_at_the_tenth(repo, tmp_path):
    turn = reply(*[tool_call("read", READ_MOD, f"x{i}") for i in range(12)])
    with StubLLM([turn, final()]) as stub:
        s = _run(stub, repo, tmp_path / "a", loop_guard=True, loop_rule="consecutive")
    assert s["stopped"] == "loop" and s["steps"] == 1 and s["loop_stop_step"] == 1
    assert s["tool_calls"] == 10  # the calls after the tenth are not run
    assert s["loop_warn_steps"] == [1]
    assert len(stub.posts()) == 1


# The window rule (the default when the guard is on): 6 of the last 10 calls warn, 8 stop.
def test_the_window_rule_is_the_default_and_is_recorded(repo, tmp_path):
    import inspect
    assert inspect.signature(native.run).parameters["loop_rule"].default == "window"
    with StubLLM([final()]) as stub:
        s = _run(stub, repo, tmp_path / "a", loop_guard=True)
    assert s["loop_rule"] == "window" and s["loop_notice"] == native.LOOP_WINDOW_NOTICE == (
        "You have made the same tool call 6 times in your last 10 tool calls. Change approach.")


def test_an_unknown_loop_rule_is_refused(repo, tmp_path):
    with pytest.raises(ValueError, match="loop_rule"):
        native.run(repo, "x", mode="plain", loop_guard=True, loop_rule="streak",
                   base_url="http://127.0.0.1:9/v1", model="m", log_dir=tmp_path / "a")


def test_window_rule_warns_at_six_and_stops_at_eight_in_a_row(repo, tmp_path):
    log = tmp_path / "log"
    with StubLLM(_read_turns(12) + [final()]) as stub:
        s = _run(stub, repo, log, loop_guard=True)
    assert s["stopped"] == "loop" and s["steps"] == 8 and s["loop_stop_step"] == 8
    assert s["loop_warn_steps"] == [6]
    counts = [len(_notices(r["body"], native.LOOP_WINDOW_NOTICE)) for r in stub.posts()]
    assert counts == [0] * 6 + [1, 1]


def test_window_rule_stops_the_five_one_five_pattern(repo, tmp_path):
    # Round 3's gap: five identical calls, one different, five again. The consecutive rule never
    # stops it; the window rule warns at the 7th call and stops at the 9th.
    turns = _read_turns(5) + _read_turns(1, READ_TEST, "t") + _read_turns(5, READ_MOD, "s")
    with StubLLM(turns + [final()]) as stub:
        s = _run(stub, repo, tmp_path / "a", loop_guard=True)
    assert s["stopped"] == "loop" and s["loop_warn_steps"] == [7] and s["loop_stop_step"] == 9
    with StubLLM(turns + [final()]) as stub:
        s = _run(stub, repo, tmp_path / "b", loop_guard=True, loop_rule="consecutive")
    assert s["stopped"] == "done" and s["loop_warn_steps"] == [5, 11]


def test_window_rule_leaves_an_edit_and_test_cycle_alone(repo, tmp_path):
    # The same check call alternating with different reads: 5 of every 10, below the warning.
    turns = []
    for i in range(8):
        turns += _read_turns(1, READ_TEST, f"t{i}") + _read_turns(1, {"path": f"pkg/f{i}.py"}, f"f{i}")
    with StubLLM(turns + [final()]) as stub:
        s = _run(stub, repo, tmp_path / "a", loop_guard=True)
    assert s["stopped"] == "done" and s["loop_warn_steps"] == [] and s["loop_stopped"] is False


def test_window_rule_warns_again_only_after_the_count_falls():
    g = native._WindowLoopGuard()
    seen = [g.observe("a") for _ in range(6)]
    assert seen[-1] == (True, False) and not any(w for w, _ in seen[:-1])
    assert g.observe("a") == (False, False)  # 7 of 10: already warned
    for k in "bcdefghijk":
        assert g.observe(k) == (False, False)  # "a" falls out of the window
    seen = [g.observe("a") for _ in range(6)]
    assert [w for w, _ in seen] == [False] * 5 + [True]  # a new run of "a" warns again
