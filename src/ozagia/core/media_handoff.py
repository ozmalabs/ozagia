"""Export the tested diff, retaining Ozma's contributor certification hold."""

from hashlib import sha256
import os
import stat
from pathlib import Path

from ozagia.core.media_delivery import BASE, LIMITS, REVIEW_TREE, TARGETS, check_combined, git, require
from ozagia.core.work_generation import digest

POLICY = "950c4dc472af4df7b45f595636ba48b2a5dc36fb90ef30725c9f1d804d7af124"
KIND = "media-review-patch-v1"


def inspect(root, index, check):
    policy = git(root, "show", BASE + ":CONTRIBUTING.md")
    require(
        sha256(policy).hexdigest() == POLICY
        and b"All contributions must include a DCO sign-off" in policy
    )
    check_combined(check, index)
    files = {
        path: sha256(git(root, "show", REVIEW_TREE + ":" + path)).hexdigest()
        for path in TARGETS.values()
    }
    patch = git(root, "diff", "--binary", "--no-ext-diff", "--no-textconv", BASE, REVIEW_TREE)
    expected = dict(base=BASE, tree=REVIEW_TREE, patch=sha256(patch).hexdigest(), files=files, **LIMITS)
    require(digest(index) == digest(expected))
    return patch, dict(
        base=BASE,
        tree=REVIEW_TREE,
        patch=index["patch"],
        policy=POLICY,
        requirement="CONTRIBUTING.md: contributor DCO sign-off required",
        status="awaiting_contributor",
        publication_authorized=False,
        **LIMITS,
    )


def verify_patch(path, patch, *, created=None):
    def identity(info):
        require(
            stat.S_ISREG(info.st_mode)
            and stat.S_IMODE(info.st_mode) == 0o600
            and info.st_nlink == 1
            and info.st_uid == os.geteuid()
            and info.st_size == len(patch)
        )
        return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns

    initial = identity(path.lstat())
    if created is not None:
        require(identity(created) == initial)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        require(identity(os.fstat(stream.fileno())) == initial)
        require(stream.read(len(patch) + 1) == patch)
        require(identity(os.fstat(stream.fileno())) == initial == identity(path.lstat()))


def export(path, root, index, check):
    patch, result = inspect(root, index, check)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        out.write(patch)
        out.flush()
        os.fsync(out.fileno())
        created = os.fstat(out.fileno())
    directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    verify_patch(path, patch, created=created)
    return result


def register(work, stages):
    link = stages.get("media_change")
    if not link:
        return
    job, check = link["index"], link["verification"]
    root = work.state / ("media-review-" + job)
    key = work.add(
        "ozma-media",
        KIND,
        [POLICY, digest(Path(__file__).read_text())],
        lambda: export(path, root, work.results[job], work.results[check]),
        parents=[job, check],
        heavy=True,
    )
    path = work.state / ("media-" + key + ".patch")
    if key in work.results:
        stages["media_handoff"] = dict(record=key, file=path.name, **work.results[key])


def audit(state, impl, queue, read):
    link = queue.get("media_handoff")
    require(digest(link) == digest(impl.get("media_handoff")))
    if not queue.get("media_change"):
        require(link is None)
        return
    require(isinstance(link, dict))
    from ozagia.core import media_delivery as delivery

    job = queue["media_change"]["index"]
    check = queue["media_change"]["verification"]
    index = read(job, delivery.KIND)
    verified = read(check, delivery.CHECK)
    key = link["record"]
    handoff = read(key, KIND)
    require(handoff["scope"]["parents"] == {job: index["digest"], check: verified["digest"]})
    patch, result = inspect(state / ("media-review-" + job), index["result"], verified["result"])
    path = state / ("media-" + key + ".patch")
    require(
        digest(handoff["result"]) == digest(result)
        and digest(link) == digest(dict(record=key, file=path.name, **result))
    )
    verify_patch(path, patch)
