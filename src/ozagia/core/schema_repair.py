"""Restore historical display schema names in a private OpenAPI projection only."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path

from ozagia.core import openapi_repair as export
from ozagia.core.migration_delivery import original
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.work_generation import digest

KIND = "display-schema-projection-v1"
CHECK = "display-schema-review-v1"
MOBILE = "21a729c248ba8d9f8fcfe400bd47d25c257d6517b828ebcbe8cb92fa67c7f4c5"
PRODUCT = "c8b6edc8e0169921b2d66635a3ecf7a65fbd85537a992fc7501dea424058ae75"
ROUTE = "/api/v1/apps/{app_id}/remote-display-ir/bindings"
REF = "#/components/schemas/"
DESCRIPTIONS = {
    "CodecConfig": "Configuration for a video codec.",
    "TriggerPattern": "A pattern to watch for in OCR output.",
}
NAMES = ("PresentationBinding", "WindowRef")


def require(ok):
    if not ok:
        raise ValueError("unbound display schema projection")


def parse(raw):
    return json.loads(raw, object_pairs_hook=_unique)


def project(doc):
    schemas = doc["components"]["schemas"]
    put = doc["paths"][ROUTE]["put"]
    binding, window = NAMES
    require(schemas[binding]["properties"]["window"] == {"$ref": REF + window})
    for suffix, body in [("-Input", put["requestBody"]), ("-Output", put["responses"]["200"])]:
        target = body["content"]["application/json"]["schema"]
        require(target == {"$ref": REF + binding})
        for name in NAMES:
            require(name + suffix not in schemas)
            schemas[name + suffix] = deepcopy(schemas[name])
        schemas[binding + suffix]["properties"]["window"]["$ref"] = REF + window + suffix
        target["$ref"] = REF + binding + suffix
    for name in NAMES:
        del schemas[name]
    return doc


def compare(old, candidate):
    # Construct the expected document from the recorded side, independently of project().
    for name, description in DESCRIPTIONS.items():
        row = old["components"]["schemas"][name]
        require("description" not in row)
        row["description"] = description
    require(digest(old) == digest(candidate))


def attempt(state, parent, key):
    raw = _read(state / ("openapi-" + parent), "2.json")
    require(sha256(raw).hexdigest() == export.AFTER)
    data = (
        json.dumps(project(parse(raw)), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode()
    require(sha256(data).hexdigest() == PRODUCT)
    name = "display-" + key + ".json"
    with os.fdopen(os.open(state / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    fd = os.open(state, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return proposal(key)


def proposal(key):
    return dict(
        source=export.AFTER,
        product=PRODUCT,
        file="display-" + key + ".json",
        attempts=1,
        **export.prior.LIMITS,
    )


def verify(root, state, key, result):
    require(digest(result) == digest(proposal(key)))

    def blob(name):
        return original(root, "cat-file", "blob", export.prior.inventory_review.PIN + ":" + name)

    mobile = blob("mobile/src/api/generated.ts")
    old = blob(export.prior.OPENAPI)
    data = _read(state, result["file"])
    require(
        sha256(mobile).hexdigest() == MOBILE
        and sha256(old).hexdigest() == export.prior.SCHEMA
        and sha256(data).hexdigest() == PRODUCT
        and not (state / result["file"]).stat().st_mode & 0o077
    )
    compare(parse(old), parse(data))
    lines = mobile.decode().splitlines()
    references = {}
    for name in NAMES:
        for suffix in ("-Input", "-Output"):
            token = '"' + name + suffix + '"'
            locations = [i for i, line in enumerate(lines, 1) if token in line]
            declarations = [i for i in locations if lines[i - 1].strip() == token + ": {"]
            uses = [i for i in locations if 'components["schemas"][' + token + "]" in lines[i - 1]]
            require(len(locations) == 2 and len(declarations) == len(uses) == 1)
            references[name + suffix] = dict(declaration=declarations[0], use=uses[0])
    return dict(
        status="consumer_review_required",
        mobile_sha256=MOBILE,
        mobile_lines=references,
        descriptions=sorted(DESCRIPTIONS),
        product=PRODUCT,
        inventory_accepted=False,
        scope="private schema projection; mobile source inspection only",
        **export.prior.LIMITS,
    )


def scope():
    return [export.AFTER, export.prior.SCHEMA, MOBILE, PRODUCT, digest(Path(__file__).read_text())]


def register(work, stages, member):
    if work.snapshot not in export.prior.DELIVERY_SNAPSHOTS or "openapi_repair" not in stages:
        return
    parent = stages["openapi_repair"]
    key = work.add(
        "ozma-controller",
        KIND,
        scope(),
        lambda: attempt(work.state, parent["proposal"], key),
        parents=[parent["verification"]],
        heavy=True,
    )
    if key not in work.results:
        return
    check = work.add(
        "ozma-controller",
        CHECK,
        scope(),
        lambda: verify(Path(member["root"]), work.state, key, work.results[key]),
        parents=[key],
        heavy=True,
    )
    if check in work.results:
        stages["schema_repair"] = dict(proposal=key, verification=check, **work.results[check])


def audit(state, graph, impl, queue, read):
    link = queue.get("schema_repair")
    if graph["snapshot_digest"] not in export.prior.DELIVERY_SNAPSHOTS:
        require(link is None)
        return
    require(isinstance(link, dict) and digest(link) == digest(impl.get("schema_repair")))
    parent = queue["openapi_repair"]["verification"]
    a, b = link["proposal"], link["verification"]
    row, check = read(a, KIND), read(b, CHECK)
    require(
        row["scope"]["parents"] == {parent: read(parent, export.CHECK)["digest"]}
        and check["scope"]["parents"] == {a: row["digest"]}
        and all(
            r["scope"]["project"] == "ozma-controller" and r["scope"]["inputs"] == digest(scope())
            for r in (row, check)
        )
    )
    (member,) = [m for m in graph["members"] if m["id"] == "ozma-controller"]
    verified = verify(Path(member["root"]), state, a, row["result"])
    require(
        check["digest"] == digest(verified)
        and digest(link) == digest(dict(proposal=a, verification=b, **verified))
    )
