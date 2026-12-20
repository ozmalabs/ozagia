"""Compare a reviewed SDK successor with C2 without advancing any portfolio pin."""

from hashlib import sha256
import io
import json
from pathlib import Path
import tarfile
import tempfile

from ozagia.core import migration_delivery as delivery
from ozagia.core.offline_suite import run_suite
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.work_generation import digest

TASK = "ozma-sdk-coherence:sdk-coherence-01:C2"
KIND = "sdk-c2-drift-v1"
NEW = "a318c2fca89ed811f54547bca4f14830bfbe0b44"
ARCHIVES = {
    delivery.BASE: "60ac45c9525c9195b7777814a531a3e405ae68f6e5abcccb521ca10a9ba2b614",
    NEW: "20d4f454e18cd73566c2f958226206b3191c79396e18e5de953fb12b8184ab92",
}
SUITE = "d7ea82d7fbb63328473497370ac8c3e48d034472329b977b8ac60e13b4f891a5"
FAILURE = "test_application_interaction.ApplicationInteraction.test_all_native_service_revisions_resolve_offline"
ADDED = "9881676a318e06da8df55c8f8a2985dcfb7879147543c106dba551980b2a37fb"
NAMES = ("conformance", "spec", "tools", "python")


def require(ok):
    if not ok:
        raise ValueError("unbound SDK C2 comparison")


def contracts(folder):
    result = {}
    for path in (folder / "spec/contracts").glob("*.json"):
        raw = path.read_bytes()
        row = json.loads(raw, object_pairs_hook=_unique)
        if row.get("schema") == "org.ozma.service-contract/1":
            key = row["id"] + "/" + row["revision"]
            require(key not in result)
            result[key] = sha256(raw).hexdigest()
    return result


def validate(result):
    base = result["before"]
    require(
        digest(base) == SUITE == digest(result["after"])
        and digest(result["old_spec"]) == digest(dict(base, failures=1, failed_tests=[FAILURE]))
        and len(result["previous"]) == 7
        and "code-graph/draft-1" not in result["previous"]
        and result["current"] == {**result["previous"], "code-graph/draft-1": ADDED}
    )


def project(root, tmp):
    require(
        delivery.original(root, "show", "-s", "--format=%P", NEW).decode().strip()
        == delivery.COMMIT
    )
    for rev, pin in ARCHIVES.items():
        raw = delivery.original(root, "archive", rev, "--", *NAMES)
        require(sha256(raw).hexdigest() == pin)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            require(all(m.isfile() or m.isdir() for m in archive))
            archive.extractall(tmp / rev, filter="data")
    return contracts(tmp / delivery.BASE), contracts(tmp / NEW)


def compare(root, state, packages):
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        previous, current = project(root, tmp)

        def run(rev, spec):
            mounts = {name: tmp / rev / name for name in NAMES}
            mounts.update(spec=tmp / spec / "spec", packages=packages)
            return run_suite(
                mounts,
                ["test_application_interaction", "test_scalar_projection_acceptance"],
                ["test_native_gio_activation"],
                tmp,
            )

        result = dict(
            previous=previous,
            current=current,
            before=run(delivery.BASE, delivery.BASE),
            after=run(NEW, NEW),
            old_spec=run(NEW, delivery.BASE),
        )
        validate(result)
        return result


def summary(key):
    return dict(
        record=key,
        baseline=delivery.BASE,
        successor=NEW,
        added="code-graph/draft-1",
        unchanged_contracts=7,
        tests=16,
        excluded=["test_native_gio_activation"],
        old_spec_failure=FAILURE,
        scope="offline C2 only",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def scope(entry):
    return [ARCHIVES, entry["suite_evidence"], digest(Path(__file__).read_text())]


def register(work, stages, member, packages):
    if work.snapshot != delivery.V76 or "migration_delivery" not in stages:
        return
    entry = stages["requirements"][TASK]
    if "suite_evidence" not in entry:
        return
    key = work.add(
        "ozma-sdk-coherence",
        KIND,
        scope(entry),
        lambda: compare(Path(member["root"]), work.state, packages),
        heavy=True,
        parents=[entry["check"], stages["migration_delivery"]["record"]],
    )
    if key in work.results:
        validate(work.results[key])
        stages["sdk_drift"] = summary(key)


def audit(state, graph, impl, queue, read):
    link = queue.get("sdk_drift")
    if graph["snapshot_digest"] != delivery.V76:
        require(link is None)
        return
    require(isinstance(link, dict) and digest(link) == digest(impl.get("sdk_drift")))
    key = link["record"]
    entry = impl["requirements"][TASK]
    a, b = entry["check"], queue["migration_delivery"]["record"]
    row = read(key, KIND)
    require(
        row["scope"]["parents"]
        == {a: read(a, "requirement-check-v1")["digest"], b: read(b, delivery.KIND)["digest"]}
        and row["scope"]["inputs"] == digest(scope(entry))
        and digest(link) == digest(summary(key))
    )
    result = row["result"]
    validate(result)
    ref = entry["suite_evidence"]
    raw = _read(state, ref["record"])
    require(
        sha256(raw).hexdigest() == ref["sha256"]
        and digest(json.loads(raw, object_pairs_hook=_unique)["evidence"]["result"]) == SUITE
    )
    (member,) = [m for m in graph["members"] if m["id"] == "ozma-sdk-coherence"]
    root = Path(member["root"])
    for rev, items in [(delivery.BASE, result["previous"]), (NEW, result["current"])]:
        names = delivery.original(
            root, "ls-tree", "--name-only", "-z", rev + ":spec/contracts"
        ).split(b"\0")
        found = {}
        for name in names:
            if name.endswith(b".json"):
                blob = delivery.original(
                    root, "cat-file", "blob", rev + ":spec/contracts/" + name.decode()
                )
                doc = json.loads(blob, object_pairs_hook=_unique)
                if doc.get("schema") == "org.ozma.service-contract/1":
                    identity = doc["id"] + "/" + doc["revision"]
                    require(identity not in found)
                    found[identity] = sha256(blob).hexdigest()
        require(found == items)
