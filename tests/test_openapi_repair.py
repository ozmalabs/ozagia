from copy import deepcopy
import pytest

from ozagia.core import openapi_repair as m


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
