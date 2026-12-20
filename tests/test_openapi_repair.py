from copy import deepcopy
import pytest

from ozagia.core import openapi_repair as m


def test_openapi_package_alias(tmp_path, monkeypatch):
    packages = tmp_path / 'packages'
    packages.mkdir()
    alias = tmp_path / 'alias'
    alias.symlink_to(packages)
    item = packages / 'module.py'
    item.write_bytes(b'pass')
    monkeypatch.setattr(m, 'PACKAGES', [item.name])
    monkeypatch.setattr(m, 'PACKAGE_ROOT', m.sha256(str(packages).encode()).hexdigest())
    rows = [(item.name, m.sha256(b'pass').hexdigest())]
    monkeypatch.setattr(m, 'DEPS', m.sha256(m.json.dumps(rows).encode()).hexdigest())
    m.dependencies(alias, tmp_path / 'copy')
    assert (tmp_path / 'copy/module.py').read_bytes() == b'pass'
    item.unlink()
    item.symlink_to(tmp_path / 'copy/module.py')
    with pytest.raises(ValueError):
        m.dependencies(alias, tmp_path / 'forbidden')
    alias.unlink()
    alias.symlink_to(tmp_path / 'copy')
    with pytest.raises(ValueError):
        m.dependencies(alias, tmp_path / 'forbidden')
    assert not (tmp_path / 'forbidden').exists()


@pytest.mark.parametrize(
    "fault", ["valid", "extra", "schema", "method", "duplicate", "unchanged", "id"]
)
def test_openapi_repair_scope(fault):
    def doc(seed):
        paths = {
            p: {method: dict(operationId=f"{i}_{seed}_{method}") for method in m.METHODS}
            for i, p in enumerate(m.PATHS)
        }
        paths["/other"] = {"get": dict(operationId="other")}
        return dict(paths=paths, components={})

    old, first, second = map(doc, ["delete", "get", "post"])
    candidate = deepcopy(old)
    if fault == "extra":
        candidate["paths"]["/other"]["get"]["operationId"] = "changed"
    elif fault == "schema":
        candidate["components"]["new"] = True
    elif fault == "method":
        second["paths"][m.PATHS[0]]["head"] = {}
    elif fault == "duplicate":
        for x in (old, first, second, candidate):
            x["paths"]["/other"]["get"]["operationId"] = "0_delete_get"
    elif fault == "unchanged":
        first = deepcopy(old)
    elif fault == "id":
        candidate["paths"][m.PATHS[1]]["post"]["operationId"] = "unrelated"
    if fault == "valid":
        result = m.compare(old, first, second, candidate)
        assert result["unique_ids"] == 9 and result["repaired_ids"] == 8
    else:
        with pytest.raises(ValueError):
            m.compare(old, first, second, candidate)
