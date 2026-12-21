"""Ozagia owns file access and writes. SDK providers interpret immutable bytes."""

from pathlib import Path
from ozagia.edit import txn
from ozagia.edit.code_edit import CodeEditError, FORBIDDEN_SCRIPT_KEYS
from ozagia.integrations.ozma._delta import representations as sdk


def resolve(file, fmt=None):
    from ozagia.program_graph.syntax import suffixes

    if fmt is not None:
        return sdk.resolve(file, fmt=fmt)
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


def capabilities(file, fmt=None):
    from ozagia.integrations.ozma._delta import capability_catalog
    from ozagia.program_graph.syntax import suffixes

    if resolve(file, fmt) is None and Path(file).suffix.lower() not in suffixes():
        raise CodeEditError("no SDK representation registered for this extension")
    info = capability_catalog.describe(sdk.representation_path(file, fmt), code_suffixes=suffixes())
    info["actions"].append("history")
    if Path(file).suffix.lower() in (".docx", ".md", ".markdown"):
        info["actions"].append("paragraphs")
    if info["operations"]:
        info["actions"].append("apply")
        info["constraints"]["requires"] = sorted(
            set(info["constraints"]["requires"]) | {"base_sha256", "review"}
        )
        info["effects"]["writes"] = True
    return info


def _read(root, file, fmt=None):
    provider = resolve(file, fmt)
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


def paragraphs(root, file, digest, *, previous=None):
    from . import governed
    from ozagia.integrations.ozma._delta.document_graph import graph
    from ozagia.integrations.ozma._delta.delta_edits import graph_at

    src = _read(root, file)
    if src.sha256 != digest:
        raise CodeEditError("document changed during capture")
    if previous is None:
        for row in governed.history(governed.database(root), file)["history"]:
            if row.get("observed_snapshot"):
                saved = graph_at(governed.database(root), file, row["point"], phase="observed")
                previous = saved.get("document")
                if previous and saved["base_sha256"] == digest:
                    return previous
                if previous:
                    break
    return graph(file, src.raw, previous=previous)


def inspect(root, file, action="inspect", *, resource_id=None, fmt=None, aperture=None):
    if action not in (
        "capabilities",
        "inspect",
        "graph",
        "validate",
        "observe",
        "history",
        "paragraphs",
    ):
        raise CodeEditError("unknown representation operation")
    if action == "capabilities":
        return capabilities(file, fmt)
    from . import governed
    from ozagia.integrations.ozma._delta import capability_catalog
    from ozagia.program_graph.syntax import suffixes

    file = governed.relative(file)
    prior = governed.history(governed.database(root), file, resource_id=resource_id)
    if action == "history":
        return prior

    def wrap(graph, revision, authority):
        result = capability_catalog.envelope(
            sdk.representation_path(file, fmt),
            revision,
            graph,
            authority=authority,
            resource_id=prior.get("active_id"),
            code_suffixes=suffixes(),
        )
        result["resource"]["path"] = file
        return result

    try:
        provider = resolve(file, fmt)
        if (
            provider
            and provider.aperture
            and (aperture is not None or (Path(root) / file).stat().st_size > 1024**2)
        ):
            from ozagia.core.bounded_read import open_regular

            root = Path(root).resolve()
            with open_regular(root, root / file) as source, provider.aperture(source) as view:
                if action == "validate":
                    return {"valid": True, "revision": view.revision}
                options = dict(aperture or {})
                expected = options.pop("expected", None)
                if expected is not None and expected != view.revision:
                    raise ValueError("stale aperture")
                if "nodes" not in view.sections and "graph.nodes" in view.sections:
                    options.setdefault("section", "graph.nodes")
                if view.sections:
                    options.setdefault(
                        "section",
                        next(iter(view.sections)) if "nodes" not in view.sections else "nodes",
                    )
                    page = view.page(**options)
                else:
                    page = {
                        "schema": view.cls.schema,
                        "revision": view.revision,
                        "size": view.size,
                        "sections": {},
                        "items": [],
                    }
                return {
                    "file": file,
                    "base_sha256": view.revision,
                    "format": provider.name,
                    **wrap(page, view.revision, "source"),
                    "capabilities": capabilities(file, fmt),
                }
        src = _read(root, file, fmt)
        if action == "paragraphs":
            return paragraphs(root, file, src.sha256)
        if resolve(file, fmt) is None:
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
                **wrap(doc, doc["head"], doc["authority"]),
                "drift": drift,
                "capabilities": capabilities(file),
            }
        resource = sdk.Resource(src.rel, src.raw, fmt=fmt)
        if action == "validate":
            return {"valid": resource.validate(), "revision": src.sha256}
        return {
            "file": src.rel,
            "base_sha256": src.sha256,
            **wrap(resource.graph(), resource.revision, "source"),
            "format": resource.provider.name,
            "capabilities": capabilities(file, fmt),
        }
    except Exception as exc:
        raise CodeEditError(str(exc)) from exc


def edit(root, script, *, write):
    if write and txn.reviewed.get() is None:
        from .dispatch import apply_edit_script

        return apply_edit_script(root, script, write=True)
    for key in FORBIDDEN_SCRIPT_KEYS:
        if key in script:
            raise CodeEditError(f"raw {key!r} is forbidden")
    fmt = script.get("representation")
    provider = resolve(script["file"], fmt)
    if provider and provider.aperture:
        from ozagia.core.bounded_read import open_regular
        import tempfile

        file = script["file"]
        root = Path(root).resolve()
        with (
            open_regular(root, root / file) as source,
            provider.aperture(source) as view,
            tempfile.TemporaryFile() as output,
        ):
            report = view.render(
                script.get("ops"), output, expected=script.get("base_sha256", view.revision)
            )
            digest = report["new_sha256"]
            backup = (
                txn.write_stream(root, file, source, output, view.revision, digest, CodeEditError)
                if write
                else None
            )
            return {
                **report,
                "ok": True,
                "file": file,
                "format": provider.name,
                "applied": write,
                "ops": script["ops"],
                "before": {"sha256": view.revision, "bytes": view.size},
                "after": {"sha256": digest, "bytes": report["size"]},
                "graph_stale": write,
                "backup": backup,
            }
    src = _read(root, script["file"], fmt)
    txn.check_base(src, script.get("base_sha256"), CodeEditError)
    try:
        resource = sdk.Resource(src.rel, src.raw, fmt=fmt)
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
    return result
