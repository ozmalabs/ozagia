"""Preserve Word packages and use the SDK's direct-run addressing."""

from zipfile import BadZipFile

from ozagia.edit import txn
from ozagia.edit.code_edit import CodeEditError, FORBIDDEN_SCRIPT_KEYS
from ozagia.integrations.ozma._delta.delta_word_patch import MAX_INPUT, editable_runs, patch_docx


def source(root, file):
    from pathlib import Path

    if (
        not isinstance(file, str)
        or txn.in_git_dir(file)
        or ".." in Path(file).parts
        or Path(file).is_absolute()
    ):
        raise CodeEditError("cannot edit Git metadata")
    return txn.read_source(
        root, file, suffixes=(".docx",), max_bytes=MAX_INPUT, error_cls=CodeEditError, binary=True
    )


def inspect_runs(root, file):
    src = source(root, file)
    try:
        return {"file": src.rel, "base_sha256": src.sha256, "runs": editable_runs(src.raw)}
    except (ValueError, SyntaxError, RuntimeError, BadZipFile, ImportError) as exc:
        raise CodeEditError(str(exc)) from exc


def edit(root, script, *, write):
    src = source(root, script["file"])
    txn.check_base(src, script.get("base_sha256"), CodeEditError)
    ops = script.get("ops")
    if set(script).intersection(FORBIDDEN_SCRIPT_KEYS) or not isinstance(ops, list) or not ops:
        raise CodeEditError("expected structured DOCX operations")
    edits = []
    for op in ops:
        if not isinstance(op, dict) or op.get("op") != "replace_run":
            raise CodeEditError("expected replace_run")
        edits.append({k: v for k, v in op.items() if k != "op"})
    try:
        previous = editable_runs(src.raw)
        output = patch_docx(src.raw, edits)
        runs = editable_runs(output)
    except (ValueError, SyntaxError, RuntimeError, BadZipFile, ImportError) as exc:
        raise CodeEditError(str(exc)) from exc
    digest = txn.sha256_bytes(output)
    preview = "\n".join(
        f"Paragraph {e['paragraph']} run {e['run']}: {e['before']!r} → {e['after']!r}"
        for e in edits
    )
    backup = txn.write_bytes(root, src, output, error_cls=CodeEditError) if write else None
    return {
        "ok": True,
        "file": src.rel,
        "format": "docx",
        "applied": write,
        "backup": backup,
        "base_sha256": src.sha256,
        "new_sha256": digest,
        "before": {"lines": len(previous), "sha256": src.sha256},
        "after": {"lines": len(runs), "sha256": digest},
        "changes": edits,
        "ops": ops,
        "diff_view": preview,
        "graph_stale": write,
    }
