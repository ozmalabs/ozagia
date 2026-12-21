"""Compatibility surface for Word clients."""

from .representations import inspect


def inspect_runs(root, file):
    info = inspect(root, file)
    return {"file": info["file"], "base_sha256": info["base_sha256"], "runs": info["graph"]["runs"]}


def edit(root, script, *, write):
    from .dispatch import apply_edit_script, adapter_for, CodeEditError

    if adapter_for(script.get("file")) != "docx":
        raise CodeEditError("expected DOCX")
    return apply_edit_script(root, script, write=write)
