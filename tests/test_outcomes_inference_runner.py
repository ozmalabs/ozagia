from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
from threading import Barrier, Thread
import time

import pytest

from ozagia.core.outcomes.errors import (
    OutcomeError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes import inference
from ozagia.core.outcomes.inference import (
    _run_with_resolver,
    run_local_inference_fallback,
)
from ozagia.core.outcomes.quota import admit_work
from ozagia.core.outcomes.records import inference_authorization_action_digest
from ozagia.core.outcomes.store import OutcomeStore


@pytest.fixture(autouse=True)
def _live_and_private_api_key(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OZAGIA_EVAL_LIVE", "1")
    key_path = tmp_path / "hyperqwen-api-key"
    key_path.write_text("test-dummy-key\n", encoding="utf-8")
    key_path.chmod(0o600)
    monkeypatch.setattr(inference, "HYPERQWEN_API_KEY_PATH", key_path)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _world(root: Path, prompt: str = "analyze this", *,
           model: str = "qwen3.8-27b", project_scope: bool = False,
           max_output_tokens: int = 300):
    store = OutcomeStore(root, clock=lambda: 1000)
    intent = store.submit_intent("Produce a bounded analysis",
                                 intent_id="intent-runner")["intent_id"]
    link_id = None
    scope_epoch = None
    if project_scope:
        link_id = store.link_project(
            intent, "project-runner", link_id="link-runner",
            now_ms=1000)["link_id"]
        scope_epoch = store.grant_project_scope(
            intent, link_id, ["read"], now_ms=1000)["epoch"]
    work = store.add_work(
        intent, "Analyze authorized input", work_id="work-runner",
        project_ref="project-runner" if project_scope else None,
        project_link_id=link_id, now_ms=1000)["work_id"]
    window = [{
        "window_id": "tokens", "starts_at_ms": 0, "ends_at_ms": 10_000,
        "limit_units": 2000, "consumed_units": 0, "uncertainty_units": 0,
        "settled_units_included": 0, "observed_at_ms": 950,
        "source_ref": "reading:tokens", "unit": "tokens", "mode": "hard",
        "enforcement": "local_admission",
    }]
    admit_work(store, intent, work, "reserve-first", 400, unit="tokens",
               windows=window, required_window_ids=["tokens"], now_ms=1000)
    first = store.start_attempt(intent, work, attempt_id="attempt-first",
                                quota_reservation_id="reserve-first", now_ms=1000)
    store.finish_attempt(intent, first["attempt_id"], "failed", now_ms=1000)
    store.retry_work(intent, work, now_ms=1000)
    admit_work(store, intent, work, "reserve-infer", 400, unit="tokens",
               windows=window, required_window_ids=["tokens"], now_ms=1000)
    attempt = store.start_attempt(intent, work, attempt_id="attempt-infer",
                                  quota_reservation_id="reserve-infer", now_ms=1000)
    revision = store.materialize().intent(intent).revision_hash
    input_digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    endpoint_ref = "local:hyperqwen"
    action = inference_authorization_action_digest(
        intent, revision, attempt["attempt_id"], "attempt-first", model,
        endpoint_ref, input_digest, 100, max_output_tokens, 30_000, "reserve-infer",
        link_id, scope_epoch)
    store.record_gate(intent, "model-gate", action_digest=action,
                      revision_hash=revision, now_ms=1000)
    decision = store.record_decision(
        intent, "model-gate", "approved", revision_hash=revision,
        action_digest=action, now_ms=1000)
    auth = store.authorize_inference_fallback(
        intent, attempt_id=attempt["attempt_id"],
        failed_attempt_id="attempt-first", gate_id="model-gate",
        decision_ref=decision["decision_ref"], model_ref=model,
        endpoint_ref=endpoint_ref, input_digest=input_digest,
        max_input_tokens=100, max_output_tokens=max_output_tokens,
        max_duration_ms=30_000, quota_reservation_id="reserve-infer",
        project_link_id=link_id, scope_epoch=scope_epoch,
        now_ms=1000)
    return store, intent, auth["authorization_id"], prompt


def _serve(tmp_path: Path, response: bytes | None = None, *, status: int = 200,
           drop: bool = False, slow_delay: float | None = None):
    requests: list[dict[str, object]] = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            request = json.loads(raw)
            request["_authorization_header"] = self.headers.get("Authorization")
            requests.append(request)
            if drop:
                self.connection.shutdown(2)
                self.connection.close()
                return
            body = response or json.dumps({
                "choices": [{"message": {"content": "bounded proposal"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 3},
            }).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if slow_delay is None:
                self.wfile.write(body)
            else:
                try:
                    for byte in body:
                        self.wfile.write(bytes((byte,)))
                        self.wfile.flush()
                        time.sleep(slow_delay)
                except OSError:
                    pass

        def log_message(self, *_args):
            pass

    server = _Server(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/v1"
    return server, thread, base, requests


def _run(store: OutcomeStore, intent: str, auth_id: str, prompt: str,
         base: str, **kwargs):
    return _run_with_resolver(
        store, intent, auth_id, prompt,
        endpoint_resolver=lambda alias: base, live=True, **kwargs)


def test_runner_sends_one_tool_free_request_and_persists_proposal_not_evidence(
        tmp_path: Path) -> None:
    store, intent, auth, prompt = _world(tmp_path)
    server, thread, base, requests = _serve(tmp_path)
    try:
        result = _run(store, intent, auth, prompt, base)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()

    assert result["status"] == "complete"
    assert len(requests) == 1
    assert requests[0]["model"] == "qwen3.8-27b"
    assert requests[0]["max_tokens"] == 300
    assert requests[0]["_authorization_header"] == "Bearer test-dummy-key"
    assert "tools" not in requests[0]
    state = OutcomeStore(tmp_path).materialize()
    assert state.inference_receipts[auth].payload["status"] == "complete"
    assert state.evidence == {}
    proposal = store.directory / result["proposal_ref"]
    assert proposal.read_text() == "bounded proposal"
    assert hashlib.sha256(proposal.read_bytes()).hexdigest() == result["output_digest"]


def test_small_output_limit_allows_openai_json_envelope_overhead(
        tmp_path: Path) -> None:
    store, intent, auth, prompt = _world(
        tmp_path, max_output_tokens=16)
    response = json.dumps({
        "choices": [{"message": {"content": "small text"}}],
        "usage": {"prompt_tokens": 4, "completion_tokens": 3},
    }).encode()
    assert len(response) > 16
    assert len("small text".encode()) <= 16
    server, thread, base, requests = _serve(tmp_path, response)
    try:
        result = _run(store, intent, auth, prompt, base)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert result["status"] == "complete"
    assert requests[0]["max_tokens"] == 16
    assert (store.directory / result["proposal_ref"]).read_text() == "small text"


def test_non_2xx_becomes_uncertain_and_never_retries(tmp_path: Path) -> None:
    store, intent, auth, prompt = _world(tmp_path)
    server, thread, base, requests = _serve(tmp_path, b"server error", status=503)
    try:
        result = _run(store, intent, auth, prompt, base)
        with pytest.raises(OutcomeTransitionError, match="already started"):
            _run(store, intent, auth, prompt, base)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert result["status"] == "uncertain"
    assert len(requests) == 1
    assert store.materialize().inference_receipts[auth].payload["status"] == "uncertain"
    assert "reserve-infer" not in store.materialize().quota_settlements


def test_disconnect_after_request_is_uncertain_and_not_retried(tmp_path: Path) -> None:
    store, intent, auth, prompt = _world(tmp_path)
    server, thread, base, requests = _serve(tmp_path, drop=True)
    try:
        result = _run(store, intent, auth, prompt, base, timeout_s=2)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert result["status"] == "uncertain"
    assert len(requests) == 1
    with pytest.raises(OutcomeTransitionError, match="already started"):
        _run(store, intent, auth, prompt, base)


def test_total_deadline_closes_slow_trickle_and_records_uncertain(
        tmp_path: Path, monkeypatch) -> None:
    store, intent, auth, prompt = _world(tmp_path)
    # The HTTP deadline starts after the durable request-start write and
    # ends before the uncertain receipt is journaled. Keep both writes real.
    start_request = store.start_inference_request
    uncertain = inference._uncertain
    boundaries = []

    def start(*args, **kwargs):
        result = start_request(*args, **kwargs)
        boundaries.append(time.monotonic())
        return result

    def finish(*args, **kwargs):
        boundaries.append(time.monotonic())
        return uncertain(*args, **kwargs)

    monkeypatch.setattr(store, 'start_inference_request', start)
    monkeypatch.setattr(inference, '_uncertain', finish)
    slow_response = json.dumps({
        "choices": [{"message": {"content": "bounded proposal"}}],
        "usage": {"prompt_tokens": 4, "completion_tokens": 3},
    }).encode()
    server, thread, base, requests = _serve(
        tmp_path, slow_response, slow_delay=0.03)
    try:
        result = _run(store, intent, auth, prompt, base, timeout_s=0.25)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert result["status"] == "uncertain"
    started, finished = boundaries
    assert finished - started < 0.6
    assert len(requests) == 1
    assert store.materialize().inference_receipts[auth].payload["status"] == "uncertain"
    assert "reserve-infer" not in store.materialize().quota_settlements


def test_crash_after_request_started_refuses_after_store_reopen(
        tmp_path: Path) -> None:
    store, intent, auth, prompt = _world(tmp_path)
    store.start_inference_request(intent, auth, request_id="crash-window",
                                  now_ms=1000)
    reopened = OutcomeStore(tmp_path, clock=lambda: 1000)
    server, thread, base, requests = _serve(tmp_path)
    try:
        with pytest.raises(OutcomeTransitionError, match="already started"):
            _run(reopened, intent, auth, prompt, base)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert requests == []
    assert auth in reopened.materialize().inference_requests
    assert auth not in reopened.materialize().inference_receipts


def test_two_fallback_runners_race_to_one_request_and_receipt(
        tmp_path: Path) -> None:
    store, intent, auth, prompt = _world(tmp_path)
    server, thread, base, requests = _serve(tmp_path)
    barrier = Barrier(2)

    def runner():
        def resolve(_alias: str) -> str:
            barrier.wait(timeout=5)
            return base

        try:
            return _run_with_resolver(
                store, intent, auth, prompt,
                endpoint_resolver=resolve,
                live=True)
        except OutcomeError as exc:
            return exc

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _index: runner(), range(2)))
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert sum(isinstance(result, dict)
               and result.get("status") == "complete" for result in results) == 1
    assert sum(isinstance(result, OutcomeError) for result in results) == 1
    assert len(requests) == 1
    state = OutcomeStore(tmp_path).materialize()
    assert len(state.inference_requests) == 1
    assert len(state.inference_receipts) == 1


def test_revoked_project_scope_blocks_request_after_authorization(
        tmp_path: Path) -> None:
    store, intent, auth, prompt = _world(tmp_path, project_scope=True)
    auth_payload = store.materialize().inference_authorizations[auth].payload
    store.revoke_project_scope(
        intent, auth_payload["project_link_id"], reason="test revoke",
        now_ms=1000)
    server, thread, base, requests = _serve(tmp_path)
    try:
        with pytest.raises(OutcomeStaleError, match="read scope was revoked"):
            _run(store, intent, auth, prompt, base)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert requests == []
    assert auth not in store.materialize().inference_requests


def test_policy_denials_happen_before_request_start_or_network(tmp_path: Path) -> None:
    store, intent, auth, prompt = _world(tmp_path)
    server, thread, base, requests = _serve(tmp_path)
    try:
        with pytest.raises(OutcomeValidationError, match="timeout"):
            _run_with_resolver(store, intent, auth, prompt,
                               endpoint_resolver=lambda _alias: base,
                               timeout_s=30_001, live=True)
        with pytest.raises(OutcomeStaleError, match="input digest"):
            _run(store, intent, auth, prompt + " changed", base)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert requests == []
    assert auth not in store.materialize().inference_requests

    wrong_root = tmp_path / "wrong-model"
    wrong_root.mkdir()
    wrong_store, wrong_intent, wrong_auth, wrong_prompt = _world(
        wrong_root, model="other-model")
    server, thread, base, requests = _serve(tmp_path)
    try:
        with pytest.raises(OutcomeValidationError, match="model alias"):
            _run(wrong_store, wrong_intent, wrong_auth, wrong_prompt, base)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert requests == []
    assert wrong_auth not in wrong_store.materialize().inference_requests


def test_live_gate_and_private_key_failure_happen_before_request_start(
        tmp_path: Path, monkeypatch) -> None:
    store, intent, auth, prompt = _world(tmp_path)
    with pytest.raises(OutcomeValidationError, match="live=True"):
        run_local_inference_fallback(store, intent, auth, prompt)
    monkeypatch.delenv("OZAGIA_EVAL_LIVE")
    with pytest.raises(OutcomeValidationError, match="live=True"):
        run_local_inference_fallback(store, intent, auth, prompt, live=True)
    assert auth not in store.materialize().inference_requests

    monkeypatch.setenv("OZAGIA_EVAL_LIVE", "1")
    monkeypatch.setattr(inference, "HYPERQWEN_API_KEY_PATH",
                        tmp_path / "missing-key")
    with pytest.raises(OutcomeValidationError, match="API key"):
        _run_with_resolver(store, intent, auth, prompt,
                           endpoint_resolver=lambda _alias: "http://127.0.0.1:1/v1",
                           live=True)
    assert auth not in store.materialize().inference_requests


def test_input_byte_cap_and_bad_output_are_uncertain_or_refused(
        tmp_path: Path) -> None:
    # A tokenizer-free byte bound is intentionally 1 byte per authorized
    # input token; exact boundary is accepted, one additional byte is refused.
    exact_root = tmp_path / "exact"
    exact_root.mkdir()
    prompt = "x" * 100
    store, intent, auth, prompt = _world(exact_root, prompt)
    server, thread, base, requests = _serve(tmp_path)
    try:
        result = _run(store, intent, auth, prompt, base)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert result["status"] == "complete"
    assert len(requests) == 1

    prompt = "x" * 101
    store, intent, auth, _ = _world(tmp_path, prompt)
    server, thread, base, requests = _serve(tmp_path)
    try:
        with pytest.raises(OutcomeValidationError, match="input byte limit"):
            _run(store, intent, auth, prompt, base)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert requests == []
    assert auth not in store.materialize().inference_requests

    prompt = "x"
    second_root = tmp_path / "second"
    second_root.mkdir()
    store, intent, auth, prompt = _world(second_root, prompt)
    oversized = json.dumps({
        "choices": [{"message": {"content": "z" * 301}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }).encode()
    server, thread, base, requests = _serve(tmp_path, oversized)
    try:
        result = _run(store, intent, auth, prompt, base)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert result["status"] == "uncertain"
    assert len(requests) == 1
