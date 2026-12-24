"""Run a disposable Gitea / native review comparison. See docs/results/native-forge-reference.md."""

import base64
import hashlib
import http.client
import json
import platform
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path

from ozagia.native_changes_lab import disposable

SHA256 = "a3031853e67c53714728ef705642c9046a11fb0ea356aff592e23efe6114607d"
TITLE = "Add apple"
BODY = "Capitalize Apple"
KEY = "file:README.md"


def native():
    with disposable() as lab:
        source = lab.source.read_bytes()
        point = lab.propose(
            {KEY: b"# Orchard\napple\n"}, title=TITLE, issue="task:7", session="session:3"
        )
        (item,) = lab.inbox("bea")
        assert item["status"] == "open"
        lab.comment("bea", point, KEY, 10, 15, BODY)
        (thread,) = lab.threads("ada")
        assert thread["point"] == point and thread["quote"] == "apple"
        assert thread["messages"] == [dict(author="bea", body=BODY)]
        print("native", item["id"], item["status"], thread)
        try:
            lab.review("bea", point, approve=True)
        except ValueError as exc:
            assert str(exc) == "missing current check"
            print("native approval before check:", exc)
        else:
            raise AssertionError("approval without check")
        lab.check(point, passed=True)
        vote = lab.review("bea", point, approve=True)
        (item,) = lab.inbox("ada")
        print("native", item["status"], item["votes"])
        assert item["status"] == "open" and len(item["votes"]) == 1
        lab.review("cy", vote, approve=False)
        (item,) = lab.inbox("ada")
        print("native", item["status"], item["votes"])
        assert item["status"] == "rejected" and lab.source.read_bytes() == source


@contextmanager
def server(binary, root):
    with binary.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SHA256:
            raise ValueError("expected official Gitea 1.25.4 linux-amd64")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = root / "app.ini"
    config.write_text(f"""[server]
HTTP_ADDR = 127.0.0.1
HTTP_PORT = {port}
ROOT_URL = http://127.0.0.1:{port}/
DISABLE_SSH = true
OFFLINE_MODE = true
APP_DATA_PATH = {root}/data
[database]
DB_TYPE = sqlite3
PATH = {root}/db.sqlite
[repository]
ROOT = {root}/repos
[security]
INSTALL_LOCK = true
SECRET_KEY = {secrets.token_hex(32)}
INTERNAL_TOKEN = {secrets.token_hex(64)}
[service]
DISABLE_REGISTRATION = true
REQUIRE_SIGNIN_VIEW = true
[actions]
ENABLED = false
[picture]
DISABLE_GRAVATAR = true
ENABLE_FEDERATED_AVATAR = false
[cron]
ENABLED = false
[log]
LEVEL = Error
""")
    env = dict(
        PATH="/usr/bin:/bin",
        HOME=str(root),
        TMPDIR=str(root),
        GITEA_WORK_DIR=str(root),
        GIT_CONFIG_NOSYSTEM="1",
    )
    cmd = [binary, "--config", config]
    print(subprocess.check_output([binary, "--version"], env=env, cwd=root, text=True).strip())
    passwords = {user: secrets.token_urlsafe(24) + "9aA!" for user in ("ada", "bea", "cy")}
    subprocess.run([*cmd, "migrate"], cwd=root, env=env, check=True)
    for user, password in passwords.items():
        subprocess.run(
            [
                *cmd,
                "admin",
                "user",
                "create",
                "--username",
                user,
                "--email",
                user + "@example.invalid",
                "--password",
                password,
                "--must-change-password=false",
            ],
            cwd=root,
            env=env,
            check=True,
        )

    def api(user, path, method="GET", **data):
        auth = base64.b64encode(f"{user}:{passwords[user]}".encode()).decode()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request(
                method,
                "/api/v1" + path,
                json.dumps(data) if data else None,
                {"Authorization": "Basic " + auth, "Content-Type": "application/json"},
            )
            res = conn.getresponse()
            raw = res.read()
            print(user, method, path, res.status)
            if not 200 <= res.status < 300:
                raise RuntimeError(raw)
            return json.loads(raw) if raw else None
        finally:
            conn.close()

    proc = subprocess.Popen([*cmd, "web"], cwd=root, env=env)
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                print(api("ada", "/version"))
                break
            except ConnectionRefusedError:
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise
                time.sleep(0.1)
        yield api
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def forge(api):
    repo = "/repos/ada/orchard"
    api("ada", "/user/repos", "POST", name="orchard", private=True, default_branch="main")
    for user in ("bea", "cy"):
        api("ada", repo + "/collaborators/" + user, "PUT", permission="write")
    readme = repo + "/contents/README.md"
    base = api(
        "ada", readme, "POST", content=base64.b64encode(b"# Orchard\n").decode(), message="Seed"
    )
    edit = api(
        "ada",
        readme,
        "PUT",
        branch="main",
        new_branch="apple",
        sha=base["content"]["sha"],
        content=base64.b64encode(b"# Orchard\napple\n").decode(),
        message=TITLE,
    )
    head = edit["commit"]["sha"]
    pr = api("ada", repo + "/pulls", "POST", head="apple", base="main", title=TITLE)
    assert pr["state"] == "open" and pr["head"]["sha"] == head
    path = repo + "/pulls/" + str(pr["number"])
    reviews = path + "/reviews"
    comment = api(
        "bea",
        reviews,
        "POST",
        event="COMMENT",
        commit_id=head,
        comments=[dict(path="README.md", new_position=2, body=BODY)],
    )
    (line,) = api("ada", reviews + f"/{comment['id']}/comments")
    print("inline", line["path"], line["position"], line["body"], line["diff_hunk"])
    assert line["commit_id"] == head and line["user"]["login"] == "bea"
    assert line["body"] == BODY and line["path"] == "README.md" and line["position"] == 2
    for user, event in [("bea", "APPROVED"), ("cy", "REQUEST_CHANGES")]:
        review = api(user, reviews, "POST", event=event, commit_id=head, body=event)
        assert review["state"] == event and review["commit_id"] == head
    rows = api("ada", reviews)
    states = [(r["user"]["login"], r["state"]) for r in rows]
    print(states)
    assert states == [("bea", "COMMENT"), ("bea", "APPROVED"), ("cy", "REQUEST_CHANGES")]
    current = api("ada", path)
    print("PR", current["state"], "merged", current["merged"])
    assert current["state"] == "open" and not current["merged"]
    assert api("ada", repo + "/branches/main")["commit"]["id"] == base["commit"]["sha"]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for assertions")
    print(
        "Python",
        platform.python_version(),
        "ozagia",
        version("ozagia"),
        subprocess.check_output(["git", "--version"], text=True).strip(),
    )
    native()
    with tempfile.TemporaryDirectory(prefix="forge-reference-") as directory:
        with server(Path(sys.argv[1]).resolve(), Path(directory)) as request:
            forge(request)
