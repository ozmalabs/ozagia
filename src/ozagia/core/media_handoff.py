"""Export the tested diff, retaining Ozma's contributor certification hold."""

from hashlib import sha256
import os
from pathlib import Path

from ozagia.core.media_delivery import BASE, LIMITS, REVIEW_TREE, git, require
from ozagia.core.work_generation import digest

POLICY = "950c4dc472af4df7b45f595636ba48b2a5dc36fb90ef30725c9f1d804d7af124"
KIND = "media-review-patch-v1"


def inspect(root, index, check):
    policy = git(root, "show", BASE + ":CONTRIBUTING.md")
    require(
        sha256(policy).hexdigest() == POLICY
        and b"All contributions must include a DCO sign-off" in policy
    )
    require(
        index["base"] == BASE
        and index["tree"] == check["tree"] == REVIEW_TREE
        and check["verified"] is True
    )
    for item in (index, check):
        require(all(item[k] is v for k, v in LIMITS.items()))
    patch = git(root, "diff", "--binary", "--no-ext-diff", "--no-textconv", BASE, REVIEW_TREE)
    require(sha256(patch).hexdigest() == index["patch"] == check["patch"])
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


def export(path, root, index, check):
    patch, result = inspect(root, index, check)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        out.write(patch)
        out.flush()
        os.fsync(out.fileno())
    require(path.read_bytes() == patch)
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
    require(link == impl.get("media_handoff"))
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
        handoff["result"] == result
        and link == dict(record=key, file=path.name, **result)
        and path.is_file()
        and not path.is_symlink()
        and path.stat().st_mode & 0o777 == 0o600
        and path.stat().st_size == len(patch)
        and path.read_bytes() == patch
    )
