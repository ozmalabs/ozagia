from copy import deepcopy
import pytest
from ozagia.core import schema_repair as m


@pytest.mark.parametrize(
    "fault", ["valid", "collision", "request", "window", "swap", "description", "extra", "type"]
)
def test_display_projection(fault):
    def ref(name):
        return {"$ref": m.REF + name}

    def body(name):
        return {"content": {"application/json": {"schema": ref(name)}}}

    def doc(schemas, left, right):
        return dict(
            paths={m.ROUTE: dict(put=dict(requestBody=body(left), responses={"200": body(right)}))},
            components=dict(schemas=schemas),
        )

    schemas = {k: dict(description=v) for k, v in m.DESCRIPTIONS.items()}
    schemas.update(
        PresentationBinding=dict(properties=dict(window=ref("WindowRef"))),
        WindowRef={"additionalProperties": False},
    )
    expected = {k: {} for k in m.DESCRIPTIONS}
    for suffix in ("-Input", "-Output"):
        expected["WindowRef" + suffix] = {"additionalProperties": False}
        expected["PresentationBinding" + suffix] = dict(
            properties=dict(window=ref("WindowRef" + suffix))
        )
    old = doc(expected, "PresentationBinding-Input", "PresentationBinding-Output")
    fresh = doc(schemas, "PresentationBinding", "PresentationBinding")
    if fault == "collision":
        schemas["WindowRef-Input"] = {}
    if fault == "request":
        fresh["paths"][m.ROUTE]["put"]["requestBody"] = body("other")
    if fault == "window":
        schemas["PresentationBinding"]["properties"]["window"] = ref("other")
    if fault == "description":
        schemas["CodecConfig"]["description"] = "unexpected"
    if fault == "extra":
        fresh["paths"]["/other"] = {}
    if fault == "type":
        schemas["WindowRef"]["additionalProperties"] = 0
    if fault == "valid":
        m.compare(deepcopy(old), m.project(fresh))
        return
    with pytest.raises(ValueError):
        candidate = m.project(fresh)
        if fault == "swap":
            candidate["paths"][m.ROUTE]["put"]["requestBody"] = body("PresentationBinding-Output")
        m.compare(old, candidate)
