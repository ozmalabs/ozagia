"""Coordinator for authenticated participants in a separate, tracked text review."""

import hashlib
from pathlib import Path

from ozagia.edit.governed import database, log, relative
from ozagia.core.bounded_read import read_bytes
from ozagia.integrations.ozma._delta.coauthor import Document
from ozagia.integrations.ozma._delta.delta_anchors import Resource
from ozagia.integrations.ozma._delta.delta_docx import export_docx
from ozagia.integrations.ozma._delta.delta_docx_read import read_docx


class Review:
    """One host-managed instance per revision. Host supplies authenticated role grants."""

    def __init__(self, root, file, *, authorize):
        file = relative(file)
        root = Path(root).resolve()
        if not callable(authorize):
            raise TypeError("host authorization required")
        self.authorize = authorize
        data = read_bytes(root, root / file, 16 * 1024**2)
        self.base = hashlib.sha256(data).hexdigest()
        self.imported = None
        if file.lower().endswith(".docx"):
            self.imported = read_docx(data)
            text = self.imported["text"]
        elif file.lower().endswith((".md", ".markdown")):
            text = data.decode("utf-8-sig")
        else:
            raise ValueError("expected Word or Markdown")
        self.events = log(root)
        self.identity = self.events.locations.bind(file)
        resource = Resource("ozagia", "document-review", self.identity + ":" + self.base)
        db = database(root).parent / (self.identity + "-" + self.base + ".sqlite3")
        self.document = Document(str(db), text, tracking=True, resource=resource)

    def join(self, actor):
        if self.authorize(actor, "read", self.identity) is not True:
            raise PermissionError("review access denied")
        return self.document.join(
            actor,
            edit=self.authorize(actor, "suggest", self.identity) is True,
            review=self.authorize(actor, "decide", self.identity) is True,
        )

    def export(self, token):
        """New plain-text Word projection only. Never overwrite the source package."""
        return export_docx(self.document.state(token))

    def project(self):
        return self.document.project(self.events.ledger)

    def suggest_word(self, token, data):
        """Submit supported Word revisions as plain paragraph suggestions by the importer."""
        from ozagia.integrations.ozma._delta.delta_offline import checkout, replace
        from ozagia.integrations.ozma._delta.delta_structure import create
        from ozagia.integrations.ozma._delta.delta_word import word_edits

        state = self.document.state(token)
        branch = checkout(state)
        branch["id"] = hashlib.sha256(data).hexdigest()
        base = create(state["resource_id"], state["text"].split("\n"), [])
        edits = {e["target"]: e["after"] for e in word_edits(base, data)}
        offset = 0
        for block in base["blocks"]:
            end = offset + len(block["text"])
            if block["id"] in edits:
                replace(branch, offset, end, edits[block["id"]])
            offset = end + 1
        return self.document.submit(token, branch)
