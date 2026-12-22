from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json

import pytest

from ozagia.core import recovery_readiness as rr


def project(graph):
    return dict(
        snapshot_digest=graph["snapshot_digest"],
        candidates=[dict(id="p:t")],
        blocked=[],
        unknown=[],
        ambiguous=[],
        verified_done=[],
    )


def rehearsal(tmp_path, monkeypatch):
    old, stage, state, live = [
        tmp_path / name
        for name in ("portfolio-v78", ".receipt-one-stage", "private-v79-one", "ozagia-rounds")
    ]
    for folder in (old, stage, state, live):
        folder.mkdir(mode=0o700)
    now = datetime.now(timezone.utc)
    (live / "PAUSE").write_text("Expired receipts; revalidate and refresh portfolio: p:t\n")
    graphs = []
    for n, folder in enumerate((old, stage)):
        ci = dict(
            task="p:t",
            state="passed",
            revision="r",
            observed_revision="r",
            max_age_seconds=600,
            observed_at=(now - timedelta(seconds=1 if n else 900)).isoformat(),
        )
        raw = json.dumps(dict(ci=[ci])).encode()
        (folder / "portfolio.json").write_bytes(raw)
        graph = dict(
            snapshot_digest=str(n) * 64,
            ok=True,
            manifest=str(folder / "portfolio.json"),
            manifest_digest=sha256(raw).hexdigest(),
            ci_evidence={"p:t": ci},
            counts={},
            tasks=[dict(id="p:t", ci=ci, source_revision_state="current")],
            members=[
                dict(id="p", revision="r", observed=dict(state="clean", head="r"), omissions=[])
            ],
        )
        graphs.append(graph)
        (folder / "graph.json").write_text(json.dumps(graph, sort_keys=True))
        (folder / "queue.json").write_text(json.dumps(project(graph)))
    (stage / "review.json").write_text(json.dumps(rr._review(graph, project(graph))))
    (state / "latest.json").write_text("{}")
    (state / "review.json").write_text(
        json.dumps(
            dict(
                snapshot="1" * 64,
                approval=None,
                dispatch_authorized=False,
                coverage={"one": "error_review"},
                shared={},
            )
        )
    )
    monkeypatch.setattr(
        rr.enrollment, "inspect_enrollment", lambda *a, **kw: dict(starts=3, selection="x")
    )
    monkeypatch.setattr(rr.followup_history, "audit", lambda *a: "history")

    def inspect(**kwargs):
        params = dict(
            load=lambda path: graphs[1],
            project=project,
            clock=lambda: now,
        )
        return rr.inspect_rehearsal(old, stage, state, **(params | kwargs))

    return inspect, graphs[1], live


def test_order_matches_publisher_without_granting_authority(tmp_path, monkeypatch):
    inspect, imported, live = rehearsal(tmp_path, monkeypatch)
    result = inspect()
    expected = dict(imported, manifest=str(tmp_path / "portfolio-v79/portfolio.json"))
    assert result["graph"] == sha256(json.dumps(expected, indent=2).encode()).hexdigest()
    assert result["changes"] == 1 and len(result["missing"]) == 4
    assert result["reported_controls"] == {"error_review": 1}
    assert not result["dispatch_authorized"] and result["approval"] is None
    assert (live / "PAUSE").exists() and not (tmp_path / "portfolio-v79").exists()


def test_changed_inputs_and_operator_hold(tmp_path, monkeypatch):
    inspect, imported, live = rehearsal(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        inspect(load=lambda _: dict(imported, ok=False))
    with pytest.raises(ValueError):
        inspect(project=lambda _: {})

    def interrupt(_):
        (live / "STOP").touch()
        return imported

    with pytest.raises(ValueError, match="expiry marker"):
        inspect(load=interrupt)


def test_unrelated_edit_rejected(tmp_path, monkeypatch):
    inspect, imported, _ = rehearsal(tmp_path, monkeypatch)
    imported["tasks"][0]["priority"] = 99
    (tmp_path / ".receipt-one-stage/graph.json").write_text(json.dumps(imported))
    with pytest.raises(ValueError, match="graph delta"):
        inspect()


def test_history_changes_during_review(tmp_path, monkeypatch):
    inspect, _, _ = rehearsal(tmp_path, monkeypatch)
    history = iter(["first", "changed"])
    monkeypatch.setattr(rr.followup_history, "audit", lambda *args: next(history))
    with pytest.raises(ValueError, match="changed rehearsal"):
        inspect()


@pytest.mark.parametrize("fault", ["extra", "mode", "replacement", "substitution", "destination"])
def test_stage_integrity_during_import(tmp_path, monkeypatch, fault):
    inspect, imported, _ = rehearsal(tmp_path, monkeypatch)
    stage = tmp_path / ".receipt-one-stage"
    review = stage / "review.json"
    if fault == "extra":
        (stage / "other").touch()
    if fault == "mode":
        review.write_text(json.dumps(dict(json.loads(review.read_bytes()), mode="admit")))

    def changed(path):
        if fault == "replacement" and stage.exists() and not (tmp_path / "old").exists():
            import shutil

            stage.rename(tmp_path / "old")
            shutil.copytree(tmp_path / "old", stage)
        elif fault == "substitution":
            review.write_bytes(review.read_bytes() + b" ")
        elif fault == "destination":
            (tmp_path / "portfolio-v79").mkdir(exist_ok=True)
        return imported

    with pytest.raises(ValueError):
        inspect(load=changed)


@pytest.mark.parametrize('fault', ['permissions', 'restored', 'link'])
def test_member_changes(tmp_path, monkeypatch, fault):
    inspect, imported, _ = rehearsal(tmp_path, monkeypatch)
    stage = tmp_path / '.receipt-one-stage'
    review = stage / 'review.json'

    def change(_):
        if fault == 'permissions':
            stage.chmod(0o755)
        elif fault == 'restored':
            content = review.read_bytes()
            review.write_bytes(b'{}')
            review.write_bytes(content)
        elif not (tmp_path / 'second').exists():
            (tmp_path / 'second').hardlink_to(review)
        return imported

    with pytest.raises(ValueError):
        inspect(load=change)


def test_link_post_expiry_observations_to_exact_candidate(tmp_path, monkeypatch):
    inspect, imported, _ = rehearsal(tmp_path, monkeypatch)
    finished = imported["ci_evidence"]["p:t"]["observed_at"]
    specs = [dict(tasks=["p:t"], verifier="sdk")]
    calls = []

    def observe(**kwargs):
        calls.append(kwargs)
        return dict(finished_at=finished, record_sha256="a" * 64)

    monkeypatch.setattr(rr.renewal_review, "inspect_expired_bundle", observe)
    report = inspect(inventories=specs)
    assert len(calls) == 2 and calls[0]["snapshot"] == "0" * 64
    assert calls[0]["batch"]["phase"] == "expired"
    assert report["observations"] == [dict(finished_at=finished, record_sha256="a" * 64)]
    assert report["approval"] is None and report["dispatch_authorized"] is False
    for invalid in ([], specs * 2, [dict(tasks=["p:other"])]):
        with pytest.raises(ValueError, match="batch"):
            inspect(inventories=invalid)
    finished = "2025-01-01T00:00:00+00:00"
    with pytest.raises(ValueError, match="observation time"):
        inspect(inventories=specs)
