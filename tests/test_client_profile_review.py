import pytest

from ozagia.core import client_profile_review as c

FILES = {
    c.PLAN: """### Phase 7 — Jellyfin client compatibility facade
The compatibility facade advertises Jellyfin API baseline 10.10.7 in
`/System/Info/Public`; baseline only
### Phase 8 — Other""".encode(),
    c.SOURCE: b"""def build_router():
    @router.get("/System/Info/Public")
    @router.get("/emby/System/Info/Public")
    async def public_server_info() -> dict[str, Any]:
        return {
            "Version": "10.10.7",
        }
""",
    c.TEST: b"""def test_compat_login_binding_persistence_revocation_and_api_isolation():
    public_info = client.get("/System/Info/Public")
    assert public_info.status_code == 200
    assert public_info.json()["Version"] == "10.10.7"
""",
}


def test_static_evidence_never_grants_client_execution():
    record = c.extract(FILES)
    check = c.verify(FILES, record)
    assert (
        check["verified"]
        and check["tests"] == 0
        and not check["executed"]
        and check["acceptance"] is None
    )
    with pytest.raises(ValueError):
        c.verify(FILES, dict(record, executed=True))
    with pytest.raises(ValueError):
        c.verify(FILES, dict(record, test_line=1))


@pytest.mark.parametrize("path", c.PATHS)
def test_version_drift_rejected(path):
    changed = {**FILES, path: FILES[path].replace(b"10.10.7", b"10.10.8")}
    with pytest.raises(ValueError):
        c.extract(changed)
    with pytest.raises(ValueError):
        c.verify(changed, c.extract(FILES))


def test_consistent_but_unreviewed_version_rejected():
    changed = {p: data.replace(b"10.10.7", b"10.10.8") for p, data in FILES.items()}
    with pytest.raises(ValueError):
        c.verify(changed, c.extract(changed))
