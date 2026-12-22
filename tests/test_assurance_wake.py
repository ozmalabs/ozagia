import threading

from ozagia.harness.assurance_wake import stamp, wait_for_assurance


class Runner:
    def __init__(self, directory, journal, paused=False):
        self.policy = {"assurance_directory": str(directory)}
        self.store = type("Store", (), {"journal": journal})()
        self.paused = paused

    def is_paused(self):
        return self.paused


def test_stamp_is_hashable_and_missing_is_none(tmp_path):
    path = tmp_path / "evidence.json"
    assert stamp(path) is None
    path.write_text("{}")
    snapshot = stamp(path)
    assert isinstance(snapshot, tuple)
    assert snapshot in {snapshot}


def test_wait_detects_evidence_installed_before_watch(tmp_path):
    subject = "a" * 64
    evidence = tmp_path / f"{subject}.json"
    journal = tmp_path / "store.journal"
    before = stamp(evidence)
    evidence.write_text('{"evidence": true}')
    assert wait_for_assurance(Runner(tmp_path, journal), {subject: before}, 1)


def test_wait_times_out_and_pause_returns_false(tmp_path):
    subject = "b" * 64
    evidence = tmp_path / f"{subject}.json"
    evidence.write_text("{}")
    snapshot = stamp(evidence)
    runner = Runner(tmp_path, tmp_path / "store.journal")
    assert not wait_for_assurance(runner, {subject: snapshot}, 0)
    assert not wait_for_assurance(
        Runner(tmp_path, runner.store.journal, paused=True), {subject: snapshot}, 1
    )


def test_wakes_on_second_subject_after_unrelated_write(tmp_path):
    runner = Runner(tmp_path, tmp_path / "journal")
    subjects = {"a" * 64: None, "b" * 64: None}

    def publish():
        runner.store.journal.write_text("unrelated")
        path = tmp_path / "new"
        path.write_text("{}")
        path.rename(tmp_path / ("b" * 64 + ".json"))

    writer = threading.Timer(0.05, publish)
    writer.start()
    try:
        assert wait_for_assurance(runner, subjects, 2)
        assert not wait_for_assurance(Runner(tmp_path, runner.store.journal, True), subjects, 1)
    finally:
        writer.join()


def test_controller_rechecks_after_receipt_without_repeating_first_task(tmp_path, monkeypatch):
    import json
    import time
    import signal
    from ozagia.harness import project_runner as module
    from test_project_runner import fixture

    store, intent, policy, first, second, _, source = fixture(tmp_path)
    directory = tmp_path / "host"
    directory.mkdir(mode=0o700)
    policy.update(intent=intent, assurance_directory=str(directory), assurance_wait_seconds=5)
    policy["tasks"][first]["assurance"] = dict(
        why="prevent replay",
        level=1,
        implementer="writer",
        delegation="host",
        requirements=[dict(id="check", why="verify", capability="test", external=False)],
    )
    executions = []

    def execute(row, *_):
        executions.append(row["work_id"])
        source.write_text(row["title"] + "\n")

    runner = module.ProjectRunner(store, intent, policy, execute, lambda *_: (0, "verified"))
    original = store.append_event

    def record(intent, kind, data, **kwargs):
        result = original(intent, kind, data, **kwargs)
        if kind == "project.runner.assurance" and data["status"] == "authority_required":
            pin = data["subject"]
            now = time.time_ns() // 1_000_000
            facts = dict(
                delegation_current=True,
                capabilities=["test"],
                observations=[
                    dict(
                        requirement="check",
                        subject=pin,
                        evidence="proof",
                        observed_ms=now,
                        expires_ms=now + 60000,
                        status="passed",
                    )
                ],
                reviews=[
                    dict(
                        subject=pin,
                        reviewer="other",
                        issued_ms=now,
                        expires_ms=now + 60000,
                        evidence="critique",
                        verdict="pass",
                        fresh=True,
                        adversarial=False,
                        reproduced=False,
                        distinct_model=False,
                        independent_tests=False,
                        isolated=False,
                        operational=False,
                        external=False,
                    )
                ],
            )
            artifact = directory / (pin + ".json")
            artifact.write_text(
                json.dumps(
                    dict(subject=pin, facts=facts, valid_from_ms=now, expires_ms=now + 60000)
                )
            )
            artifact.chmod(0o600)
        return result

    monkeypatch.setattr(store, "append_event", record)
    monkeypatch.setattr(module, "load_policy", lambda *_: policy)
    monkeypatch.setattr(module, "OutcomeStore", lambda *a, **kw: store)
    monkeypatch.setattr(module, "ProjectRunner", lambda *_: runner)
    monkeypatch.setattr(signal, "signal", lambda *_: None)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OZAGIA_EVAL_LIVE", "1")
    assert module.main(["run", "--root", str(store.root), "--policy", "fixture", "--live"]) == 0
    assert executions == [first, second]
    assert [r["status"] for r in runner.events("assurance")] == [
        "authority_required",
        "evidence_satisfied",
    ]
