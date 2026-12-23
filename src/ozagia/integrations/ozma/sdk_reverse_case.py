"""One local SDK conformance change; only private projections are writable."""

from hashlib import sha256
import difflib
import subprocess
import tempfile

from ozagia.core import supervised, sdk_role_retention as retention
from .local_authority import require

PATH = "conformance/suites/python/test_delta_role_lease.py"
CASE = "test_checker_then_writer_after_release"


def product(base):
    text = base.decode()
    require(CASE not in text)
    start = text.index("    def test_writer_and_checker_conflict_survives_restart_and_aliases")
    end = text.index("    def test_revision_replay_and_takeover", start)
    reverse = text[start:end].replace(
        "test_writer_and_checker_conflict_survives_restart_and_aliases", CASE
    )
    reverse = (
        reverse.replace('"author"', '"reverse_role"')
        .replace('"reviewer"', '"author"')
        .replace('"reverse_role"', '"reviewer"')
    )
    return (text[:end] + reverse + text[end:]).encode()


def checksum(raw):
    return sha256(raw).hexdigest()


def candidate_tree(repo, revision, patch, expected, *, path=PATH):
    """Apply to a private index, read back the product, then reverse to the base."""
    from pathlib import Path
    from ozagia.core.media_delivery import git

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        git(root, "init", "-q", "--template=")
        objects = (
            git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects")
            .decode()
            .rstrip("\n")
        )
        require(Path(objects).is_absolute() and "\n" not in objects)
        (root / ".git/objects/info/alternates").write_text(objects + "\n")
        git(root, "read-tree", revision)
        base = git(root, "write-tree")
        require(base == git(root, "rev-parse", revision + "^{tree}"))
        (root / "change.patch").write_bytes(patch)
        git(root, "apply", "--cached", "change.patch")
        git(root, "diff", "--cached", "--check", revision)
        tree = git(root, "write-tree").decode().strip()
        require(
            git(root, "diff", "--name-only", "-z", revision, tree) == path.encode() + b"\0"
            and git(root, "show", tree + ":" + path) == expected
        )
        git(root, "apply", "--cached", "--reverse", "change.patch")
        require(git(root, "write-tree") == base)
        return tree


def run(role, folder, state, revision, stopped, parents):
    from .local_sdk_workers import sdk_tests

    repo = retention.sdk_tip.tracking(state).parents[4]
    return step(
        role,
        folder,
        repo,
        revision,
        stopped,
        parents,
        lambda **opts: sdk_tests(state, revision, **opts),
    )


def step(role, folder, repo, revision, stopped, parents, tests):
    base = retention.migration_delivery.original(repo, "show", revision + ":" + PATH)
    root = folder / "proposal"
    source = root / PATH
    require(not stopped())
    if role == "writer":
        candidate = product(base)
        root.mkdir(mode=0o700)
        source.parent.mkdir(parents=True)
        source.write_bytes(base)
        require(not stopped())
        supervised.stage(root, PATH, checksum(base), candidate.decode(), checksum(candidate))
        require(source.read_bytes() == candidate)
        return dict(revision=revision, base=checksum(base), product=checksum(candidate))
    raw = source.read_bytes()
    require(parents[0] == dict(revision=revision, base=checksum(base), product=checksum(raw)))
    if role == "review":
        before = tests()
        require(not stopped())
        after = tests(candidate=raw)
        require(after["passed"] == sorted(before["passed"] + [CASE]) and not stopped())
        require(tests(candidate=raw, control=True) and source.read_bytes() == raw)
        return dict(
            revision=revision, product=checksum(raw), passed=after["passed"], negative_control=True
        )
    require(
        role == "designation"
        and parents[1]["negative_control"] is True
        and parents[1]["product"] == checksum(raw)
        and CASE in parents[1]["passed"]
        and raw == product(base)
    )
    patch = b"".join(
        difflib.diff_bytes(
            difflib.unified_diff,
            base.splitlines(True),
            raw.splitlines(True),
            ("a/" + PATH).encode(),
            ("b/" + PATH).encode(),
        )
    )
    with tempfile.TemporaryDirectory() as tmp:
        from pathlib import Path

        dest = Path(tmp) / PATH
        dest.parent.mkdir(parents=True)
        dest.write_bytes(base)
        for args, expected in [([], raw), (["--reverse"], base)]:
            require(not stopped())
            subprocess.run(
                ["git", "apply", *args, "-"],
                input=patch,
                cwd=tmp,
                check=True,
                timeout=5,
                env={
                    "PATH": "/usr/bin",
                    "GIT_CEILING_DIRECTORIES": tmp,
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "HOME": tmp,
                },
            )
            require(dest.read_bytes() == expected)
    require(not stopped() and source.read_bytes() == raw)
    with (folder / "sdk-review.patch").open("xb") as out:
        out.write(patch)
    return dict(
        revision=revision,
        product=checksum(raw),
        patch=checksum(patch),
        rollback=checksum(base),
        integrated=False,
    )


def reopen(folder, results):
    writer, review, check = results
    require(
        writer["product"]
        == review["product"]
        == check["product"]
        == checksum((folder / "proposal" / PATH).read_bytes())
        and check["rollback"] == writer["base"]
        and review["negative_control"] is True
        and check["patch"] == checksum((folder / "sdk-review.patch").read_bytes())
    )
