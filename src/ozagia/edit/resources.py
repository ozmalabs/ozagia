"""Host-scoped resource access and explicit tracked-review commands."""

import base64
import getpass
import os
from pathlib import Path

from ozagia.core.bounded_read import read_bytes
from ozagia.integrations.ozma._delta.resource_access import Resolver, FilesAdapter, RecordAdapter
from ozagia.integrations.ozma._delta.record_provider import RecordProvider
from ozagia.integrations.ozma._delta.record_batch import RecordBatch
from ozagia.integrations.ozma._delta.ozmafs import PinnedFile, namespace
from . import governed, authority, txn
from .collaboration import Review


def view(root, files):
    root = Path(root).resolve()
    items = []
    for path in files:
        name = governed.relative(path)
        data = read_bytes(root, root / name, 64 * 1024**2)
        items.append((name, PinnedFile.from_bytes(txn.sha256_bytes(data), data)))
    return namespace(items)


def resolve(root, identity, actor, *, authorize, admit):
    resolver = Resolver(authorize=authorize)
    if authorize(actor, identity, "resolve") is not True:
        raise PermissionError("resource access denied")
    if identity.startswith("fs:"):
        if authorize(actor, identity, "read") is not True:
            raise PermissionError("file read denied")
        resolver.register("fs", FilesAdapter(view(root, [identity[3:]])))
    elif identity.startswith("record:"):
        resolver.register("record", RecordAdapter(records(root), admit=admit))
    return resolver.resolve(identity, actor)


def records(root):
    db = governed.database(root).with_name("records.sqlite3")
    if db.is_symlink():
        raise ValueError("linked record store")
    db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return RecordProvider(db)


def resource_command(root, request, *, write=False):
    op = request["action"]
    if op not in ("capabilities", "read", "observe", "create", "update", "batch", "compensate"):
        raise ValueError("unknown resource operation")
    if write != (op in ("create", "update", "batch", "compensate")):
        raise ValueError("use --apply only for mutations")
    if write and (authority.policy(root) or os.environ.get("OZAGIA_EDIT_TICKET")):
        raise PermissionError(
            "record writes require a host admission adapter under organizational policy"
        )

    def local(*_):
        return True

    if op in ("batch", "compensate"):
        batch = RecordBatch(records(root))
        method = batch.apply if op == "batch" else batch.compensate
        return method(request["changes"], request["attempt"], authorize=local, admit=local)
    identity = request["identity"]
    if write and not identity.startswith("record:"):
        raise ValueError("only records support conditional resource writes")
    if op == "create":
        return records(root).create(identity[7:], request["state"], authorize=local)
    item = resolve(root, identity, os.getuid(), authorize=local, admit=local)
    if op == "update":
        return item.propose(request["version"], request["state"], request["attempt"])
    value = getattr(item, op)()
    return (
        {"value": value}
        if not isinstance(value, bytes)
        else {"base64": base64.b64encode(value).decode()}
    )


@governed.exclusive
def review_command(root, file, request, *, decide=False):
    authority.worker(root, governed.relative(file))
    action = request["action"]
    actor = "operator:" + str(os.getuid()) if decide else "editor:" + getpass.getuser()
    if action == "decide" and (
        not decide or authority.policy(root) or os.environ.get("OZAGIA_EDIT_TICKET")
    ):
        raise PermissionError("host review authority required")
    review = Review(
        root,
        file,
        authorize=lambda _, op, rid: op == "read" or op == ("decide" if decide else "suggest"),
    )
    if action != "state" and request.get("base_sha256") != review.base:
        raise ValueError("stale or missing review workspace base")
    doc = review.document
    token = review.join(actor)
    if action == "suggest":
        doc.splice(
            token,
            request["revision"],
            request["start"],
            request["end"],
            request["before"],
            request["after"],
        )
    elif action == "comment":
        doc.comment(token, request["revision"], request["start"], request["end"], request["body"])
    elif action == "decide":
        doc.review(token, request["revision"], request["id"], request["decision"])
    elif action == "import":
        review.suggest_word(token, base64.b64decode(request["base64"], validate=True))
    elif action == "export":
        return {
            "base64": base64.b64encode(review.export(token)).decode(),
            "scope": "plain-text Word projection",
        }
    elif action != "state":
        raise ValueError("unknown tracked review operation")
    return {"state": doc.state(token), "base_sha256": review.base, "delta_point": review.project()}
