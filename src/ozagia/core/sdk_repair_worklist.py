"""Offline SDK discovery incident: bounded preview, separate test evidence and readback."""

from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from ozagia.core import sdk_discovery_repair as repair, supervised
from ozagia.core.work_generation import digest

TESTS = sorted(
    [
        "test_filter_sort_and_original_index_edit",
        "test_read_only_and_stale_control_rejection",
        "test_native_root_filter_and_header_sort[gtk4]",
        "test_native_root_filter_and_header_sort[qt5]",
    ]
)


def register(
    work,
    root,
    diagnostic,
    *,
    diagnostic_pin,
    base,
    reproduce,
    verify,
    verifier_pin,
    integration,
    readback,
    stopped,
):
    """Register ready stages only. Inputs and callbacks belong to the reviewing host."""
    incident = deepcopy(diagnostic)
    require = repair.require
    require(work.require_journal is True)

    def check():
        state = work.state.lstat()
        folder = work.folder.lstat()
        require(
            stat.S_ISDIR(state.st_mode)
            and state.st_uid == os.geteuid() == folder.st_uid
            and state.st_mode & 0o077 == 0
            and stat.S_ISDIR(folder.st_mode)
            and folder.st_mode & 0o022 == 0
        )
        require(
            stopped() is False
            and digest(diagnostic) == diagnostic_pin == digest(incident)
            and incident["snapshot"] == work.snapshot
            and incident["verified"] is False
            and incident["dispatch_authorized"] is False
            and incident["repair_authorized"] is False
        )
        supervised.source(root, repair.PATH, base)

    check()
    require(
        re.fullmatch("[a-f0-9]{64}", verifier_pin) and re.fullmatch("[a-f0-9]{40}", integration)
    )
    packet = dict(
        snapshot=work.snapshot,
        revision=incident["revision"],
        task=dict(id="ozma-sdk:ci:test_program_table"),
        dispatch_authorized=False,
    )
    inputs = [
        diagnostic_pin,
        base,
        verifier_pin,
        *(sha256(Path(m.__file__).read_bytes()).hexdigest() for m in (repair, supervised)),
        sha256(Path(__file__).read_bytes()).hexdigest(),
    ]

    def propose():
        check()

        def guarded(data):
            check()
            return reproduce(data)

        report, text = repair.preview(
            root, packet, incident, base=base, diagnostic_pin=diagnostic_pin, reproduce=guarded
        )
        check()
        require(report["status"] == "review_required" and text is not None)
        return dict(report=report, text=text)

    proposal = work.add("ozma-sdk", "sdk-discovery-preview-v1", inputs, propose, heavy=True)
    keys = [proposal]
    if proposal not in work.results:
        return keys
    result = work.results[proposal]
    raw = result["text"].encode()
    product = sha256(raw).hexdigest()
    expected = digest(
        dict(verifier=verifier_pin, product=product, passed=TESTS, failed=[], skipped=[])
    )
    require(
        result["report"]["attempts"] == [dict(strategy="scope-qt-skip", sha256=product, failed=[])]
        and result["report"]["diagnostic"] == diagnostic_pin
        and result["report"]["base"] == base
    )

    def validate():
        check()
        proof = verify(raw)
        check()
        require(digest(proof) == expected)
        return deepcopy(proof)

    verification = work.add(
        "ozma-sdk",
        "sdk-discovery-native-check-v1",
        inputs,
        validate,
        heavy=True,
        parents=[proposal],
    )
    keys.append(verification)
    if verification not in work.results:
        return keys
    require(digest(work.results[verification]) == expected)

    def reconcile():
        check()
        actual = readback(integration, repair.PATH)
        require(type(actual) is bytes and actual == raw)
        check()
        return dict(
            revision=integration,
            path=repair.PATH,
            product=product,
            scope="one SDK test file only",
            approval=None,
            acceptance=None,
            dispatch_authorized=False,
            live_handover=False,
        )

    keys.append(
        work.add(
            "ozma-sdk",
            "sdk-discovery-readback-v1",
            [*inputs, integration],
            reconcile,
            parents=[proposal, verification],
        )
    )
    return keys
