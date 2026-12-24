"""Preview a single generated overview repair for a pinned Ozagia checkout."""

import argparse
import difflib
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile

from ozagia.core import repo_shape
from ozagia.core.consumer_intake import load
from ozagia.core.migration_delivery import original
from .local_authority import require

TARGET = "REPO_SHAPE.md"
ENVIRONMENT = "## Generation environment (observed; not checked)"


def preserve_git_observation(before, generated):
    """Keep branch observations on detached replay; change no other rendered lines."""
    prefix, env = generated.split(ENVIRONMENT)
    old = before.split(ENVIRONMENT)[1]
    git_line = r'^- Git: head `-`; ref `refs/heads/dev/[a-zA-Z0-9_.-]+`; state unknown\.$'
    prior = re.findall(git_line, old, re.M)
    detached = r'^- Git: head `[a-f0-9]{40}`; ref `-`; state read\.$'
    if len(prior) != 1 or len(re.findall(detached, env, re.M)) != 1:
        return generated
    updated = re.sub(detached, prior[0], env, flags=re.M)
    updated = updated.replace('configuration=read, git=read, git_files=',
                              'configuration=read, git=unknown, git_files=')
    if updated.split('\nStable content hash:')[0] != old.split('\nStable content hash:')[0]:
        return generated
    return prefix + ENVIRONMENT + updated

def proposal(root, revision, *, replay=False):
    root = Path(root).absolute()
    require(
        root.name == "ozagia"
        and root.resolve(strict=True) == root
        and re.fullmatch("[a-f0-9]{40}", revision)
    )
    target = root / TARGET

    def guard():
        require(
            not any(
                os.path.lexists(d / name)
                for d in (root, root / ".ozagia")
                for name in ("STOP", "PAUSE")
            )
        )
        require(
            original(root, "rev-parse", "HEAD").decode().strip() == revision
            and not original(root, "status", "--porcelain", "--untracked-files=all")
        )

    def render():
        guard()
        shape = repo_shape.build_shape(root, budget_s=20, exclude=[TARGET])
        require(
            shape["identity"]["package"] == "ozagia"
            and shape["environment"]["budget_exceeded"] is False
        )
        rendered = repo_shape.render_markdown(shape)
        require(rendered.count(ENVIRONMENT) == 1)
        return shape, preserve_git_observation(before, rendered) if replay else rendered

    guard()
    raw = load(target)
    require(raw and len(raw) <= 262144 and raw == original(root, "show", revision + ":" + TARGET))
    before = raw.decode()
    require(before.startswith("# ozagia — repository shape\n") and before.count(ENVIRONMENT) == 1)
    shape, text = render()
    check = repo_shape.check_file(target, shape, text)
    result = dict(
        revision=revision,
        file=TARGET,
        base=sha256(raw).hexdigest(),
        comparison=check["status"],
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )
    guard()
    require(load(target) == raw)
    if check["stable_same"]:
        return dict(result, status="current")
    require(
        check["status"] == "drift" and text.count(ENVIRONMENT) == 1 and len(text.encode()) <= 262144
    )
    with tempfile.TemporaryDirectory() as tmp:
        preview = Path(tmp) / TARGET
        preview.write_bytes(text.encode())
        fresh, again = render()
        require(
            again == text and repo_shape.check_file(preview, fresh, again)["status"] == "current"
        )
    guard()
    require(load(target) == raw)
    patch = "".join(
        difflib.unified_diff(
            before.splitlines(True), text.splitlines(True), "a/" + TARGET, "b/" + TARGET
        )
    )
    require(patch)
    return dict(
        result,
        status="review_required",
        attempts=1,
        content_hash=fresh["content_hash"],
        product=sha256(text.encode()).hexdigest(),
        diff=patch,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout")
    parser.add_argument("revision")
    args = parser.parse_args()
    print(json.dumps(proposal(args.checkout, args.revision), sort_keys=True))
