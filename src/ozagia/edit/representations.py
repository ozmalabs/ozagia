"""Ozagia owns file access and writes. SDK providers interpret immutable bytes."""

from pathlib import Path
from ozagia.edit import txn
from ozagia.edit.code_edit import CodeEditError, FORBIDDEN_SCRIPT_KEYS
from ozagia.integrations.ozma._delta import representations as sdk


def resolve(file):
    from ozagia.program_graph.syntax import suffixes

    suffix = Path(file).suffix.lower()
    if (
        suffix
        in {".json", ".yaml", ".yml", ".tf", ".tofu", ".hcl", ".toml", ".cfg", ".ini", ".ozgraph"}
        or suffix in suffixes()
    ):
        return None
    try:
        return sdk.resolve(file)
    except Exception as exc:
        raise CodeEditError(f"Invalid representation registration: {exc}") from exc


def capabilities(file):
    provider = resolve(file)
    if provider is None:
        from ozagia.program_graph.syntax import suffixes

        if Path(file).suffix.lower() in suffixes():
            token = {"id": "node id", "before": "string", "after": "string"}
            return {
                "format": "code-graph",
                "actions": [
                    "inspect",
                    "graph",
                    "validate",
                    "observe",
                    "history",
                    "preview",
                    "apply",
                ],
                "operations": {"rename": token, "integer": token},
                "requires": "graph_head and compatible parsed token kinds",
            }
        raise CodeEditError("no SDK representation registered for this extension")
    info = provider.capabilities()
    info["actions"].append("history")
    if provider.operations:
        info["actions"].append("apply")
    return info


def _read(root, file):
    provider = resolve(file)
    if (
        file != file.strip()
        or txn.in_git_dir(file)
        or ".." in Path(file).parts
        or Path(file).is_absolute()
    ):
        raise CodeEditError("expected a registered repository-relative document")
    if provider is None:
        capabilities(file)
    return txn.read_source(
        root,
        file,
        suffixes=(Path(file).suffix.lower(),),
        max_bytes=provider.limit if provider else 2 * 1024**2,
        error_cls=CodeEditError,
        binary=True,
    )


def inspect(root, file, action="inspect"):
    if action not in ("capabilities", "inspect", "graph", "validate", "observe", "history"):
        raise CodeEditError("unknown representation operation")
    if action == "capabilities":
        return capabilities(file)
    src = _read(root, file)
    if action == "history":
        import sqlite3
        import json
        from contextlib import closing
        from ozagia.config import state_path

        path = state_path(root, "edits", "ozmadelta.sqlite3")
        rows = []
        if path.is_file() and not path.is_symlink():
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                for point, ref in db.execute(
                    "SELECT point,ref FROM delta_ledger WHERE scope='ozagia:edits' AND kind='ozagia-edit/1' AND json_extract(ref,'$.path')=? ORDER BY seq DESC LIMIT 100",
                    (src.rel,),
                ):
                    item = json.loads(ref)
                    rows.append(
                        {
                            "point": point,
                            "before": item["before"],
                            "after": item["after"],
                            **{
                                k: item[k]
                                for k in ("observed_sha256", "verified", "graph_head")
                                if k in item
                            },
                        }
                    )
        return {"file": src.rel, "history": rows}
    try:
        if resolve(file) is None:
            from ozagia.program_graph.native import document
            from ozagia.program_graph._sdk import current, project

            doc = document(Path(root).resolve(), src.rel, src.raw)
            tree = current(doc)
            drift = project(tree) != src.raw
            if action == "validate":
                return {
                    "valid": not drift,
                    "revision": doc["head"],
                    "parser_status": tree["parser_status"],
                }
            return {
                "file": src.rel,
                "base_sha256": src.sha256,
                "revision": doc["head"],
                "graph": doc,
                "drift": drift,
                "capabilities": capabilities(file),
            }
        resource = sdk.Resource(src.rel, src.raw)
        if action == "validate":
            return {"valid": resource.validate(), "revision": src.sha256}
        return {
            "file": src.rel,
            "base_sha256": src.sha256,
            **resource.observe(),
            "capabilities": capabilities(file),
        }
    except Exception as exc:
        raise CodeEditError(str(exc)) from exc


def edit(root, script, *, write):
    for key in FORBIDDEN_SCRIPT_KEYS:
        if key in script:
            raise CodeEditError(f"raw {key!r} is forbidden")
    src = _read(root, script["file"])
    txn.check_base(src, script.get("base_sha256"), CodeEditError)
    try:
        resource = sdk.Resource(src.rel, src.raw)
        data, report = resource.preview(script.get("ops"), expected=src.sha256)
    except Exception as exc:
        raise CodeEditError(str(exc)) from exc
    before = report.pop("before_graph")
    after = report.pop("after_graph")

    def count(graph):
        if type(graph.get("lines")) is int:
            return graph["lines"]
        return len(graph["runs"]) if type(graph.get("runs")) is list else 0

    result = {
        "ok": True,
        "file": src.rel,
        "format": resource.provider.name,
        "applied": write,
        "ops": script["ops"],
        "before": {"lines": count(before), "sha256": src.sha256},
        "after": {"lines": count(after), "sha256": report["new_sha256"]},
        "graph_stale": write,
        **report,
    }
    if resource.provider is sdk.MARKDOWN:
        from ozagia.edit.lossless import LosslessText

        text = src.raw.decode("utf-8-sig")
        result["diff_view"] = report["diff_view"].replace(
            "--- before\n+++ after\n", f"--- a/{src.rel}\n+++ b/{src.rel}\n", 1
        )
        result.update(
            diff_note="A unified diff is a rendered view. The operation list is canonical.",
            newline=before["newline"],
            bom=before["bom"],
            lossless={
                "line_leaves": True,
                "roundtrip": LosslessText.from_lines(text).render() == text,
            },
        )
    result["backup"] = txn.write_bytes(root, src, data, error_cls=CodeEditError) if write else None
    if write:
        try:
            result["observed_sha256"] = _read(root, src.rel).sha256
            result["verified"] = result["observed_sha256"] == report["new_sha256"]
        except (OSError, CodeEditError) as exc:
            result.update(verified=False, observation_error=str(exc))
        result["ok"] = result["verified"]
    return result
