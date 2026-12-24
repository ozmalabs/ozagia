"""Optional offline OS lease verification after SDK role checks."""

import io
import os
from pathlib import Path
import re
import tarfile
import tempfile

from ozagia.core import os_lease_review as leases
from ozagia.core.work_generation import digest
from .local_authority import require

ARCHIVES = {
    "68034c111e5843742560b9117e94358696d63408": "3a1fa629d2c8238f3171d6f35166eadb7d27cbd2e8ea836f959e9593bc5206cd",
    "0d879871937b4de7c5b9df5a6954941da327e02b": "20e2014468fbfe6e2fdce872e2d74c30d1990e8548b7669b35b1504c47ca3429",
    "1da5b9ded9f70c75550bde097b1197d097ee3444": "45742d94209784e16d2096a6a6e391b79c6725a2ec55d8a266e1327cfb2df12d",
    "110e4f1b938ee2f9d9baaf0c1a6a77eeec9fef0f": "622cd31beccc9caee415a9ee9020e5ec362498e9c8f9ea8130f19f853ed8244e",
    "abce6d2217cf005fbf791e352fbb00de29210483": "c3a2cda145e4fd21fd68a3d4379a43bd0b42521aa3abdf8948a1577acd26dc48",
}
TESTS = [
    *leases.TESTS,
    "local_lease_coordinator::tests::successful_native_style_drain_persists_sampled_reclamation_without_extra_capacity",
    "local_lease_coordinator::tests::native_process_adapter_rejects_best_effort_mode_before_start",
]


HANDOFF_REVISION = '68034c111e5843742560b9117e94358696d63408'
HANDOFF_TESTS = [
    'capability_lease_handoff::tests::handoff_crash_cuts_never_grant_before_fence_and_drain',
    'capability_lease_handoff::tests::sdk_epoch_and_resource_fencing_epoch_are_independent',
    'capability_lease_handoff::tests::recovery_requires_both_dispatch_and_resource_lease_journals',
    'resource_graph_lease::tests::renewal_receipts_must_bind_an_existing_lease_and_valid_cas_epoch',
]

def failure_summary(proc, *, handoff=False):
    """Keep counts and reviewed test names only. Cargo output can include local paths."""
    text = proc.stdout.decode(errors='replace')
    expected = set(TESTS + HANDOFF_TESTS if handoff else TESTS)
    names = re.findall(r'^test (\S+) \.\.\. ok$', text, re.M)
    failed = set(re.findall(r'^test (\S+) \.\.\. FAILED$', text, re.M))
    return dict(exit_code=proc.returncode, output_sha256=leases.sha256(proc.stdout).hexdigest(),
                passed_count=len(names), missing=sorted(expected.difference(names)),
                failed=sorted(expected.intersection(failed)), unexpected_count=len(set(names) - expected),
                duplicates=len(names) - len(set(names)))


def completed(proc, *, handoff=False):
    text = proc.stdout.decode()
    expected = TESTS + HANDOFF_TESTS if handoff else TESTS
    count, filtered = (18, 822) if handoff else (14, 826)
    names = re.findall(r"^test (\S+) \.\.\. ok$", text, re.M)
    require(
        proc.returncode == 0
        and sorted(names) == sorted(expected)
        and re.findall(r"^running (\d+) tests?$", text, re.M) == [str(count)]
        and re.findall(r"^test result: (.*?); finished in ", text, re.M)
        == [f"ok. {count} passed; 0 failed; 0 ignored; 0 measured; {filtered} filtered out"]
    )
    return sorted(names)


def follow(work, parent, revision, current, checkout, *, expected=None):
    root = Path(checkout).resolve(strict=True)
    git = leases.delivery.original

    def head():
        return git(root, "rev-parse", "--verify", "HEAD").decode().strip()

    tip = head()
    require(expected is None or tip == expected)

    def guard():
        require(
            not any(
                os.path.lexists(d / n) for d in (root, root / ".ozagia") for n in ("STOP", "PAUSE")
            )
            and head() == tip
            and current() == revision
        )

    if tip not in ARCHIVES:
        return dict(status="held", revision=tip, reason="unreviewed OS revision")

    def run():
        guard()
        raw = git(root, "archive", tip, "--", *leases.PATHS)
        require(leases.sha256(raw).hexdigest() == ARCHIVES[tip])
        with tempfile.TemporaryDirectory(dir=work.state) as scratch:
            tmp = Path(scratch)
            with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                require(all(m.isfile() or m.isdir() for m in archive))
                archive.extractall(tmp / "src", filter="data")
            guard()
            handoff = tip == HANDOFF_REVISION
            if handoff:
                proc = leases.execute(tmp, selectors=TESTS + HANDOFF_TESTS, scratch_cwd=True)
            else:
                proc = leases.execute(tmp, selectors=TESTS)
            guard()
            try:
                passed = completed(proc, handoff=True) if handoff else completed(proc)
            except (PermissionError, UnicodeDecodeError):
                diagnostic = failure_summary(proc, handoff=handoff)
                guard()
                return dict(status='held', reason='OS test inventory incomplete', revision=tip,
                            sdk_revision=revision, archive=ARCHIVES[tip], diagnostic=diagnostic,
                            host_lease=None, acceptance=None, dispatch_authorized=False, live_handover=False)
        guard()
        return dict(
            status="passed",
            revision=tip,
            sdk_revision=revision,
            archive=ARCHIVES[tip],
            tests=passed,
            host_lease=None,
            acceptance=None,
            dispatch_authorized=False,
            live_handover=False,
        )

    guard()
    inputs = [
        str(root),
        tip,
        ARCHIVES[tip],
        digest(Path(__file__).read_text()),
        digest(Path(leases.__file__).read_text()),
    ]

    def select_job(values):
        return work.add("ozmaos", "sdk-os-lease-check", values, run, heavy=True, parents=[parent])

    key = select_job(inputs)
    interrupted = []
    if work.records[key]["status"] == "interrupted":
        guard()
        interrupted.append(key)
        key = select_job([*inputs, "scratch-retry-once", key])
    executed = work.execute()
    guard()
    result = work.results.get(
        key, dict(status="held", revision=tip, reason=work.records[key]["status"])
    )
    require(result["revision"] == tip)
    return dict(result, record=key, reused=not executed, interrupted=interrupted)
