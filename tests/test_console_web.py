"""Serving the built site (``--ui next``) beside the classic console."""
from __future__ import annotations

import http.client
import os
import re
import threading
from pathlib import Path

import pytest

from ozagia import console

INDEX = (b'<!doctype html><html><head><script src="/theme-init.js"></script>'
         b'<script type="module" src="/assets/index-abc123.js"></script></head>'
         b'<body><div id="app"></div></body></html>')


@pytest.fixture()
def web_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "console_web"
    (directory / "assets").mkdir(parents=True)
    (directory / "index.html").write_bytes(INDEX)
    (directory / "theme-init.js").write_text("void 0;\n")
    (directory / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (directory / "assets" / "index-abc123.js").write_text("export {};\n")
    (directory / "assets" / "index-abc123.css").write_text("body{}\n")
    monkeypatch.setattr(console, "_WEB_DIR", directory)
    return directory


def _start(root: Path, ui: str):
    root.mkdir(exist_ok=True)
    server = console.create_server(root, port=0, ui=ui)
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    return server, thread


@pytest.fixture()
def next_server(tmp_path: Path, web_dir: Path):
    server, thread = _start(tmp_path / "project", "next")
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


@pytest.fixture()
def classic_server(tmp_path: Path, web_dir: Path):
    server, thread = _start(tmp_path / "project", "classic")
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def _get(server: console.ConsoleServer, target: str, *, method: str = "GET"):
    connection = http.client.HTTPConnection(
        server.server_address[0], server.server_port, timeout=5)
    try:
        connection.request(method, target)
        response = connection.getresponse()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
    finally:
        connection.close()


def test_default_ui_is_classic_at_root(classic_server):
    status, headers, body = _get(classic_server, "/")
    assert status == 200
    assert b"Ozagia workspace" in body
    assert "'unsafe-inline'" in headers["content-security-policy"]
    status, _, _ = _get(classic_server, "/system/components")
    assert status == 404


def test_next_ui_serves_site_at_root_and_app_paths(next_server):
    for path in ("/", "/system/components", "/p/ozagia/g/intent-1/plan", "/needs-you/"):
        status, headers, body = _get(next_server, path)
        assert status == 200, path
        assert body == INDEX
        assert headers["content-type"].startswith("text/html")
        assert headers["cache-control"] == "no-store"
        csp = headers["content-security-policy"]
        assert "script-src 'self'" in csp and "style-src 'self'" in csp
        assert "unsafe-inline" not in csp


def test_classic_console_stays_available_under_next(next_server):
    status, headers, body = _get(next_server, "/classic")
    assert status == 200
    assert b"Ozagia workspace" in body
    assert "'unsafe-inline'" in headers["content-security-policy"]


def test_static_files_have_types_and_cache_rules(next_server):
    status, headers, body = _get(next_server, "/assets/index-abc123.js")
    assert status == 200 and body == b"export {};\n"
    assert headers["content-type"] == "text/javascript; charset=utf-8"
    assert headers["cache-control"] == "public, max-age=31536000, immutable"
    assert headers["x-content-type-options"] == "nosniff"
    status, headers, _ = _get(next_server, "/assets/index-abc123.css")
    assert status == 200 and headers["content-type"].startswith("text/css")
    status, headers, _ = _get(next_server, "/theme-init.js")
    assert status == 200 and headers["cache-control"] == "no-cache"
    status, headers, _ = _get(next_server, "/favicon.svg")
    assert status == 200 and headers["content-type"] == "image/svg+xml"
    status, headers, body = _get(next_server, "/favicon.svg", method="HEAD")
    assert status == 200 and body == b"" and int(headers["content-length"]) > 0


@pytest.mark.parametrize("target", [
    "/assets/missing.js",
    "/assets/../index.html",
    "/assets/%2e%2e/index.html",
    "/index.html",
    "/assets/index-abc123.exe",
    "/.hidden.js",
    "/assets/sub/dir.js",
])
def test_unknown_or_unsafe_files_are_refused(next_server, target):
    status, _, body = _get(next_server, target)
    assert status == 404, target
    assert INDEX not in body


def test_api_prefixed_traversal_needs_the_token(next_server):
    status, _, body = _get(next_server, "/api/../theme-init.js")
    assert status == 401
    assert b"void 0" not in body


def test_symlink_out_of_build_directory_is_refused(next_server, web_dir, tmp_path):
    secret = tmp_path / "secret.js"
    secret.write_text("secret")
    os.symlink(secret, web_dir / "assets" / "leak.js")
    status, _, body = _get(next_server, "/assets/leak.js")
    assert status == 404
    assert b"secret" not in body


def test_api_paths_never_fall_back_to_the_site(next_server):
    status, headers, body = _get(next_server, "/api/unknown")
    assert status == 401
    assert headers["content-type"].startswith("application/json")


def test_valid_token_on_a_deep_link_sets_the_cookie(next_server):
    token = next_server.state.token
    status, headers, _ = _get(next_server, f"/system/components?token={token}")
    assert status == 200
    assert headers["set-cookie"].startswith(f"{console.COOKIE_NAME}={token};")
    assert "HttpOnly" in headers["set-cookie"]


def test_invalid_token_on_a_page_is_refused(next_server):
    for path in ("/", "/classic", "/system/components"):
        status, headers, _ = _get(next_server, f"{path}?token=wrong")
        assert status == 401, path
        assert "set-cookie" not in headers


def test_missing_build_reports_how_to_build(next_server, web_dir):
    (web_dir / "index.html").unlink()
    status, _, body = _get(next_server, "/")
    assert status == 503
    assert b"web_ui_unavailable" in body and b"--ui classic" in body


def test_unknown_ui_is_rejected(tmp_path):
    with pytest.raises(console.ConsoleError, match="ui must be one of"):
        console.create_server(tmp_path, port=0, ui="fancy")


def test_cli_accepts_ui_choice():
    assert console.build_parser().parse_args(["--ui", "next"]).ui == "next"
    assert console.build_parser().parse_args([]).ui == "classic"


def test_committed_build_references_existing_assets():
    """The packaged build must be complete: every referenced file is present."""
    directory = Path(console.__file__).with_name("console_web")
    index = (directory / "index.html").read_text(encoding="utf-8")
    references = [ref for ref in re.findall(r'(?:src|href)="(/[^"]+)"', index)
                  if "." in ref.rsplit("/", 1)[-1]]
    assert references, "index.html references no assets"
    for reference in references:
        assert (directory / reference.lstrip("/")).is_file(), reference
    assert "<script>" not in index, "inline script would break the site CSP"


def test_encoded_goal_paths_are_app_pages(next_server):
    status, _, body = _get(next_server, "/p/fixture/g/intent-e2e%3Astandalone%2Ev2")
    assert status == 200 and body == INDEX


def _get_authed(server, target):
    connection = http.client.HTTPConnection(
        server.server_address[0], server.server_port, timeout=5)
    try:
        connection.request("GET", target, headers={
            "Cookie": f"{console.COOKIE_NAME}={server.state.token}"})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_site_summary_reports_projects_without_reading_journals(tmp_path, web_dir):
    import json as _json

    from ozagia.core.outcomes import OutcomeStore
    from ozagia.core.outcomes.project_workspace import ProjectRegistration

    with_journal = tmp_path / "with"
    with_journal.mkdir()
    OutcomeStore(with_journal).submit_intent("Seed", intent_id="seed", idempotency_key="seed")
    without = tmp_path / "without"
    without.mkdir()
    server = console.create_server(tmp_path, port=0, ui="next", projects=[
        ProjectRegistration("with", "With journal", with_journal),
        ProjectRegistration("without", "No journal", without)], manage_registry=False)
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        status, _, _ = _get(server, "/api/site/summary")
        assert status == 401
        status, body = _get_authed(server, "/api/site/summary")
        assert status == 200
        payload = _json.loads(body)
        assert payload == {
            "schema": "ozagia.console.site_summary.v1",
            "projects": [{"id": "with", "name": "With journal", "journal": "present", "role": "owner"},
                         {"id": "without", "name": "No journal", "journal": "absent", "role": "owner"}],
            "writes": True}
        assert str(tmp_path) not in body.decode()
        assert not (without / ".ozagia").exists(), "the summary must not create state"
        status, _ = _get_authed(server, "/api/site/summary?x=1")
        assert status == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
