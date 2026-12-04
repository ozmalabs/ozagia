from __future__ import annotations

import json
from pathlib import Path

from ozagia.core.outcomes.store import OutcomeStore
from ozagia.integrations.mcp.outcomes import outcomes_tools
from ozagia.integrations.outcomes.manual import ManualOutcomesAdapter
from ozagia.outcomes_cli import main


def _window():
    return {
        "window_id": "daily", "starts_at_ms": 0, "ends_at_ms": 10_000,
        "limit_units": 100, "consumed_units": 10, "uncertainty_units": 0,
        "settled_units_included": 0, "observed_at_ms": 950,
        "source_ref": "reading:daily", "unit": "micro_usd", "mode": "hard",
        "enforcement": "local_admission",
    }


def _world(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    store = OutcomeStore(root, clock=lambda: 1000)
    intent = store.submit_intent("Bounded work", intent_id="quota-surfaces")["intent_id"]
    store.add_work(intent, "Implement", work_id="work")
    return store, intent


def test_manual_adapter_quota_lifecycle_uses_canonical_journal(tmp_path: Path):
    store, intent = _world(tmp_path / "manual")
    adapter = ManualOutcomesAdapter(store)
    admitted = adapter.admit_quota(
        intent, "work", "reserve", 20, unit="micro_usd",
        windows=[_window()], required_window_ids=["daily"], now_ms=1000)
    started = adapter.start_attempt(
        intent, "work", quota_reservation_id="reserve", now_ms=1001)
    adapter.finish_attempt(intent, started["attempt_id"], "failed", now_ms=1002)
    adapter.settle_quota(intent, "reserve", disposition="settled",
                         actual_units=18, now_ms=1003)
    assert admitted["reservation_id"] == "reserve"
    assert adapter.quota(intent)["committed_by_window"] == {"daily": 18}
    assert OutcomeStore(tmp_path / "manual").materialize().quota_settlements


def test_cli_quota_admit_and_list_with_bounded_json_files(tmp_path: Path, capsys):
    root = tmp_path / "cli"
    _world(root)
    windows = tmp_path / "windows.json"
    required = tmp_path / "required.json"
    windows.write_text(json.dumps([_window()]), encoding="utf-8")
    required.write_text('["daily"]', encoding="utf-8")
    assert main(["quota", "admit", "--root", str(root), "--intent",
                 "quota-surfaces", "--work-id", "work", "--reservation-id",
                 "cli-reserve", "--units", "20", "--unit", "micro_usd",
                 "--windows-file", str(windows), "--required-window-ids-file",
                 str(required), "--now-ms", "1000", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["reservation_id"] == "cli-reserve"
    assert main(["quota", "list", "--root", str(root), "--intent",
                 "quota-surfaces", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["reservations"][0]["state"] == "active"


def test_mcp_quota_is_bounded_read_only_projection(tmp_path: Path):
    store, intent = _world(tmp_path / "mcp")
    ManualOutcomesAdapter(store).admit_quota(
        intent, "work", "mcp-reserve", 20, unit="micro_usd",
        windows=[_window()], required_window_ids=["daily"], now_ms=1000)
    tools = {spec["name"]: (spec, handler)
             for spec, handler in outcomes_tools(store)}
    spec, handler = tools["outcomes_quota"]
    assert spec["inputSchema"]["required"] == ["intent_id"]
    assert set(spec["inputSchema"]["properties"]) == {"intent_id", "after", "limit"}
    before = store.materialize().cursor
    page = handler({"intent_id": intent, "limit": 1})
    assert page["reservations"][0]["reservation_id"] == "mcp-reserve"
    assert page["more"] is False
    assert store.materialize().cursor == before
    assert handler({"intent_id": intent, "limit": 101})["ok"] is False
