import pytest

from ozagia.core import media_impact as m


@pytest.mark.parametrize(
    "fault",
    [
        "valid",
        "converter",
        "method",
        "duplicate",
        "receiver",
        "handler",
        "file",
        "dynamic",
        "extra",
    ],
)
def test_media_declarations(fault):
    path = "/hls/{id}/{asset_path:path}"
    source = """raise RuntimeError("must not import")
@app.api_route("/content",methods=["GET","HEAD"])
async def content(): pass
@app.get("/hls/{id}/{asset_path:path}")
async def serve(): pass
"""
    manifest = dict(
        routes=[dict(path="/content", methods=["GET", "HEAD"]), dict(path=path, methods=["GET"])]
    )
    data = dict(
        media_owned_paths=[
            dict(
                path="/content",
                methods=["get", "head"],
                location="controller/api.py:1",
                handler="content",
            ),
            dict(
                path="/hls/{id}/{asset_path}",
                methods=["get"],
                location="controller/api.py:2",
                handler="serve",
            ),
        ],
        jellyfin_compat_handlers_missing_from_both_openapi_specs=[],
    )
    if fault == "converter":
        source = source.replace(":path", "")
    elif fault == "method":
        source = source.replace("HEAD", "POST")
    elif fault == "duplicate":
        source += source
    elif fault == "receiver":
        source = source.replace("app.get", "other.get")
    elif fault == "handler":
        source = source.replace("serve", "wrong")
    elif fault == "file":
        data["media_owned_paths"][1]["location"] = "other.py:2"
    elif fault == "dynamic":
        source = source.replace('["GET","HEAD"]', "methods()")
    elif fault == "extra":
        source = source.replace('"HEAD"', '"HEAD","POST"')
    args = manifest, data, {"controller/api.py": source}
    if fault == "valid":
        result = m.declarations(*args)
        assert result["operations"] == 3 and result["converters"] == [
            dict(
                inventory="/hls/{id}/{asset_path}",
                manifest=path,
                method="GET",
                source="controller/api.py",
                line=4,
                handler="serve",
            )
        ]
    else:
        with pytest.raises(ValueError):
            m.declarations(*args)


@pytest.mark.parametrize(
    "fault", ["path", "method", "duplicate", "id", "history", "count", "signoff"]
)
def test_media_impact_inventory(fault):
    pin = "a" * 64
    signoff = "A3 controller inventory SHA-256\n `" + ("b" * 64) + "`\n- [ ] pending\n"
    history = dict(A3=dict(digest=pin), reconstructed=False)
    data = dict(
        media_owned_paths=[dict(path="/a", methods=["get"])],
        media_owned_path_count=1,
        jellyfin_compat_handlers_missing_from_both_openapi_specs=[dict(path="/b", method="post")],
        jellyfin_compat_missing_handler_count=1,
        a3_controller_inventory_sha256=pin,
    )
    routes = [dict(path="/a", methods=["GET"], id="a"), dict(path="/b", methods=["POST"], id="b")]
    signoff += "  dropped `org.ozma.controller.video-streams` from requires\n"
    manifest = dict(routes=routes, requires=[dict(contract="org.ozma.controller.video-streams")])
    if fault == "path":
        routes[0]["path"] = "/a/{asset_path:path}"
    elif fault == "method":
        routes[0]["methods"] = ["HEAD"]
    elif fault == "duplicate":
        routes[0]["methods"].append("GET")
    elif fault == "id":
        routes[0]["id"] = "b"
    elif fault == "history":
        history["reconstructed"] = True
    elif fault == "count":
        data["media_owned_path_count"] = 0
    else:
        signoff += signoff
    if fault in ("path", "method"):
        report = m.compare(manifest, data, signoff, history)
        assert report["video_streams_conflict"] and report["video_streams_removal_claim_lines"] == [
            4
        ]
        assert (
            report["exact_matches"] == 1
            and report["inventory_operations"] == report["manifest_operations"] == 2
        )
        assert report["inventory_only"] == [dict(path="/a", method="GET")]
        assert not report["provenance_matches"] and report["unchecked_lines"] == [3]
    else:
        with pytest.raises(ValueError):
            m.compare(manifest, data, signoff, history)


def test_media_impact_cannot_promote_advisory_link():
    link = {"from": m.SOURCE, "to": m.TARGET, "kind": "depends_on", "state": "unresolved"}
    with pytest.raises(ValueError):
        m.inspect(dict(edges=[link]), {}, {})
    with pytest.raises(ValueError):
        m.audit(dict(snapshot_digest="other"), {}, dict(media_impact={}), None)
